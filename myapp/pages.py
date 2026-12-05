import json
import logging
import os
import re
import tempfile

from django.contrib import messages
from django.db.models import Avg
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.html import escape
from django.utils.safestring import mark_safe
from django.views.decorators.http import require_http_methods

from .ai_analysis import (
    analyze_resume_with_ai,
    friendly_ai_error,
    improve_resume_with_ai,
)
from .analysis import (
    calculate_ats_breakdown,
    calculate_hybrid_score,
    calculate_match_score,
    calculate_semantic_similarity,
    compare_skills,
    extract_jd_skills,
    extract_resume_profile,
    generate_ats_feedback,
    generate_job_match_insights,
)
from .document_parser import MAX_FILE_BYTES, extract_uploaded_resume
from .models import ResumeAnalysis
from .resume_generator import generate_resume_docx, generate_resume_pdf

logger = logging.getLogger(__name__)


def _browser_key(request):
    """Create a stable anonymous browser session key; no account is required."""
    if not request.session.session_key:
        request.session.create()
    return request.session.session_key


def _browser_records(request):
    key = _browser_key(request)
    # Preserve pre-browser-history records: the first browser session to visit
    # claims legacy rows with no owner. Subsequent visitors see only their own rows.
    ResumeAnalysis.objects.filter(browser_session_key="").update(browser_session_key=key)
    return ResumeAnalysis.objects.filter(browser_session_key=key)


def _format_ai_html(raw_text: str) -> str:
    """Safely format markdown-like AI feedback (headings, bold, bullets) into clean HTML."""
    text = (raw_text or "").strip()
    if not text:
        return ""
    lines = text.splitlines()
    parts = []
    in_list = False

    def format_inline(line: str) -> str:
        safe = escape(line)
        return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", safe)

    for raw in lines:
        line = raw.strip()
        if not line:
            if in_list:
                parts.append("</ul>")
                in_list = False
            continue
        heading_match = re.match(r"^#{1,4}\s+(.+)$", line)
        if heading_match:
            if in_list:
                parts.append("</ul>")
                in_list = False
            parts.append(f"<h4>{format_inline(heading_match.group(1))}</h4>")
            continue
        bullet_match = re.match(r"^(?:[-*•]|\d+[.)])\s+(.+)$", line)
        if bullet_match:
            if not in_list:
                parts.append("<ul>")
                in_list = True
            parts.append(f"<li>{format_inline(bullet_match.group(1))}</li>")
            continue
        if in_list:
            parts.append("</ul>")
            in_list = False
        parts.append(f"<p>{format_inline(line)}</p>")

    if in_list:
        parts.append("</ul>")
    return mark_safe("".join(parts))


def how_it_works(request):
    return render(request, "myapp/how_it_works.html")


def home(request):
    records = _browser_records(request)
    total = records.count()
    job_records = records.filter(analysis_mode="job_match")
    health_records = records.filter(analysis_mode="health_check")
    avg_health = records.aggregate(value=Avg("ats_score"))["value"]
    avg_match = job_records.aggregate(value=Avg("overall_match_score"))["value"]
    recent = list(records[:6])
    latest_record = recent[0] if recent else None
    latest_job_record = job_records.first()
    has_trend_data = total >= 2
    chart_points = (
        [
            {
                "label": (r.created_at.strftime("%d %b") if r.created_at else ""),
                "score": (r.overall_match_score if r.analysis_mode == "job_match" else r.ats_score),
                "health": r.ats_score,
                "kind": r.get_analysis_mode_display(),
            }
            for r in reversed(recent)
        ]
        if has_trend_data
        else []
    )
    return render(
        request,
        "myapp/home.html",
        {
            "recent_count": total,
            "job_count": job_records.count(),
            "health_count": health_records.count(),
            "avg_health": round(avg_health or 0),
            "avg_match": round(avg_match or 0, 1),
            "latest_record": latest_record,
            "latest_job_record": latest_job_record,
            "recent_records": recent,
            "chart_points": chart_points,
            "has_trend_data": has_trend_data,
        },
    )


