from rest_framework import serializers


class ResumeAnalyzeSerializer(serializers.Serializer):
    resume_text = serializers.CharField(trim_whitespace=False)
    job_description = serializers.CharField(required=False, allow_blank=True, default="")
    analysis_mode = serializers.ChoiceField(
        choices=[("job_match", "Job Match"), ("health_check", "Resume Health Check")],
        required=False, default="job_match",
    )
    resume_filename = serializers.CharField(required=False, allow_blank=True, max_length=255, default="")


class ResumeImproveSerializer(serializers.Serializer):
    resume_text = serializers.CharField(trim_whitespace=False)
    job_description = serializers.CharField(required=False, allow_blank=True, default="")
    matching_skills = serializers.ListField(child=serializers.CharField(), required=False, default=list)
    missing_skills = serializers.ListField(child=serializers.CharField(), required=False, default=list)
    overall_match_score = serializers.FloatField(min_value=0, max_value=100)
