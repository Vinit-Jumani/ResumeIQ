"""Resume parsing, explainable resume-health scoring, and job matching helpers.

All Resume Health and Job Match scores are transparent academic heuristics,
not official scores from any commercial Applicant Tracking System (ATS).
"""
from __future__ import annotations

import logging
import os
import re
import threading
from functools import lru_cache
from typing import Iterable
from urllib.parse import urlparse

logger = logging.getLogger(__name__)
_MODEL_LOCK = threading.Lock()


@lru_cache(maxsize=1)
def get_embedding_model():
    """Lazily load and cache SentenceTransformer('all-MiniLM-L6-v2') once per process."""
    with _MODEL_LOCK:
        from sentence_transformers import SentenceTransformer

        try:
            # Prefer local cache so repeated runs do not block on HuggingFace Hub checks.
            return SentenceTransformer("all-MiniLM-L6-v2", local_files_only=True)
        except Exception:
            logger.info("Local SentenceTransformer cache not found; downloading all-MiniLM-L6-v2.")
            return SentenceTransformer("all-MiniLM-L6-v2")


SKILLS_DB = [
    "Python", "Java", "C", "C++", "C#", "JavaScript", "TypeScript", "PHP", "Ruby", "Go", "Rust", "Kotlin", "Swift", "Dart",
    "Django", "Flask", "FastAPI", "Spring Boot", "ASP.NET", "Laravel", "React", "Next.js", "Angular", "Vue", "Node.js", "Express",
    "Bootstrap", "Tailwind CSS", "HTML", "CSS", "SASS", "REST API", "GraphQL", "Microservices", "JSON", "XML",
    "SQL", "SQLite", "MySQL", "PostgreSQL", "MongoDB", "Redis", "Oracle", "SQL Server", "Firebase", "NoSQL",
    "Git", "GitHub", "GitLab", "Bitbucket", "Docker", "Kubernetes", "AWS", "Azure", "GCP",
    "Linux", "Windows", "CI/CD", "Jenkins", "GitHub Actions", "Postman", "Jira", "Nginx",
    "Pandas", "NumPy", "Matplotlib", "Scikit-learn", "TensorFlow", "PyTorch", "Machine Learning", "Deep Learning",
    "NLP", "Computer Vision", "OpenCV", "Hugging Face", "LangChain", "Data Analysis", "Power BI", "Tableau", "Excel",
    "Figma", "WordPress", "SEO", "Flutter", "React Native", "Android",
    "Agile", "Scrum", "OOP", "DBMS", "Operating Systems", "Computer Networks", "Data Structures", "Algorithms",
    "System Design", "Unit Testing", "Pytest", "Selenium", "JWT", "OAuth",
]

# Map common resume/JD variants to canonical names in SKILLS_DB.
SKILL_ALIASES = {
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "nodejs": "Node.js",
    "node js": "Node.js",
    "expressjs": "Express",
    "express.js": "Express",
    "reactjs": "React",
    "react.js": "React",
    "nextjs": "Next.js",
    "next js": "Next.js",
    "vuejs": "Vue",
    "vue.js": "Vue",
    "tailwind": "Tailwind CSS",
    "tailwindcss": "Tailwind CSS",
    "restful api": "REST API",
    "restful apis": "REST API",
    "rest apis": "REST API",
    "scikit learn": "Scikit-learn",
    "sklearn": "Scikit-learn",
    "oops": "OOP",
    "object oriented programming": "OOP",
    "golang": "Go",
    "unit test": "Unit Testing",
    "dsa": "Data Structures",
    "data structures and algorithms": "Data Structures",
    "ci cd": "CI/CD",
    "github action": "GitHub Actions",
    "natural language processing": "NLP",
    "powerbi": "Power BI",
    "ms excel": "Excel",
    "springboot": "Spring Boot",
    "spring-boot": "Spring Boot",
}

DEGREE_PATTERNS = [
    r"\bBCA\b", r"\bMCA\b", r"\bBBA\b", r"\bMBA\b", r"\bPGDCA\b",
    r"\bB\.?Tech\b", r"\bM\.?Tech\b", r"\bB\.?E\.?\b", r"\bM\.?E\.?\b",
    r"\bB\.?Sc\.?\b", r"\bM\.?Sc\.?\b", r"\bB\.?Com\.?\b", r"\bM\.?Com\.?\b",
    r"\bDiploma\b", r"\bPh\.?D\b", r"\bBachelor(?:'s)?\b", r"\bMaster(?:'s)?\b",
    r"\bHigher Secondary\b", r"\bHSC\b", r"\bSSC\b",
]

