from django.urls import path
from rag.views import BenchmarkResultView, QueryHistoryView, QueryView

urlpatterns = [
    path("query/", QueryView.as_view(), name="rag-query"),
    path("history/", QueryHistoryView.as_view(), name="query-history"),
    path("benchmarks/results/<int:result_id>/", BenchmarkResultView.as_view(), name="benchmark-result"),
]