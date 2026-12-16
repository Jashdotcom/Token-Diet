from django.urls import path
from rag.views import (
    BenchmarkResultView,
    BenchmarkRunInsightsView,
    BenchmarkRunQualityEvaluationView,
    BenchmarkRunsView,
    LatestBenchmarkView,
    QueryHistoryView,
    QueryView,
)

urlpatterns = [
    path("query/", QueryView.as_view(), name="rag-query"),
    path("history/", QueryHistoryView.as_view(), name="query-history"),
    path("benchmarks/", BenchmarkRunsView.as_view(), name="benchmark-runs"),
    path("benchmarks/latest/", LatestBenchmarkView.as_view(), name="latest-benchmark"),
    path(
        "benchmarks/<int:run_id>/evaluate-quality/",
        BenchmarkRunQualityEvaluationView.as_view(),
        name="benchmark-quality-evaluation",
    ),
    path("benchmarks/<int:run_id>/", BenchmarkRunInsightsView.as_view(), name="benchmark-insights"),
    path("benchmarks/results/<int:result_id>/", BenchmarkResultView.as_view(), name="benchmark-result"),
]