SECTION_ALIASES = {
    "summary": {
        "summary", "professional summary", "profile", "profile summary",
        "career objective", "objective", "about me", "professional profile", "career summary",
    },
    "skills": {
        "skills", "technical skills", "key skills", "core competencies",
        "technologies", "technical expertise", "areas of expertise", "skills & tools", "tech stack",
    },
    "experience": {
        "experience", "work experience", "professional experience", "employment history",
        "work history", "internship", "internships", "training", "experience and training",
        "experience / training", "experience & training", "work & experience", "work / experience",
        "technical training", "training and internship", "training & internship", "training / internship",
        "internship experience", "professional training", "professional training and internship",
        "professional training & internship", "professional training / experience",
        "internship & training", "internship / training", "industrial training", "practical training",
        "training experience", "relevant training", "relevant experience",
    },
    "projects": {
        "projects", "personal projects", "academic projects", "key projects",
        "project experience", "major projects", "selected projects",
    },
    "education": {
        "education", "education background", "educational background",
        "academic background", "educational qualification", "qualifications",
        "academic qualifications", "academic details", "education & training",
    },
    "certifications": {
        "certifications", "certificates", "certification", "courses",
        "licenses and certifications", "certifications & courses",
    },
    "languages": {"languages", "language proficiency", "languages known"},
    "achievements": {"achievements", "awards", "accomplishments", "honors and awards"},
    "soft_skills": {
        "soft skills", "interpersonal skills", "strengths", "key strengths",
        "personal skills", "core strengths", "professional strengths",
    },
}
ALL_HEADINGS = set().union(*SECTION_ALIASES.values())

ACTION_VERBS_RE = re.compile(
    r"\b(?:developed|built|created|designed|implemented|improved|integrated|managed|led|"
    r"automated|optimized|delivered|deployed|analyzed|reduced|increased|architected|"
    r"engineered|configured|tested|resolved|collaborated|launched|streamlined|migrated)\b",
    re.I,
)

IMPACT_METRIC_RE = re.compile(
    r"(?:"
    r"\b(?:reduced|improved|increased|boosted|accelerated|saved|cut|decreased|achieved|optimized|grew)\b[^.\n]{0,45}\b\d+(?:\.\d+)?\s*(?:%|percent|x|times|ms|s|seconds|minutes|hours)\b"
    r"|\b\d+(?:\.\d+)?\s*(?:%|percent|x)\s+(?:faster|improvement|reduction|increase|accuracy|efficiency|uptime|coverage|latency)\b"
    r"|\b\d+\+?\s+(?:users|clients|customers|students|requests|apis|endpoints|records|queries|transactions|modules|test cases|pages|downloads)\b"
    r")",
    re.I,
)


def _clean_line(line: str) -> str:
    # Strip Private-Use-Area icon glyphs (e.g. FontAwesome icons in PDFs) and extra bullets.
    cleaned = re.sub(r"[\uE000-\uF8FF\u25A0-\u25FF\u2600-\u27BF]+", " ", line or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" \t|•●▪◦-–—*")
    return cleaned.strip()


def _heading_key(line: str) -> str:
    value = _clean_line(line).lower()
    value = re.sub(r"^\d+(?:\.\d+)*[.)]?\s*", "", value)
    value = re.sub(r"[:：]+$", "", value).strip()
    return value


def _match_heading(key: str) -> str | None:
    if not key:
        return None
    matched = next((name for name, aliases in SECTION_ALIASES.items() if key in aliases), None)
    if matched:
        return matched
    # Collapse spaced-out headings like "P R O F E S S I O N A L  T R A I N I N G"
    collapsed = re.sub(r"\s+", " ", re.sub(r"(?<=\b[a-z])\s+(?=[a-z]\b)", "", key)).strip()
    if collapsed != key:
        matched = next((name for name, aliases in SECTION_ALIASES.items() if collapsed in aliases), None)
        if matched:
            return matched
    for prefix in ("professional training", "technical training", "industrial training", "practical training", "training", "internship", "work experience"):
        if key.startswith(prefix) and len(key.split()) <= 7 and not key.endswith("."):
            return "experience"
    if key.startswith("education") and len(key.split()) <= 6:
        return "education"
    if key.startswith(("technical skills", "skills")) and len(key.split()) <= 5:
        return "skills"
    if key.startswith(("academic projects", "personal projects", "projects")) and len(key.split()) <= 5:
        return "projects"
    return None