@require_http_methods(["GET", "POST"])
def analyzer(request):
    if request.method == "GET":
        saved_jobs = request.session.get("saved_job_descriptions", [])
        initial_mode = request.GET.get("mode", "job_match")
        if initial_mode not in {"job_match", "health_check"}:
            initial_mode = "job_match"
        return render(
            request,
            "myapp/analyzer.html",
            {"saved_jobs": saved_jobs, "initial_mode": initial_mode},
        )

    upload = request.FILES.get("resume")
    mode = request.POST.get("analysis_mode", "job_match")
    job_description = request.POST.get("job_description", "").strip()
    if not upload:
        messages.error(request, "Please select a PDF or DOCX resume to upload.")
        return redirect("analyzer")
    if upload.size is not None and upload.size > MAX_FILE_BYTES:
        messages.error(request, "The file is larger than 10 MB. Please upload a smaller resume.")
        return redirect("analyzer")
    if mode not in {"job_match", "health_check"}:
        mode = "job_match"
    if mode == "job_match" and not job_description:
        messages.error(request, "Please paste a job description for Job Match mode.")
        return redirect("analyzer")

    try:
        resume_text, hyperlinks, extraction_meta = extract_uploaded_resume(upload)
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect("analyzer")
    except Exception:
        logger.exception("Unexpected document extraction failure")
        messages.error(request, "Could not process this file. Please ensure it is a valid, uncorrupted PDF or DOCX document.")
        return redirect("analyzer")

    data = extract_resume_profile(resume_text, hyperlinks)
    data["text_length"] = len(resume_text)
    data["ocr_used"] = extraction_meta.get("ocr_used", False)
    data["scanned_pages"] = extraction_meta.get("scanned_pages", [])
    data["extraction_warnings"].extend(
        (["OCR was used for one or more scanned pages. Please verify extracted text."] if data["ocr_used"] else [])
        + (
            ["Some pages appear scanned, but OCR was unavailable. Install Tesseract OCR to process those pages."]
            if extraction_meta.get("scanned_pages") and extraction_meta.get("ocr_error")
            else []
        )
    )
    ats_breakdown = calculate_ats_breakdown(data)
    ats_score = ats_breakdown["score"]
    ats_feedback = generate_ats_feedback(data)
    analysis_warnings = []

    if mode == "job_match":
        jd_skills = extract_jd_skills(job_description)
        matching, missing = compare_skills(data["skills"], jd_skills)
        keyword_score = calculate_match_score(matching, jd_skills)
        semantic_used = True
        try:
            semantic_score = calculate_semantic_similarity(resume_text, job_description)
            overall = calculate_hybrid_score(keyword_score, semantic_score)
        except Exception:
            logger.exception("Semantic similarity model unavailable")
            semantic_used = False
            semantic_score = 0.0
            overall = keyword_score
            analysis_warnings.append(
                "Semantic similarity could not be calculated. The Job Match score uses keyword coverage only for this analysis."
            )
        if not jd_skills:
            analysis_warnings.append(
                "No skills from the current ResumeIQ skills dictionary were recognized in this job description. Keyword coverage may be incomplete."
            )
        job_insights = generate_job_match_insights(
            matching, missing, keyword_score, semantic_score, overall, semantic_used=semantic_used
        )
        ai_jd = job_description
    else:
        jd_skills, matching, missing = [], [], []
        keyword_score = semantic_score = overall = 0
        job_insights = None
        ai_jd = "Perform a general resume health check. Do not report job-match scores."

    ai_warning = ""
    try:
        ai_text = analyze_resume_with_ai(
            resume_text, ai_jd, matching, missing, keyword_score, semantic_score, overall
        )
        if not ai_text:
            raise RuntimeError("Gemini returned an empty response.")
    except Exception as exc:
        logger.warning("Gemini analysis failed in analyzer view: %s", type(exc).__name__)
        ai_text = "AI-generated feedback could not be produced for this request. Your rule-based analysis and score breakdown are ready below."
        ai_warning = friendly_ai_error(exc)

    report_payload = {
        "data": data,
        "ats_score": ats_score,
        "ats_feedback": ats_feedback,
        "ats_breakdown": ats_breakdown,
        "jd_skills": jd_skills,
        "matching": matching,
        "missing": missing,
        "keyword_score": keyword_score,
        "semantic_score": semantic_score,
        "overall": overall,
        "job_insights": job_insights,
        "ai_text": ai_text,
        "ai_warning": ai_warning,
        "analysis_warnings": analysis_warnings,
        "mode": mode,
        "filename": upload.name,
        "profile_link_count": len(data.get("links", [])),
    }
    record = ResumeAnalysis.objects.create(
        browser_session_key=_browser_key(request),
        analysis_version="v2",
        analysis_mode=mode,
        resume_filename=upload.name[:255],
        candidate_name=str(data.get("name") or "")[:255],
        ats_score=int(ats_score or 0),
        score_breakdown=ats_breakdown,
        report_data=report_payload,
        keyword_score=float(keyword_score or 0),
        semantic_score=float(semantic_score or 0),
        overall_match_score=float(overall or 0),
        matching_skills=matching,
        missing_skills=missing,
    )
    request.session["last_resume_text"] = resume_text
    request.session["last_resume_profile"] = data
    request.session["last_job_description"] = job_description
    request.session["last_matching_skills"] = matching
    request.session["last_missing_skills"] = missing
    request.session["last_overall_score"] = float(overall or 0)
    request.session.pop("improved_resume", None)
    request.session["last_analysis"] = {
        "history_id": record.id,
        "mode": mode,
        "profile_link_count": len(data.get("links", [])),
        "filename": upload.name,
        "data": data,
        "ats_breakdown": ats_breakdown,
        "extraction_meta": extraction_meta,
        "ats_score": ats_score,
        "ats_feedback": ats_feedback,
        "jd_skills": jd_skills,
        "matching": matching,
        "missing": missing,
        "keyword_score": keyword_score,
        "semantic_score": semantic_score,
        "overall": overall,
        "job_insights": job_insights,
        "ai_text": ai_text,
        "ai_warning": ai_warning,
        "analysis_warnings": analysis_warnings,
    }
    context = {
        "record": record,
        "data": data,
        "ats_score": ats_score,
        "ats_feedback": ats_feedback,
        "jd_skills": jd_skills,
        "matching": matching,
        "missing": missing,
        "keyword_score": keyword_score,
        "semantic_score": semantic_score,
        "overall": overall,
        "job_insights": job_insights,
        "ai_text": ai_text,
        "ai_html": _format_ai_html(ai_text),
        "ai_warning": ai_warning,
        "mode": mode,
        "profile_link_count": len(data.get("links", [])),
        "ats_breakdown": ats_breakdown,
        "extraction_meta": extraction_meta,
        "analysis_warnings": analysis_warnings,
    }
    return render(request, "myapp/results.html", context)


