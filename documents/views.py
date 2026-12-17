import logging

from django.conf import settings
from django.db.models import Count
from rest_framework.decorators import action
from rest_framework import mixins, status, viewsets
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.renderers import BrowsableAPIRenderer, JSONRenderer
from rest_framework.response import Response
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect

from .models import Chunk, Document
from .serializers import DocumentSerializer
from .ingestion import ingest_document


logger = logging.getLogger(__name__)


@method_decorator(csrf_protect, name="dispatch")
class DocumentViewSet(
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    queryset = Document.objects.order_by("-uploaded_at")
    serializer_class = DocumentSerializer
    parser_classes = [MultiPartParser, FormParser]
    lookup_value_regex = r"\d+"

    def get_renderers(self):
        if settings.DEBUG:
            return [JSONRenderer(), BrowsableAPIRenderer()]
        return [JSONRenderer()]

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
        except Exception:
            logger.exception("Document %s failed during ingestion.", document.pk)
            document.refresh_from_db()
            return Response(
                {
                    "document": self.get_serializer(document).data,
                    "error": (
                        "Document was uploaded but processing failed. "
                        "Please try again or contact support."
                    ),
                },
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        headers = self.get_success_headers(serializer.data)
        return Response(serializer.data, status=status.HTTP_201_CREATED, headers=headers)