def split_sections(text: str) -> dict[str, list[str]]:
    sections = {key: [] for key in SECTION_ALIASES}
    current = "other"
    for raw in (text or "").splitlines():
        line = _clean_line(raw)
        if not line:
            continue
        key = _heading_key(line)
        matched = _match_heading(key)
        if matched:
            current = matched
            continue
        # Handle inline heading + content like "Professional Training: Infolabz IT Services"
        inline_match = re.match(r"^([A-Za-z &/+]{3,42}?)\s*(?:[:：]|[-–—])\s+(.+)$", line)
        if inline_match:
            prefix_key = _heading_key(inline_match.group(1))
            prefix_matched = _match_heading(prefix_key)
            if prefix_matched:
                current = prefix_matched
                rest = _clean_line(inline_match.group(2))
                if rest:
                    sections.setdefault(current, []).append(rest)
                continue
        if key in ALL_HEADINGS:
            continue
        sections.setdefault(current, []).append(line)
    return sections


def extract_email(text: str):
    match = re.search(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", text or "")
    return match.group(0).rstrip(".,;:") if match else None


def extract_phone(text: str):
    candidates = re.findall(r"(?<!\w)(?:\+?\d{1,3}[\s().-]?)?(?:\d[\s().-]?){8,13}\d(?!\w)", text or "")
    for candidate in candidates:
        digits = re.sub(r"\D", "", candidate)
        if 10 <= len(digits) <= 13:
            return candidate.strip()
    return None


def extract_urls(text: str, hyperlinks: Iterable[dict] | None = None) -> list[dict]:
    found: list[dict] = []
    seen = set()
    for item in hyperlinks or []:
        url = (item.get("url") or "").strip().rstrip(".,;)")
        if url and url not in seen:
            found.append({"label": _clean_line(item.get("label") or url), "url": url})
            seen.add(url)
    pattern = r"(?i)\b(?:https?://|www\.|github\.com/|linkedin\.com/)[^\s<>\]\[{}]+"
    for match in re.finditer(pattern, text or ""):
        url = match.group(0).rstrip(".,;:)")
        normalized = "https://" + url if url.lower().startswith("www.") else url
        if normalized not in seen:
            found.append({"label": normalized, "url": normalized})
            seen.add(normalized)
    return found


def _url_for_domain(links, domain):
    for item in links:
        url = item["url"].lower()
        if domain in url:
            return item["url"]
    return None


def _github_profile_url(links):
    """Prefer the candidate's GitHub profile URL (github.com/<user>) over repository URLs."""
    fallback_repo = None
    for item in links:
        url = item["url"]
        parsed = urlparse(url)
        if "github.com" not in parsed.netloc.lower():
            continue
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) == 1:
            return url
        if fallback_repo is None and len(parts) >= 2:
            fallback_repo = f"https://github.com/{parts[0]}"
    return fallback_repo


def _personal_website_url(links):
    project_labels = {"live demo", "demo", "live", "github repository", "repository", "repo", "source code"}
    for item in links:
        url = item["url"]
        low = url.lower()
        label_low = (item.get("label") or "").strip().lower()
        if not low.startswith(("http://", "https://")):
            continue
        if any(d in low for d in ("linkedin.com", "github.com")):
            continue
        if label_low in project_labels:
            continue
        return url
    return None


def extract_name(text: str):
    ignore = {"resume", "curriculum vitae", "cv", "profile", "biodata", "portfolio", "contact", "about me"}
    role_words = {
        "developer", "engineer", "manager", "designer", "analyst", "consultant",
        "student", "intern", "specialist", "administrator", "programmer", "objective", "summary",
    }
    candidates = []
    for index, line in enumerate((text or "").splitlines()[:16]):
        candidate = _clean_line(line)
        candidate = re.sub(r"(?i)^name\s*[:\-]\s*", "", candidate).strip()
        low = candidate.lower()
        if not candidate or low in ignore or "@" in candidate or re.search(r"\d{7,}", candidate):
            continue
        if re.search(r"https?://|linkedin|github|portfolio", low):
            continue
        words = candidate.split()
        if not (2 <= len(words) <= 5 and len(candidate) <= 60) or any(ch in candidate for ch in "|@"):
            continue
        if any(word.strip(".,") in role_words for word in low.split()):
            continue
        if not all(re.fullmatch(r"[A-Za-z][A-Za-z'.-]*", word) for word in words):
            continue
        capitalization = sum(1 for word in words if word[:1].isupper() or word.isupper())
        candidates.append((index - min(capitalization, 2) * 0.1, candidate))
    return min(candidates, key=lambda item: item[0])[1] if candidates else None