def history(request):
    records = _browser_records(request)[:100]
    return render(request, "myapp/history.html", {"records": records})


def _last_report(request, mode=None):
    report = request.session.get("last_analysis")
    if report and (mode is None or report.get("mode") == mode):
        return report
    qs = _browser_records(request)
    if mode:
        qs = qs.filter(analysis_mode=mode)
    record = qs.first()
    if record and isinstance(record.report_data, dict) and record.report_data:
        restored = dict(record.report_data)
        restored["history_id"] = record.id
        return restored
    return None


def history_detail(request, record_id):
    record = get_object_or_404(_browser_records(request), pk=record_id)
    report = record.report_data or {
        "data": {
            "name": record.candidate_name,
            "email": None,
            "phone": None,
            "skills": [],
            "education": [],
            "experience": [],
            "projects": [],
            "certifications": [],
            "languages": [],
            "summary": [],
            "links": [],
            "extraction_warnings": [
                "This is a legacy history entry. The previous version stored summary scores only, not the extracted resume profile."
            ],
        },
        "ats_score": record.ats_score,
        "ats_feedback": ["Legacy analysis record. Detailed checklist data was not saved by the previous version."],
        "ats_breakdown": record.score_breakdown or {"categories": [], "score": record.ats_score},
        "jd_skills": [],
        "matching": record.matching_skills,
        "missing": record.missing_skills,
        "keyword_score": record.keyword_score,
        "semantic_score": record.semantic_score,
        "overall": record.overall_match_score,
        "ai_text": "This analysis was completed using an earlier version of ResumeIQ. Its saved scores are shown above; the detailed extracted profile and AI review were not stored.",
        "ai_warning": "",
        "mode": record.analysis_mode,
        "filename": record.resume_filename,
        "profile_link_count": 0,
    }
    context = dict(report)
    context["record"] = record
    context["analysis_version"] = record.analysis_version
    context["data"] = report.get("data", {})
    context["ai_html"] = _format_ai_html(context.get("ai_text", ""))
    return render(request, "myapp/results.html", context)


