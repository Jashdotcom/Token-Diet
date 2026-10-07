from rest_framework import serializers
from .models import Document

class DocumentSerializer(serializers.ModelSerializer):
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

        def validate_file(self,  value):
            allowed_extensions = [".pdf", ".txt", ".docx"]

            extension = value.name.lower().rsplit()(".", 1)[-1]

            if f".{extension}" not in allowed_extensions:
                raise serializers.ValidationError(
                    "Only PDF, TXT, and DOCX files are supported."
                )
            return value