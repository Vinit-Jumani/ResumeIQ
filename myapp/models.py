from django.db import models


class ResumeAnalysis(models.Model):
    """Stores concise report metadata, not the uploaded resume document."""
    MODE_CHOICES = [("job_match", "Job Match"), ("health_check", "Resume Health Check")]
    created_at = models.DateTimeField(auto_now_add=True)
    browser_session_key = models.CharField(max_length=40, blank=True, db_index=True)
    analysis_version = models.CharField(max_length=20, default="legacy-v1", db_index=True)
    analysis_mode = models.CharField(max_length=20, choices=MODE_CHOICES, default="job_match")
    resume_filename = models.CharField(max_length=255, blank=True)
    candidate_name = models.CharField(max_length=255, blank=True)
    ats_score = models.PositiveSmallIntegerField(default=0)
    score_breakdown = models.JSONField(default=dict, blank=True)
    report_data = models.JSONField(default=dict, blank=True)
    keyword_score = models.FloatField(default=0)
    semantic_score = models.FloatField(default=0)
    overall_match_score = models.FloatField(default=0)
    matching_skills = models.JSONField(default=list, blank=True)
    missing_skills = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_analysis_mode_display()} - {self.created_at:%Y-%m-%d %H:%M}"
