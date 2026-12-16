import logging

from django.conf import settings
from rest_framework import status, viewsets
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.renderers import BrowsableAPIRenderer, JSONRenderer
from rest_framework.response import Response

from .models import Document
from .serializers import DocumentSerializer
from .ingestion import ingest_document


logger = logging.getLogger(__name__)


class DocumentViewSet(viewsets.ModelViewSet):
    queryset = Document.objects.order_by("-uploaded_at")
    serializer_class = DocumentSerializer
    parser_classes = [MultiPartParser, FormParser]

    def get_renderers(self):
        if settings.DEBUG:
            return [JSONRenderer(), BrowsableAPIRenderer()]
        return [JSONRenderer()]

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