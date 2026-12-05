import logging

from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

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
from .models import ResumeAnalysis
from .serializers import ResumeAnalyzeSerializer, ResumeImproveSerializer

logger = logging.getLogger(__name__)


@api_view(["GET"])
def health_check(request):
    return Response({"status": "ok", "application": "ResumeIQ API"})


@api_view(["POST"])
def analyze_resume(request):
    serializer = ResumeAnalyzeSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    data = serializer.validated_data
    resume_text = data["resume_text"].strip()
    job_description = data.get("job_description", "").strip()
    analysis_mode = data.get("analysis_mode", "job_match")
    resume_filename = data.get("resume_filename", "")
    if not resume_text:
        return Response({"error": "No readable text was found in the resume."}, status=400)
    if analysis_mode == "job_match" and not job_description:
        return Response({"job_description": ["A job description is required for Job Match mode."]}, status=400)

    resume_data = extract_resume_profile(resume_text)
    resume_data["text_length"] = len(resume_text)
    ats_breakdown = calculate_ats_breakdown(resume_data)
    ats_score = ats_breakdown["score"]
    ats_feedback = generate_ats_feedback(resume_data)

    if analysis_mode == "job_match":
        jd_skills = extract_jd_skills(job_description)
        matching_skills, missing_skills = compare_skills(resume_data["skills"], jd_skills)
        keyword_score = calculate_match_score(matching_skills, jd_skills)
        semantic_used = True
        try:
            semantic_score = calculate_semantic_similarity(resume_text, job_description)
            overall_match_score = calculate_hybrid_score(keyword_score, semantic_score)
            semantic_warning = ""
        except Exception:
            logger.exception("Semantic similarity model unavailable in API")
            semantic_used = False
            semantic_score = 0.0
            overall_match_score = keyword_score
            semantic_warning = "Semantic similarity could not be calculated; this score uses keyword coverage only."
        job_insights = generate_job_match_insights(
            matching_skills, missing_skills, keyword_score, semantic_score, overall_match_score, semantic_used=semantic_used
        )
        ai_job_description = job_description
    else:
        jd_skills, matching_skills, missing_skills = [], [], []
        keyword_score = semantic_score = overall_match_score = 0
        semantic_warning = ""
        job_insights = None
        ai_job_description = "No job description supplied. Perform a general resume health check and give resume-focused feedback. Do not report job-match scores."

    ai_warning = None
    try:
        ai_analysis = analyze_resume_with_ai(
            resume_text,
            ai_job_description,
            matching_skills,
            missing_skills,
            keyword_score,
            semantic_score,
            overall_match_score,
        )
    except Exception as exc:
        logger.warning("Gemini API analysis failed: %s", type(exc).__name__)
        ai_analysis = "AI analysis is temporarily unavailable. Rule-based results remain available."
        ai_warning = friendly_ai_error(exc)

    try:
        if not request.session.session_key:
            request.session.create()
        record = ResumeAnalysis.objects.create(
            browser_session_key=request.session.session_key,
            analysis_version="v2",
            analysis_mode=analysis_mode,
            resume_filename=resume_filename[:255],
            candidate_name=str(resume_data.get("name") or "")[:255],
            ats_score=int(ats_score or 0),
            score_breakdown=ats_breakdown,
            report_data={
                "data": resume_data,
                "ats_score": ats_score,
                "ats_feedback": ats_feedback,
                "ats_breakdown": ats_breakdown,
                "jd_skills": jd_skills,
                "matching": matching_skills,
                "missing": missing_skills,
                "keyword_score": keyword_score,
                "semantic_score": semantic_score,
                "overall": overall_match_score,
                "job_insights": job_insights,
                "ai_text": ai_analysis,
                "ai_warning": ai_warning or "",
                "analysis_warnings": [semantic_warning] if semantic_warning else [],
                "mode": analysis_mode,
                "filename": resume_filename,
                "profile_link_count": len(resume_data.get("links", [])),
            },
            keyword_score=float(keyword_score or 0),
            semantic_score=float(semantic_score or 0),
            overall_match_score=float(overall_match_score or 0),
            matching_skills=matching_skills,
            missing_skills=missing_skills,
        )
        history_id = record.id
    except Exception:
        logger.exception("Failed to save ResumeAnalysis record in API")
        history_id = None

    result = {
        "history_id": history_id,
        "analysis_mode": analysis_mode,
        "resume_data": resume_data,
        "ats_score": ats_score,
        "ats_feedback": ats_feedback,
        "ats_breakdown": ats_breakdown,
        "jd_skills": jd_skills,
        "matching_skills": matching_skills,
        "missing_skills": missing_skills,
        "keyword_score": keyword_score,
        "semantic_score": semantic_score,
        "overall_match_score": overall_match_score,
        "job_insights": job_insights,
        "ai_analysis": ai_analysis,
        "analysis_warnings": [semantic_warning] if semantic_warning else [],
    }
    if ai_warning:
        result["ai_warning"] = ai_warning
    return Response(result)


@api_view(["POST"])
def improve_resume(request):
    serializer = ResumeImproveSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    data = serializer.validated_data
    try:
        improved_resume = improve_resume_with_ai(
            data["resume_text"],
            data.get("job_description", ""),
            data.get("matching_skills", []),
            data.get("missing_skills", []),
            data["overall_match_score"],
        )
        return Response({"improved_resume": improved_resume})
    except Exception as exc:
        logger.warning("Gemini API resume improvement failed: %s", type(exc).__name__)
        return Response(
            {
                "error": friendly_ai_error(exc),
            },
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )


@api_view(["GET"])
def analysis_history(request):
    if not request.session.session_key:
        request.session.create()
    ResumeAnalysis.objects.filter(browser_session_key="").update(browser_session_key=request.session.session_key)
    records = ResumeAnalysis.objects.filter(browser_session_key=request.session.session_key)[:100]
    results = [
        {
            "id": x.id,
            "created_at": x.created_at.isoformat(),
            "analysis_mode": x.analysis_mode,
            "resume_filename": x.resume_filename,
            "candidate_name": x.candidate_name,
            "ats_score": x.ats_score,
            "keyword_score": x.keyword_score,
            "semantic_score": x.semantic_score,
            "overall_match_score": x.overall_match_score,
            "matching_skills": x.matching_skills,
            "missing_skills": x.missing_skills,
        }
        for x in records
    ]
    return Response({"count": len(results), "results": results})
