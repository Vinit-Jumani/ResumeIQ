from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("myapp", "0003_analysis_version_and_score_breakdown")]
    operations = [
        migrations.AddField(
            model_name="resumeanalysis",
            name="report_data",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