def parser_report(request):
    report = _last_report(request)
    if not report:
        messages.info(request, "Analyze a resume first to view its extracted profile.")
        return redirect("analyzer")
    return render(request, "myapp/parser.html", {"report": report, "data": report.get("data", {})})


def health_report(request):
    report = _last_report(request)
    if not report:
        messages.info(request, "Analyze a resume first to view its health report.")
        return redirect("analyzer")
    return render(request, "myapp/health_report.html", {"report": report})


def job_report(request):
    report = _last_report(request, mode="job_match")
    if not report:
        messages.info(request, "Run a Job Match analysis first to view this report.")
        return redirect("analyzer")
    if not report.get("job_insights"):
        report["job_insights"] = generate_job_match_insights(
            report.get("matching", []),
            report.get("missing", []),
            report.get("keyword_score", 0),
            report.get("semantic_score", 0),
            report.get("overall", 0),
        )
    return render(request, "myapp/job_report.html", {"report": report})


@require_http_methods(["GET", "POST"])
def job_descriptions(request):
    saved = request.session.get("saved_job_descriptions", [])
    if request.method == "POST":
        action = request.POST.get("action", "save")
        if action == "delete":
            try:
                idx = int(request.POST.get("index", "-1"))
                if 0 <= idx < len(saved):
                    saved.pop(idx)
                    request.session["saved_job_descriptions"] = saved
                    messages.success(request, "Saved job description removed.")
            except ValueError:
                pass
            return redirect("job_descriptions")

        title = request.POST.get("title", "").strip()
        description = request.POST.get("description", "").strip()
        if not title or not description:
            messages.error(request, "Add both a title and a job description.")
        else:
            saved.insert(0, {"title": title[:100], "description": description[:12000]})
            request.session["saved_job_descriptions"] = saved[:20]
            messages.success(request, "Job description saved in this browser.")
        return redirect("job_descriptions")
    return render(request, "myapp/job_descriptions.html", {"saved_jobs": saved})


@require_http_methods(["GET", "POST"])
def workspace_settings(request):
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "clear_history":
            _browser_records(request).delete()
            for key in (
                "last_analysis",
                "last_resume_text",
                "last_resume_profile",
                "last_job_description",
                "last_matching_skills",
                "last_missing_skills",
                "last_overall_score",
                "improved_resume",
            ):
                request.session.pop(key, None)
            messages.success(request, "Your browser's analysis history has been cleared.")
        elif action == "clear_jobs":
            request.session["saved_job_descriptions"] = []
            messages.success(request, "Saved job descriptions have been cleared.")
        return redirect("workspace_settings")
    return render(
        request,
        "myapp/settings.html",
        {
            "analysis_count": _browser_records(request).count(),
            "saved_job_count": len(request.session.get("saved_job_descriptions", [])),
        },
    )


