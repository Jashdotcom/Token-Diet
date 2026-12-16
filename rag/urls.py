from django.urls import path
from rag.views import BenchmarkResultView, LatestBenchmarkView, QueryHistoryView, QueryView

urlpatterns = [
    path("query/", QueryView.as_view(), name="rag-query"),
    path("history/", QueryHistoryView.as_view(), name="query-history"),
    path("benchmarks/latest/", LatestBenchmarkView.as_view(), name="latest-benchmark"),
    path("benchmarks/results/<int:result_id>/", BenchmarkResultView.as_view(), name="benchmark-result"),
]