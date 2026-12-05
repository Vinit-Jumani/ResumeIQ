from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("myapp", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="resumeanalysis",
            name="browser_session_key",
            field=models.CharField(blank=True, db_index=True, max_length=40),
        ),
    ]
