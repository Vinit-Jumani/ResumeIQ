from django.urls import path
from .views import analyze_resume, improve_resume, analysis_history, health_check
from . import pages

urlpatterns = [
    path("", pages.home, name="home"),
    path("how-it-works/", pages.how_it_works, name="how_it_works"),
    path("analyzer/", pages.analyzer, name="analyzer"),
    path("history-page/", pages.history, name="history_page"),
    path("history/<int:record_id>/", pages.history_detail, name="history_detail"),
    path("parser/", pages.parser_report, name="parser_report"),
    path("health-report/", pages.health_report, name="health_report"),
    path("job-report/", pages.job_report, name="job_report"),
    path("job-descriptions/", pages.job_descriptions, name="job_descriptions"),
    path("settings/", pages.workspace_settings, name="workspace_settings"),
    path("improve/", pages.improve, name="improve"),
    path("download/<str:filetype>/", pages.download_improved, name="download_improved"),
    # API routes with a consistent /api/ prefix.
    path("api/health/", health_check, name="api_health"),
    path("api/analyze/", analyze_resume, name="analyze_resume"),
    path("api/improve-resume/", improve_resume, name="improve_resume"),
    path("api/history/", analysis_history, name="analysis_history"),
    # Backward-compatible short routes from the earlier project version.
    path("health/", health_check),
    path("analyze/", analyze_resume),
    path("improve-resume/", improve_resume),
    path("history/", analysis_history),
]
