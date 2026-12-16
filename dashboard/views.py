from math import isfinite

from django.db.models import Count
from django.shortcuts import render
from django.views.decorators.csrf import ensure_csrf_cookie

from documents.models import Chunk, Document
from rag.evaluation_dataset import load_evaluation_dataset
from rag.models import BenchmarkRun


BENCHMARK_CASE_IDS = tuple(f"rag-{number:03d}" for number in range(1, 14))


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
        {"case_id": case_id, "question": questions.get(case_id, "")}
        for case_id in BENCHMARK_CASE_IDS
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
            "normal_status": result.normal_status,
            "diet_status": result.diet_status,
        })
    return rows


def benchmark_insights_summary(rows):
    case_ids = BENCHMARK_CASE_IDS
    rows_by_case = {}
    for row in rows:
        case_id = row.get("case_id", row.get("question_id"))
        if case_id in case_ids and case_id not in rows_by_case:
            rows_by_case[case_id] = row
    cases = [rows_by_case.get(case_id, {}) for case_id in case_ids]

    prompt_pairs = [
        (row["normal_prompt"], row["diet_prompt"])
        for row in cases
        if _number(row.get("normal_prompt")) is not None
        and _number(row.get("diet_prompt")) is not None
    ]
    prompt_reductions = [
        (normal - diet) / normal * 100
        for normal, diet in prompt_pairs
        if normal > 0
    ]
    total_pairs = [
        (row["normal_total"], row["diet_total"])
        for row in cases
        if _number(row.get("normal_total")) is not None
        and _number(row.get("diet_total")) is not None
    ]
    normal_latencies = [
        row["normal_latency"]
        for row in cases
        if _number(row.get("normal_latency")) is not None
    ]
    diet_latencies = [
        row["diet_latency"]
        for row in cases
        if _number(row.get("diet_latency")) is not None
    ]

    def average(values):
        return sum(values) / len(values) if values else None

    def total_saved(pairs):
        return sum(normal - diet for normal, diet in pairs) if pairs else None

    normal_latency_average = average(normal_latencies)
    diet_latency_average = average(diet_latencies)
    latency_change = None
    if normal_latency_average is not None:
        if normal_latency_average > 0 and diet_latency_average is not None:
            latency_change = (
                (normal_latency_average - diet_latency_average)
                / normal_latency_average
                * 100
            )
        elif normal_latency_average == 0 and diet_latency_average == 0:
            latency_change = 0

    completed_statuses = {"answered", "empty_context"}
    normal_metric_fields = ("normal_prompt", "normal_total", "normal_latency")
    diet_metric_fields = ("diet_prompt", "diet_total", "diet_latency")

    def completed_count(status_field, metric_fields):
        return sum(
            row.get(status_field) in completed_statuses
            and all(_number(row.get(field)) is not None for field in metric_fields)
            for row in cases
        )

    cases_with_na = [
        case_id
        for case_id, row in zip(case_ids, cases)
        if (
            row.get("normal_status") not in completed_statuses
            or row.get("diet_status") not in completed_statuses
            or any(
                _number(row.get(field)) is None
                for field in normal_metric_fields + diet_metric_fields
            )
            or (
                _number(row.get("normal_prompt")) == 0
                and _number(row.get("diet_prompt")) is not None
            )
            or (
                _number(row.get("normal_latency")) == 0
                and _number(row.get("diet_latency")) not in (None, 0)
            )
        )
    ]

    return {
        "case_count": len(case_ids),
        "average_prompt_reduction_percentage": average(prompt_reductions),
        "average_normal_prompt_tokens": average(
            [normal for normal, _diet in prompt_pairs]
        ),
        "average_diet_prompt_tokens": average(
            [diet for _normal, diet in prompt_pairs]
        ),
        "prompt_tokens_saved": total_saved(prompt_pairs),
        "total_tokens_saved": total_saved(total_pairs),
        "average_normal_latency_seconds": normal_latency_average,
        "average_diet_latency_seconds": diet_latency_average,
        "latency_change_percentage": latency_change,
        "normal_completed_cases": completed_count("normal_status", normal_metric_fields),
        "diet_completed_cases": completed_count("diet_status", diet_metric_fields),
        "cases_with_na": cases_with_na,
    }


@ensure_csrf_cookie
def dashboard_home(request):
    runs = benchmark_runs()
    latest_run = latest_completed_benchmark_run(runs)
    chart_data = benchmark_chart_data(latest_run)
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
        "chart_data": chart_data,
        "insights_summary": benchmark_insights_summary(chart_data),
        "case_questions": benchmark_case_questions(),
    }
    return render(request, "dashboard/index.html", context)


@ensure_csrf_cookie
def documents_home(request):
    return render(request, "dashboard/documents.html")
