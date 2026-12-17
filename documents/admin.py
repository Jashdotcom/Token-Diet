
import logging

from django import forms
from django.contrib import admin, messages
from django.db import models

from .models import Document, Chunk
from .ingestion import ingest_document


logger = logging.getLogger(__name__)


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "file_type", "status", "uploaded_at")
    search_fields = ("title",)
    list_filter = ("status", "file_type")
    formfield_overrides = {
        models.FileField: {"widget": forms.FileInput},
    }

    def save_model(self, request, obj, form, change):
        # New documents always need processing.
        file_changed = not change

        # Check whether an existing document's file was replaced.
        if change:
            old_document = Document.objects.get(pk=obj.pk)

            old_file = old_document.file.name if old_document.file else None
            new_file = obj.file.name if obj.file else None

            file_changed = old_file != new_file

        # Save document first.
        super().save_model(request, obj, form, change)

        # Process new or replaced files.
        if file_changed and obj.file:
            try:
                ingest_document(obj)

                self.message_user(
                    request,
                    "Document uploaded and processed successfully.",
                    messages.SUCCESS,
                )

            except Exception:
                logger.exception("Document %s failed during admin ingestion.", obj.pk)
                self.message_user(
                    request,
                    "Document saved, but processing failed. Please check server logs.",
                    messages.ERROR,
                )


@admin.register(Chunk)
class ChunkAdmin(admin.ModelAdmin):
    list_display = ("id", "document", "chunk_index", "token_count")
    list_filter = ("document",)
