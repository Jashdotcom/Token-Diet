from django.urls import path
from rag.views import NormalRAGView

urlpatterns = [
    path("query/", NormalRAGView.as_view(), name="normal-rag-query"),
]