def extract_location(text: str):
    """Best-effort detection of location in the header lines or explicit Location label."""
    header_block = "\n".join((text or "").splitlines()[:14])
    explicit = re.search(r"(?im)^(?:location|address|city)\s*[:\-]\s*([^\n|]{2,50})", header_block)
    if explicit:
        return _clean_line(explicit.group(1))
    city_state = re.search(
        r"\b(?:Ahmedabad|Bengaluru|Bangalore|Mumbai|Delhi|New Delhi|Pune|Hyderabad|Chennai|Kolkata|Jaipur|Surat|Vadodara|Rajkot|Indore|Noida|Gurugram|Chandigarh|Lucknow|Kochi|Nagpur)\b(?:,\s*[A-Za-z\s]{2,25})?",
        header_block,
        re.I,
    )
    return _clean_line(city_state.group(0)) if city_state else None


def _contains_skill(text: str, skill: str) -> bool:
    raw_text = text or ""
    if skill == "Go":
        # Avoid matching common English verb "go" in prose; require capitalized Go or Golang.
        return bool(re.search(r"(?<![A-Za-z0-9+#.])(?:Go|[Gg][Oo][Ll][Aa][Nn][Gg])(?![A-Za-z0-9+#.])", raw_text))
    if skill == "C":
        cleaned = re.sub(
            r"(?i)\b(?:grade|part|section|option|vitamin|type|track|appendix|category|group|level|class|block)\s+c\b",
            "",
            raw_text,
        )
        return bool(re.search(r"(?<![A-Za-z0-9+#.])C(?![A-Za-z0-9+#.)])", cleaned))
    pattern = r"(?<![a-z0-9+#.])" + re.escape(skill.lower()) + r"(?![a-z0-9+#.])"
    return re.search(pattern, raw_text.lower()) is not None


def extract_skills(text: str) -> list[str]:
    raw = text or ""
    lower = raw.lower()
    found: list[str] = []
    seen = set()

    for skill in SKILLS_DB:
        if _contains_skill(raw, skill) and skill.lower() not in seen:
            found.append(skill)
            seen.add(skill.lower())

    for alias, canonical in SKILL_ALIASES.items():
        if canonical.lower() in seen:
            continue
        pattern = r"(?<![a-z0-9+#.])" + re.escape(alias) + r"(?![a-z0-9+#.])"
        if re.search(pattern, lower):
            found.append(canonical)
            seen.add(canonical.lower())

    return found


def extract_education(text: str):
    results = []
    for pattern in DEGREE_PATTERNS:
        for match in re.finditer(pattern, text or "", re.I):
            value = match.group(0)
            if value not in results:
                results.append(value)
    return results


def extract_github(text: str, links=None):
    return _url_for_domain(extract_urls(text, links), "github.com")


def extract_linkedin(text: str, links=None):
    return _url_for_domain(extract_urls(text, links), "linkedin.com")


def extract_experience(text: str):
    return split_sections(text).get("experience", [])


def extract_projects(text: str):
    return split_sections(text).get("projects", [])


def extract_certifications(text: str):
    return split_sections(text).get("certifications", [])


def extract_languages(text: str):
    language_db = [
        "English", "Hindi", "Gujarati", "Sindhi", "Bengali", "Marathi", "Tamil",
        "Telugu", "Kannada", "Malayalam", "Punjabi", "Urdu", "French", "German", "Spanish",
    ]
    lower = (text or "").lower()
    return [lang for lang in language_db if re.search(r"\b" + re.escape(lang.lower()) + r"\b", lower)]


def extract_summary(text: str):
    return split_sections(text).get("summary", [])


