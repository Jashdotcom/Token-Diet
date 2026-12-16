from math import isfinite

from django.db.models import Count
from django.shortcuts import render
from django.views.decorators.csrf import ensure_csrf_cookie

from documents.models import Chunk, Document
from rag.evaluation_dataset import load_evaluation_dataset
from rag.models import BenchmarkRun


def _number(value):
    if (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and isfinite(value)
    ):
        return value
    return None


def _mapping(value):
    return value if isinstance(value, dict) else {}


def benchmark_runs():
    return list(
        BenchmarkRun.objects.annotate(result_count=Count("results"))
        .prefetch_related("results")
        .order_by("-created_at", "-pk")
    )


def _result_count(run):
    count = getattr(run, "result_count", None)
    return count if count is not None else run.results.count()


def benchmark_run_status(run):
    summary = _mapping(run.summary)
    expected_count = summary.get("question_count")
    result_count = _result_count(run)
    if (
        not isinstance(expected_count, int)
        or isinstance(expected_count, bool)
        or expected_count < 1
        or result_count != expected_count
    ):
        return "incomplete"

    terminal_statuses = {"answered", "empty_context", "error", "failed"}
    return (
        "completed"
        if all(
            result.normal_status in terminal_statuses
            and result.diet_status in terminal_statuses
            for result in run.results.all()
        )
        else "incomplete"
    )


def benchmark_run_options(runs):
    return [
        {
            "id": run.pk,
            "created_at": run.created_at,
            "status": benchmark_run_status(run),
            "result_count": _result_count(run),
        }
        for run in runs
    ]


def latest_completed_benchmark_run(runs):
    return next(
        (run for run in runs if benchmark_run_status(run) == "completed"),
        None,
    )


def benchmark_case_questions():
    questions = {
        item["id"]: item["question"]
        for item in load_evaluation_dataset()
    }
    return [
        {
            "case_id": f"rag-{number:03d}",
            "question": questions.get(f"rag-{number:03d}", ""),
        }
        for number in range(1, 14)
    ]


def benchmark_chart_data(run):
    if run is None:
        return []
    rows = []
    for result in run.results.all()[:50]:
        normal_metrics = _mapping(result.normal_metrics)
        diet_metrics = _mapping(result.diet_metrics)
        normal_usage = _mapping(normal_metrics.get("token_usage"))
        diet_usage = _mapping(diet_metrics.get("token_usage"))
        rows.append({
            "case_id": result.question_id,
            "question_id": result.question_id,
            "question": result.question or "",
            "normal_prompt": _number(normal_usage.get("prompt_tokens")),
            "diet_prompt": _number(diet_usage.get("prompt_tokens")),
            "normal_total": _number(normal_usage.get("total_tokens")),
            "diet_total": _number(diet_usage.get("total_tokens")),
            "normal_latency": _number(normal_metrics.get("total_response_seconds")),
            "diet_latency": _number(diet_metrics.get("total_response_seconds")),
        })
    return rows


@ensure_csrf_cookie
def dashboard_home(request):
    runs = benchmark_runs()
    latest_run = latest_completed_benchmark_run(runs)
    summary = latest_run.summary if latest_run else {}
    documents = Document.objects.annotate(
        chunk_count=Count("chunks"),
    ).order_by("-uploaded_at")
    context = {
        "document_count": Document.objects.count(),
        "chunk_count": Chunk.objects.count(),
        "processed_count": Document.objects.filter(status="processed").count(),
        "failed_count": Document.objects.filter(status="failed").count(),
        "processing_count": Document.objects.filter(status="processing").count(),
        "question_count": len(load_evaluation_dataset()),
        "file_types": Document.objects.values("file_type").annotate(count=Count("id")).order_by("file_type"),
        "recent_documents": documents[:6],
        "latest_run": latest_run,
        "benchmark_runs": benchmark_run_options(runs),
        "benchmark_run_count": len(runs),
        "summary": summary,
        "chart_data": benchmark_chart_data(latest_run),
        "case_questions": benchmark_case_questions(),
    }
    return render(request, "dashboard/index.html", context)


@ensure_csrf_cookie
def documents_home(request):
    return render(request, "dashboard/documents.html")
