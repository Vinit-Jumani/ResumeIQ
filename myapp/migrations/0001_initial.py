# Initial migration for analysis history.
from django.db import migrations, models

class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [migrations.CreateModel(name="ResumeAnalysis", fields=[
        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
        ("created_at", models.DateTimeField(auto_now_add=True)),
        ("analysis_mode", models.CharField(choices=[("job_match", "Job Match"), ("health_check", "Resume Health Check")], default="job_match", max_length=20)),
        ("resume_filename", models.CharField(blank=True, max_length=255)),
        ("candidate_name", models.CharField(blank=True, max_length=255)),
        ("ats_score", models.PositiveSmallIntegerField(default=0)),
        ("keyword_score", models.FloatField(default=0)),
        ("semantic_score", models.FloatField(default=0)),
        ("overall_match_score", models.FloatField(default=0)),
        ("matching_skills", models.JSONField(blank=True, default=list)),
        ("missing_skills", models.JSONField(blank=True, default=list)),
    ], options={"ordering": ["-created_at"]})]