def extract_resume_profile(text: str, hyperlinks=None) -> dict:
    links = extract_urls(text, hyperlinks)
    sections = split_sections(text)

    # Many real resumes use an unlabelled profile paragraph directly below the name.
    preamble = []
    for raw_line in (text or "").splitlines()[1:14]:
        line = _clean_line(raw_line)
        if not line:
            continue
        key = _heading_key(line)
        if key in {"contact", "personal details", "personal information"}:
            if preamble:
                break
            continue
        if key in ALL_HEADINGS:
            # Stop immediately at the first recognized section heading so section items
            # (e.g., Skills or Education) are never absorbed into the summary.
            break
        if "@" in line or re.search(r"\+?\d[\d .()-]{7,}", line) or re.search(r"https?://|linkedin|github\.com", line, re.I):
            continue
        preamble.append(line)
    if not sections["summary"] and preamble:
        sections["summary"] = preamble

    skills = extract_skills(text)
    email = extract_email(text)
    phone = extract_phone(text)
    name = extract_name(text)
    location = extract_location(text)
    education = sections["education"] or extract_education(text)

    exp_text = "\n".join(sections["experience"])
    proj_text = "\n".join(sections["projects"])
    ach_text = "\n".join(sections["experience"] + sections["projects"] + sections["achievements"])
    date_re = r"\b(?:19|20)\d{2}\b|\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{4}\b"

    exp_has_dates = bool(re.search(date_re, exp_text, re.I))
    exp_action_verbs = len(ACTION_VERBS_RE.findall(exp_text))
    proj_action_verbs = len(ACTION_VERBS_RE.findall(proj_text))
    total_action_verbs = len(ACTION_VERBS_RE.findall(text or ""))
    impact_matches = IMPACT_METRIC_RE.findall(ach_text)

    experience_is_training = bool(
        re.search(r"(?im)^\s*(?:professional\s+|technical\s+|industrial\s+|practical\s+)?training\b", text or "")
    ) and not bool(
        re.search(r"(?im)^\s*(?:work|professional)\s+experience\s*$", text or "")
    )

    profile = {
        "name": name,
        "email": email,
        "phone": phone,
        "location": location,
        "website": _personal_website_url(links),
        "skills": skills,
        "education": education,
        "experience": sections["experience"],
        "projects": sections["projects"],
        "certifications": sections["certifications"],
        "languages": sections["languages"] or extract_languages(text),
        "summary": sections["summary"],
        "linkedin": _url_for_domain(links, "linkedin.com"),
        "github": _github_profile_url(links),
        "links": links,
        "sections_found": [key for key, value in sections.items() if key != "other" and value],
        "extraction_warnings": [],
        "experience_is_training": experience_is_training,
        "has_dates": bool(re.search(date_re, text or "", re.I)),
        "experience_has_dates": exp_has_dates,
        "experience_action_verbs": exp_action_verbs,
        "project_action_verbs": proj_action_verbs,
        "has_quantified_achievements": bool(impact_matches),
        "impact_metric_count": len(impact_matches),
        "action_verb_count": total_action_verbs,
        "skills_section_present": bool(sections["skills"]),
        "line_count": len([ln for ln in (text or "").splitlines() if ln.strip()]),
    }
    if not email:
        profile["extraction_warnings"].append("Email address was not detected; verify the original resume.")
    if not phone:
        profile["extraction_warnings"].append("Phone number was not detected; verify the original resume.")
    if not links:
        profile["extraction_warnings"].append("No web links were detected. Hyperlinks may be absent or unsupported by the source document.")
    return profile


def _has(data, key):
    value = data.get(key)
    return bool(value and (not isinstance(value, (list, tuple, set, dict)) or len(value)))