def _fallback_projects(profile):
    """Group raw project-section lines into project records without fabricating details."""
    lines = profile.get("projects", []) or []
    projects = []
    current = None

    def flush():
        nonlocal current
        if current and current.get("name"):
            projects.append(current)
        current = None

    for raw in lines:
        line = str(raw).strip().lstrip("•●▪◦-–— ")
        if not line:
            continue
        low = line.lower()
        if low.startswith(("technologies:", "technology:", "tech stack:")):
            if current is None:
                current = {"name": "Project", "technologies": [], "description": [], "github": ""}
            current["technologies"] = [x.strip() for x in line.split(":", 1)[1].split(",") if x.strip()]
        elif low.startswith(("github:", "repository:", "repo:")):
            if current is None:
                current = {"name": "Project", "technologies": [], "description": [], "github": ""}
            current["github"] = line.split(":", 1)[1].strip()
        elif re.match(r"(?i)^(?:https?://)?(?:www\.)?github\.com/", line):
            if current is not None:
                current["github"] = line
        elif (
            len(line) <= 75
            and len(line.split()) <= 9
            and not line.endswith((".", ",", ";"))
            and not low.startswith(("developed ", "created ", "implemented ", "designed ", "built ", "the "))
        ):
            flush()
            current = {"name": line, "technologies": [], "description": [], "github": ""}
        else:
            if current is None:
                current = {"name": "Project", "technologies": [], "description": [], "github": ""}
            current["description"].append(line)
    flush()
    repos = [item.get("url") for item in profile.get("links", []) if "github.com/" in item.get("url", "").lower()]
    used = {item.get("github") for item in projects if item.get("github")}
    remaining = [url for url in repos if url not in used]
    for item in projects:
        if not item.get("github") and remaining:
            item["github"] = remaining.pop(0)
    return projects


def _is_github_repo_url(url: str) -> bool:
    low = (url or "").strip().lower()
    if "github.com/" not in low:
        return False
    path = low.split("github.com/", 1)[1].strip("/")
    parts = [p for p in path.split("/") if p]
    return len(parts) >= 2


def _normalize_experience_items(items):
    """Normalize experience/training entries into structured dicts, never raw dict strings."""
    normalized = []
    seen = set()
    for item in items or []:
        if isinstance(item, dict):
            role = str(item.get("role") or item.get("title") or "").strip()
            company = str(item.get("company") or item.get("organization") or item.get("institute") or "").strip()
            dates = str(item.get("dates") or item.get("duration") or item.get("period") or "").strip()
            desc_raw = item.get("description") or item.get("bullets") or item.get("highlights") or []
            if isinstance(desc_raw, str):
                desc = [desc_raw.strip()] if desc_raw.strip() else []
            else:
                desc = [str(d).strip() for d in desc_raw if str(d).strip()]
            entry = {"role": role, "company": company, "dates": dates, "description": desc}
            if not (role or company or desc):
                continue
            marker = f"{role}|{company}|{dates}".casefold()
        else:
            text = str(item).strip()
            if not text:
                continue
            entry = {"role": text, "company": "", "dates": "", "description": []}
            marker = text.casefold()
        if marker not in seen:
            seen.add(marker)
            normalized.append(entry)
    return normalized


def _normalize_education_items(items):
    """Normalize education entries into structured dicts, never raw dict strings."""
    normalized = []
    seen = set()
    for item in items or []:
        if isinstance(item, dict):
            degree = str(item.get("degree") or item.get("qualification") or item.get("course") or "").strip()
            institution = str(item.get("institution") or item.get("school") or item.get("university") or item.get("college") or "").strip()
            dates = str(item.get("dates") or item.get("year") or item.get("duration") or "").strip()
            grade = str(item.get("grade") or item.get("cgpa") or item.get("gpa") or item.get("percentage") or "").strip()
            entry = {"degree": degree, "institution": institution, "dates": dates, "grade": grade}
            if not (degree or institution):
                continue
            marker = f"{degree}|{institution}|{dates}".casefold()
        else:
            text = str(item).strip()
            if not text:
                continue
            entry = {"degree": text, "institution": "", "dates": "", "grade": ""}
            marker = text.casefold()
        if marker not in seen:
            seen.add(marker)
            normalized.append(entry)
    return normalized


