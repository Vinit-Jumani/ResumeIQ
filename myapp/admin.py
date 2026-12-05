from django.contrib import admin
from .models import ResumeAnalysis


@admin.register(ResumeAnalysis)
class ResumeAnalysisAdmin(admin.ModelAdmin):
    list_display = ("created_at", "analysis_mode", "candidate_name", "ats_score", "overall_match_score")
    list_filter = ("analysis_mode", "created_at")
    search_fields = ("candidate_name", "resume_filename")
    readonly_fields = ("created_at",)