def calculate_ats_breakdown(resume_data):
    """Return a balanced, discerning 100-point Resume Health heuristic with deduction notes.

    This is an explainable academic project rubric, not an official score from any ATS vendor.
    It rewards evidence, clarity, and substance rather than heading presence or keyword repetition.
    """
    recommendations: list[str] = []

    # 1. Contact Information (8 pts)
    missing_contact = []
    contact = 0
    if _has(resume_data, "name"):
        contact += 3
    else:
        missing_contact.append("name")
    if _has(resume_data, "email"):
        contact += 3
    else:
        missing_contact.append("email")
    if _has(resume_data, "phone"):
        contact += 2
    else:
        missing_contact.append("phone")
    contact_reason = (
        "Name, email, and phone detected."
        if not missing_contact
        else f"Missing or undetected: {', '.join(missing_contact)}."
    )
    if missing_contact:
        recommendations.append(f"Ensure your {', '.join(missing_contact)} appear in selectable text near the top header.")

    # 2. Professional Summary (8 pts)
    summary_lines = resume_data.get("summary") or []
    summary_words = len(" ".join(str(x) for x in summary_lines).split())
    if not summary_lines or summary_words == 0:
        summary = 0
        summary_reason = "No professional summary or career objective detected."
        recommendations.append("Add a concise 2–3 line professional summary highlighting your target role and core strengths.")
    elif summary_words < 16:
        summary = 4
        summary_reason = f"Summary is very brief ({summary_words} words); expand to 25–75 words with role focus."
        recommendations.append("Expand your summary slightly to mention core technologies and project/internship focus.")
    elif summary_words <= 110:
        summary = 8
        summary_reason = f"Clear summary detected ({summary_words} words)."
    else:
        summary = 6
        summary_reason = f"Summary is lengthy ({summary_words} words); tighten for quicker recruiter scanning."

    # 3. Technical Skills (14 pts)
    skills_list = resume_data.get("skills") or []
    skills_count = len(skills_list)
    has_skills_section = bool(resume_data.get("skills_section_present", True))
    skills = round(14 * min(skills_count / 12, 1), 1)
    if not has_skills_section and skills > 10:
        skills = 10.0
    if skills_count == 0:
        skills_reason = "No recognized technical skills detected."
        recommendations.append("Add a dedicated Technical Skills section grouped by languages, frameworks, and tools.")
    elif skills_count < 6:
        skills_reason = f"Only {skills_count} distinct technical skills detected; add relevant tools, databases, and frameworks you know."
        recommendations.append("List core databases, version control, and frameworks you have used in coursework or projects.")
    elif not has_skills_section:
        skills_reason = f"{skills_count} skills found in prose, but no dedicated Skills heading was detected (-4 max cap)."
        recommendations.append("Create an explicit 'Technical Skills' section so recruiters and parsers find skills immediately.")
    elif skills_count < 12:
        skills_reason = f"{skills_count} distinct skills detected; good foundation, room to group additional relevant tools."
    else:
        skills_reason = f"{skills_count} distinct technical skills clearly identified."

    # 4. Experience / Internship / Training Evidence (12 pts)
    exp_lines = resume_data.get("experience") or []
    exp_count = len(exp_lines)
    exp_dates = bool(resume_data.get("experience_has_dates", resume_data.get("has_dates")))
    exp_verbs = int(resume_data.get("experience_action_verbs", resume_data.get("action_verb_count", 0)))
    is_training = bool(resume_data.get("experience_is_training"))
    if exp_count == 0:
        experience = 0
        exp_reason = "No work experience, internship, or training section detected (freshers can compensate via strong projects)."
        recommendations.append("Include internships, industrial training, or freelance/teaching assistant work with dates and tasks.")
    elif is_training:
        experience = 4 + (2 if exp_dates else 0) + (2 if exp_verbs >= 2 else 0) + (1 if exp_count >= 3 else 0)
        experience = min(experience, 9)
        exp_reason = f"Training/internship lines detected ({exp_count} lines); scored fairly as pre-career training (max 9/12 without full work history)."
        if not exp_dates:
            recommendations.append("Add start and end dates (e.g., Jan 2025 – Jun 2025) to your training/internship entries.")
    else:
        experience = 4 + (3 if exp_dates else 0) + min(3, exp_verbs) + (2 if exp_count >= 3 else 0)
        experience = min(experience, 12)
        missing_exp = []
        if not exp_dates:
            missing_exp.append("dates")
        if exp_verbs < 2:
            missing_exp.append("action verbs")
        if exp_count < 3:
            missing_exp.append("detailed bullet points")
        exp_reason = (
            "Strong experience section with dates and action-oriented bullets."
            if not missing_exp
            else f"Experience detected ({exp_count} lines), reduced for missing {', '.join(missing_exp)}."
        )
        if missing_exp:
            recommendations.append(f"Strengthen experience bullets by adding {', '.join(missing_exp)}.")

    # 5. Projects Quality & Depth (14 pts)
    proj_lines = resume_data.get("projects") or []
    proj_count = len(proj_lines)
    proj_verbs = int(resume_data.get("project_action_verbs", 0))
    proj_text_lower = " ".join(str(x) for x in proj_lines).lower()
    has_tech_detail = any(w in proj_text_lower for w in ("technologies", "tech stack", "using ", "built with", "django", "react", "python", "java", "sql", "api"))
    has_repo_in_proj = "github" in proj_text_lower or bool(resume_data.get("github"))
    if proj_count == 0:
        projects = 0
        proj_reason = "No Projects section detected."
        recommendations.append("Add 2–3 academic or personal projects with tech stack, your implementation role, and GitHub links.")
    else:
        depth_pts = min(6.0, round(6.0 * min(proj_count / 8, 1), 1))
        verb_pts = min(4, proj_verbs)
        tech_pts = (2 if has_tech_detail else 0) + (2 if has_repo_in_proj else 0)
        projects = round(min(14.0, depth_pts + verb_pts + tech_pts), 1)
        gaps = []
        if proj_count < 5:
            gaps.append("more implementation details")
        if proj_verbs < 2:
            gaps.append("action verbs (built, designed, implemented)")
        if not has_tech_detail:
            gaps.append("explicit tech stack")
        if not has_repo_in_proj:
            gaps.append("GitHub/repository link")
        proj_reason = (
            "Detailed projects with technical stack and action verbs."
            if not gaps
            else f"Projects detected ({proj_count} lines); add {', '.join(gaps)} for full credit."
        )
        if gaps:
            recommendations.append(f"Improve project descriptions with {', '.join(gaps[:2])}.")

    # 6. Education & Credentials (10 pts)
    edu_lines = resume_data.get("education") or []
    certs = resume_data.get("certifications") or []
    if not edu_lines:
        education = 0
        edu_reason = "No education or degree information detected."
        recommendations.append("Add your degree (e.g., MCA / BCA / B.Tech), institution, and graduation year.")
    else:
        education = 8 + (2 if certs else 0)
        edu_reason = (
            "Education and certifications detected."
            if certs
            else "Education detected (8/10); adding relevant certifications earns the remaining 2 pts."
        )

    # 7. Achievements & Measurable Impact (12 pts)
    impact_count = int(resume_data.get("impact_metric_count", 0))
    if impact_count == 0 and resume_data.get("has_quantified_achievements"):
        impact_count = 1
    total_verbs = int(resume_data.get("action_verb_count", 0))
    if impact_count >= 3 and total_verbs >= 4:
        achievements = 12
        ach_reason = f"Strong measurable outcomes detected ({impact_count} quantified impact statements)."
    elif impact_count >= 1:
        achievements = 8
        ach_reason = f"{impact_count} quantified outcome(s) detected; add 2+ more measurable results across projects or work."
        recommendations.append("Quantify impact in more bullet points (e.g., response time reduced by 30%, tested across 50+ cases).")
    elif total_verbs >= 3:
        achievements = 4
        ach_reason = f"Action verbs used ({total_verbs}x), but no measurable project/work metrics detected (grade percentages do not count as impact)."
        recommendations.append("Add concrete metrics (users served, latency reduced, test coverage, dataset size) to project/work bullets.")
    else:
        achievements = 0
        ach_reason = "No measurable achievements or action-oriented bullet phrasing detected."
        recommendations.append("Rewrite passive descriptions starting with action verbs and measurable results.")

    # 8. Profile Links (5 pts)
    links_list = resume_data.get("links") or []
    link_count = len(links_list)
    if link_count >= 2 or (_has(resume_data, "linkedin") and _has(resume_data, "github")):
        links = 5
        links_reason = "Multiple profile/portfolio links detected."
    elif link_count == 1 or _has(resume_data, "linkedin") or _has(resume_data, "github"):
        links = 3
        links_reason = "Only 1 profile link detected; include both LinkedIn and GitHub/portfolio URLs."
        recommendations.append("Include clickable LinkedIn and GitHub profile URLs in your header.")
    else:
        links = 0
        links_reason = "No LinkedIn, GitHub, or portfolio links detected."
        recommendations.append("Add LinkedIn and GitHub links so recruiters can inspect your code and background.")

    # 9. Section Structure (9 pts)
    sections_found = set(resume_data.get("sections_found") or [])
    core_sections = {"summary", "skills", "experience", "projects", "education"}
    core_hit = len(sections_found & core_sections)
    extra_hit = len(sections_found - core_sections)
    structure = round(min(9.0, (core_hit / 5) * 7.5 + min(extra_hit, 2) * 0.75), 1)
    missing_core = sorted(core_sections - sections_found)
    structure_reason = (
        f"{len(sections_found)} standard sections detected."
        if not missing_core
        else f"{len(sections_found)} sections detected; missing standard headings: {', '.join(missing_core)}."
    )

    # 10. Readable Text & Length Balance (8 pts)
    text_length = int(resume_data.get("text_length", 0))
    if text_length < 150:
        readability = 0
        read_reason = "Very little selectable text extracted; layout or scan may block parsing."
    elif text_length < 500:
        readability = 3
        read_reason = f"Resume text is sparse ({text_length} chars); add richer project and skill details."
    elif text_length < 900:
        readability = 5
        read_reason = f"Readable text extracted ({text_length} chars), though slightly concise."
    elif text_length <= 6500:
        readability = 8
        read_reason = f"Well-proportioned selectable text ({text_length} chars)."
    else:
        readability = 5
        read_reason = f"Extracted text is very dense ({text_length} chars); consider condensing to 1–2 crisp pages."
        recommendations.append("Trim older or repetitive details to keep the resume concise (1–2 pages).")

    earned = {
        "Contact information": (contact, 8, contact_reason),
        "Professional summary": (summary, 8, summary_reason),
        "Technical skills": (skills, 14, skills_reason),
        "Experience / training evidence": (experience, 12, exp_reason),
        "Projects quality & depth": (projects, 14, proj_reason),
        "Education & credentials": (education, 10, edu_reason),
        "Achievements and impact": (achievements, 12, ach_reason),
        "Profile links": (links, 5, links_reason),
        "Section structure": (structure, 9, structure_reason),
        "Readability & length balance": (readability, 8, read_reason),
    }

    categories = [
        {"name": key, "earned": value, "out_of": limit, "reason": reason}
        for key, (value, limit, reason) in earned.items()
    ]
    total_score = round(sum(value for value, _, _ in earned.values()))
    total_score = max(0, min(100, total_score))

    deductions = [
        f"{c['name']} (-{round(c['out_of'] - c['earned'], 1)} pts): {c['reason']}"
        for c in categories
        if c["earned"] < c["out_of"]
    ]

    return {
        "categories": categories,
        "score": total_score,
        "deductions": deductions,
        "recommendations": recommendations[:6],
    }