def _attach_project_links(projects, profile_links):
    """Match repository and demo URLs to the closest project by token overlap."""
    repo_urls = [item.get("url") for item in (profile_links or []) if _is_github_repo_url(item.get("url", ""))]
    demo_urls = [
        item.get("url")
        for item in (profile_links or [])
        if (item.get("label") or "").strip().lower() in {"live demo", "demo", "live"}
        and item.get("url")
    ]
    used_repos = {p.get("github") for p in projects if p.get("github")}
    used_demos = {p.get("demo") for p in projects if p.get("demo")}

    def slug_tokens(value):
        return {tok for tok in re.findall(r"[a-z0-9]+", (value or "").lower()) if len(tok) >= 2}

    for project in projects:
        proj_tokens = slug_tokens(project.get("name"))
        if not project.get("github"):
            best_url, best_score = "", 0
            for url in repo_urls:
                if url in used_repos:
                    continue
                repo_slug = url.rstrip("/").split("/")[-1]
                overlap = len(proj_tokens & slug_tokens(repo_slug))
                if overlap > best_score:
                    best_score = overlap
                    best_url = url
            if best_url and best_score >= 1:
                project["github"] = best_url
                used_repos.add(best_url)
        if not project.get("demo") and len(demo_urls) == 1 and not used_demos:
            # Only auto-attach if there is an unambiguous single demo link.
            project["demo"] = demo_urls[0]
            used_demos.add(demo_urls[0])
    return projects


def _merge_original_resume_facts(parsed, profile, resume_text=""):
    """Restore source-of-truth contact/profile fields and prevent fabricated skills."""
    parsed = parsed if isinstance(parsed, dict) else {}
    profile = profile or {}
    parsed["name"] = profile.get("name") or parsed.get("name", "")
    parsed["email"] = profile.get("email") or parsed.get("email", "")
    parsed["phone"] = profile.get("phone") or parsed.get("phone", "")
    parsed["location"] = profile.get("location") or parsed.get("location", "")
    parsed["linkedin"] = profile.get("linkedin") or parsed.get("linkedin", "")

    gh = profile.get("github") or parsed.get("github", "")
    if _is_github_repo_url(gh):
        parts = gh.split("github.com/", 1)[1].strip("/").split("/")
        gh = f"https://github.com/{parts[0]}" if parts else ""
    parsed["github"] = gh
    parsed["website"] = profile.get("website") or parsed.get("website", "")

    # Keep only personal profile links in top-level links (never duplicate project repos/demos there).
    personal_links = []
    seen_urls = {u.lower() for u in (parsed["linkedin"], parsed["github"], parsed["website"]) if u}
    for item in (profile.get("links") or []):
        url = (item.get("url") or "").strip()
        label = (item.get("label") or "").strip().lower()
        if not url or url.lower() in seen_urls or _is_github_repo_url(url):
            continue
        if label in {"live demo", "demo", "live", "github repository", "repository", "repo"}:
            continue
        if "linkedin.com" in url.lower() or "github.com" in url.lower():
            continue
        personal_links.append(item)
        seen_urls.add(url.lower())
    parsed["links"] = personal_links

    parsed["education"] = _normalize_education_items(parsed.get("education") or profile.get("education", []))
    parsed["experience_training"] = _normalize_experience_items(
        parsed.get("experience_training") or profile.get("experience", [])
    )
    parsed["certifications"] = parsed.get("certifications") or profile.get("certifications", [])
    parsed["languages"] = parsed.get("languages") or profile.get("languages", [])

    # Guard against LLM hallucinating missing skills not present in the original resume.
    source_skills = {str(s).strip().casefold() for s in (profile.get("skills") or [])}
    resume_lower = (resume_text or "").lower()
    raw_skills = parsed.get("technical_skills") or []
    verified_skills = []
    for skill in raw_skills:
        s = str(skill).strip()
        if not s:
            continue
        if s.casefold() in source_skills or (resume_lower and s.lower() in resume_lower):
            verified_skills.append(s)
    parsed["technical_skills"] = verified_skills or list(profile.get("skills") or [])

    raw_projects = parsed.get("projects") or []
    clean_projects = []
    seen_proj = set()
    for p in raw_projects:
        if isinstance(p, str):
            p = {"name": p, "technologies": [], "description": [], "github": "", "demo": ""}
        elif not isinstance(p, dict):
            continue
        pname = str(p.get("name") or "").strip()
        if not pname or pname.casefold() in seen_proj:
            continue
        seen_proj.add(pname.casefold())
        tech = p.get("technologies") or []
        if isinstance(tech, str):
            tech = [t.strip() for t in tech.split(",") if t.strip()]
        desc = p.get("description") or []
        if isinstance(desc, str):
            desc = [desc.strip()] if desc.strip() else []
        clean_projects.append({
            "name": pname,
            "technologies": tech,
            "description": [str(d).strip() for d in desc if str(d).strip()],
            "github": str(p.get("github") or "").strip(),
            "demo": str(p.get("demo") or "").strip(),
        })

    if not clean_projects:
        clean_projects = _fallback_projects(profile)
    else:
        clean_projects = _attach_project_links(clean_projects, profile.get("links") or [])
    parsed["projects"] = clean_projects

    for key in ("technical_skills", "certifications", "languages"):
        values = parsed.get(key) or []
        seen, unique = set(), []
        for value in values:
            marker = str(value).strip().casefold()
            if marker and marker not in seen:
                seen.add(marker)
                unique.append(value)
        parsed[key] = unique
    return parsed


