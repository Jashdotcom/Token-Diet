from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import DocumentViewSet
from .ingestion import ingest_document
from .views import DocumentViewSet
from docx import Document


router = DefaultRouter()
router.register("document", DocumentViewSet, basename="document")

urlpatterns = [
    path('',  include(router.urls)),
]