def calculate_ats_score(resume_data):
    return calculate_ats_breakdown(resume_data)["score"]


def generate_ats_feedback(resume_data):
    feedback = []
    for label, key in (("Name", "name"), ("Email", "email"), ("Phone number", "phone")):
        ok = _has(resume_data, key)
        feedback.append(("✓ " if ok else "⚠ ") + (f"{label} detected" if ok else f"{label} not detected; check the source document"))
    for label, key in (
        ("Technical skills", "skills"),
        ("Experience / training", "experience"),
        ("Education", "education"),
        ("Projects", "projects"),
        ("Professional summary", "summary"),
        ("Profile links", "links"),
    ):
        found = _has(resume_data, key) or (key == "links" and (_has(resume_data, "linkedin") or _has(resume_data, "github")))
        feedback.append(("✓ " if found else "⚠ ") + (f"{label} detected" if found else f"{label} not detected or needs review"))
    if not resume_data.get("has_quantified_achievements"):
        feedback.append("⚠ No measurable impact metrics detected in projects/experience (numbers, % gains, scale).")
    if resume_data.get("extraction_warnings"):
        feedback.extend("⚠ " + warning for warning in resume_data["extraction_warnings"])
    return feedback


def extract_jd_skills(job_description):
    return extract_skills(job_description or "")


