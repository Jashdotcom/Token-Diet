from rest_framework import generics
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework import viewsets

from .models import Document
from .serializers import DocumentSerializer
from .ingestion import ingest_document

class DocumentViewSet(viewsets.ModelViewSet):
    queryset = Document.objects.all()
    serializer_class = DocumentSerializer
    parser_classes = [MultiPartParser, FormParser]

    def perform_create(self, serializer):
        document = serializer.save()
        ingest_document(document)
        