def _fallback_resume_draft(profile):
    profile = profile or {}
    projects = _fallback_projects(profile)
    gh = profile.get("github", "")
    if _is_github_repo_url(gh):
        parts = gh.split("github.com/", 1)[1].strip("/").split("/")
        gh = f"https://github.com/{parts[0]}" if parts else ""
    return {
        "name": profile.get("name", ""),
        "email": profile.get("email", ""),
        "phone": profile.get("phone", ""),
        "location": profile.get("location", ""),
        "linkedin": profile.get("linkedin", ""),
        "github": gh,
        "website": profile.get("website", ""),
        "links": [],
        "professional_summary": " ".join(profile.get("summary", [])),
        "technical_skills": profile.get("skills", []),
        "experience_training": _normalize_experience_items(profile.get("experience", [])),
        "projects": projects,
        "education": _normalize_education_items(profile.get("education", [])),
        "certifications": profile.get("certifications", []),
        "languages": profile.get("languages", []),
    }


@require_http_methods(["GET", "POST"])
def improve(request):
    if request.method == "GET":
        if not request.session.get("last_resume_text"):
            messages.info(request, "Run an analysis first, then you can improve that resume.")
            return redirect("analyzer")
        existing = request.session.get("improved_resume")
        return render(request, "myapp/improve.html", {"improved": existing})

    resume_text = request.session.get("last_resume_text")
    if not resume_text:
        messages.error(request, "Your analysis session has expired. Please analyze the resume again.")
        return redirect("analyzer")

    profile = request.session.get("last_resume_profile", {})
    try:
        improved = improve_resume_with_ai(
            resume_text,
            request.session.get("last_job_description", ""),
            request.session.get("last_matching_skills", []),
            request.session.get("last_missing_skills", []),
            request.session.get("last_overall_score", 0),
        )
        parsed = json.loads(improved)
        parsed = _merge_original_resume_facts(parsed, profile, resume_text=resume_text)
        request.session["improved_resume"] = parsed
        messages.success(request, "Improved draft prepared using your original resume as the source of truth.")
        return render(request, "myapp/improve.html", {"improved": parsed})
    except Exception as exc:
        logger.warning("AI resume improvement failed (%s); preparing source-preserving draft", type(exc).__name__)
        parsed = _fallback_resume_draft(profile)
        request.session["improved_resume"] = parsed
        messages.warning(
            request,
            f"{friendly_ai_error(exc)} A clean, source-preserving draft was prepared from your extracted resume.",
        )
        return render(request, "myapp/improve.html", {"improved": parsed, "ai_fallback": True})


@require_http_methods(["POST"])
def download_improved(request, filetype):
    if filetype not in {"docx", "pdf"}:
        return HttpResponse("Unsupported format", status=400)
    content = request.session.get("improved_resume")
    if not content:
        messages.error(request, "Generate an improved resume first.")
        return redirect("improve")
    with tempfile.NamedTemporaryFile(suffix="." + filetype, delete=False) as tmp:
        temp_path = tmp.name
    try:
        if filetype == "docx":
            generate_resume_docx(content, temp_path)
            mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        else:
            generate_resume_pdf(content, temp_path)
            mime = "application/pdf"
        with open(temp_path, "rb") as f:
            response = HttpResponse(f.read(), content_type=mime)
        response["Content-Disposition"] = f'attachment; filename="ResumeIQ_Improved_Resume.{filetype}"'
        return response
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)