def compare_skills(resume_skills, jd_skills):
    resume_lookup = {skill.lower() for skill in (resume_skills or [])}
    matching = [skill for skill in (jd_skills or []) if skill.lower() in resume_lookup]
    missing = [skill for skill in (jd_skills or []) if skill.lower() not in resume_lookup]
    return matching, missing


def calculate_match_score(matching_skills, jd_skills):
    if not jd_skills:
        return 0.0
    return round(len(set(x.lower() for x in matching_skills)) / len(set(x.lower() for x in jd_skills)) * 100, 2)


def calculate_semantic_similarity(resume_text, job_description):
    if not resume_text.strip() or not job_description.strip():
        return 0.0
    use_local = os.environ.get("USE_LOCAL_EMBEDDINGS", "true").strip().lower() in ("1", "true", "yes")
    if use_local:
        try:
            model = get_embedding_model()
            embeddings = model.encode([resume_text[:12000], job_description[:12000]], normalize_embeddings=True)
            from numpy import dot

            raw = float(dot(embeddings[0], embeddings[1]))
            return round(max(0.0, min(100.0, raw * 100)), 2)
        except Exception as exc:
            logger.warning("Local SentenceTransformer unavailable (%s); using TF-IDF fallback.", type(exc).__name__)

    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity

    vectorizer = TfidfVectorizer(stop_words="english", ngram_range=(1, 2))
    matrix = vectorizer.fit_transform([resume_text[:12000], job_description[:12000]])
    sim = float(cosine_similarity(matrix[0:1], matrix[1:2])[0][0])
    # Scale TF-IDF similarity gently onto a 0-100 display range compatible with hybrid scoring.
    return round(max(0.0, min(100.0, sim * 180)), 2)


def calculate_hybrid_score(keyword_score, semantic_score):
    return round((float(keyword_score) * 0.65) + (float(semantic_score) * 0.35), 2)


def generate_job_match_insights(matching, missing, keyword_score, semantic_score, overall_score, semantic_used=True):
    """Return explainable alignment summary and honest improvement tips."""
    tips = []
    if overall_score >= 75:
        summary = "Strong alignment between your resume and the target role requirements."
    elif overall_score >= 50:
        summary = "Moderate alignment: core foundations match, though several target role skills or terms are missing."
    else:
        summary = "Low-to-moderate alignment: significant keyword or domain gaps exist against this job description."

    if matching:
        tips.append(f"Highlight your proven experience with {', '.join(matching[:5])} prominently in your summary and top project bullets.")
    if missing:
        tips.append(
            f"Review missing role skills ({', '.join(missing[:6])}). Only add ones you genuinely know or have practiced; otherwise treat them as learning priorities."
        )
    if semantic_used and semantic_score < 45 and keyword_score >= 50:
        tips.append("Your skills overlap, but phrasing differs from the job description. Mirror the role's domain terminology where accurate.")
    if not semantic_used:
        tips.append("Semantic similarity was unavailable for this run, so the score reflects keyword skill coverage only.")
    return {"summary": summary, "tips": tips}
