from pathlib import Path

from rest_framework import serializers
from .models import Document


class DocumentSerializer(serializers.ModelSerializer):
    file = serializers.FileField(write_only=True)

    def validate_file(self, value):
        allowed_extensions = {".pdf", ".txt", ".docx"}
        extension = Path(value.name).suffix.lower()
        if extension not in allowed_extensions:
            raise serializers.ValidationError(
                "Only PDF, TXT, and DOCX files are supported."
            )
        return value

    class Meta:
        model = Document
        fields = [
            "id",
            "title",
            "file",
            "file_type",
            "uploaded_at",
            "status",
        ]
        read_only_fields = [
            "id",
            "uploaded_at",
            "status",
        ]
