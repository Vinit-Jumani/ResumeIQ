from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("myapp", "0002_resumeanalysis_browser_session_key")]
    operations = [
        migrations.AddField(
            model_name="resumeanalysis",
            name="analysis_version",
            field=models.CharField(db_index=True, default="legacy-v1", max_length=20),
        ),
        migrations.AddField(
            model_name="resumeanalysis",
            name="score_breakdown",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
