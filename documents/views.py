import logging

from django.conf import settings
from django.db.models import Count
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework import status, viewsets
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.renderers import BrowsableAPIRenderer, JSONRenderer
from rest_framework.response import Response

from .deletion import DocumentDeletionError, delete_document
from .models import Chunk, Document
from .serializers import DocumentSerializer
from .ingestion import ingest_document


logger = logging.getLogger(__name__)


class DocumentViewSet(viewsets.ModelViewSet):
    queryset = Document.objects.order_by("-uploaded_at")
    serializer_class = DocumentSerializer
    parser_classes = [MultiPartParser, FormParser]
    lookup_value_regex = r"\d+"

    def get_renderers(self):
        if settings.DEBUG:
            return [JSONRenderer(), BrowsableAPIRenderer()]
        return [JSONRenderer()]

    def initialize_request(self, request, *args, **kwargs):
        if request.method.upper() == "DELETE":
            self.authentication_classes = [SessionAuthentication]
        return super().initialize_request(request, *args, **kwargs)

    def get_permissions(self):
        if getattr(self, "action", None) == "destroy":
            return [IsAuthenticated()]
        return super().get_permissions()

    @action(detail=False, methods=["get"], url_path="stats")
    def stats(self, request):
        status_counts = dict(
            Document.objects.values_list("status")
            .annotate(count=Count("id"))
        )
        return Response({
            "document_count": sum(status_counts.values()),
            "chunk_count": Chunk.objects.count(),
            "statuses": {
                name: status_counts.get(name, 0)
                for name in ("uploaded", "processing", "processed", "failed")
            },
        })

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        document = serializer.save()
        try:
            ingest_document(document)
        except Exception as error:
            logger.exception("Document %s failed during ingestion.", document.pk)
            document.refresh_from_db()
            return Response(
                {
                    "document": self.get_serializer(document).data,
                    "error": f"Document was uploaded but processing failed: {error}",
                },
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        headers = self.get_success_headers(serializer.data)
        return Response(serializer.data, status=status.HTTP_201_CREATED, headers=headers)

    def destroy(self, request, *args, **kwargs):
        document = self.get_object()
        try:
            delete_document(document.pk)
        except Document.DoesNotExist:
            return Response(
                {"detail": "Document was not found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        except DocumentDeletionError as error:
            logger.exception("Document %s could not be deleted safely.", document.pk)
            return Response({"detail": str(error)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        return Response(status=status.HTTP_204_NO_CONTENT)