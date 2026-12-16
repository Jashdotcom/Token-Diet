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


def _complete_evaluation(evaluation):
    criteria = ("correctness", "relevance", "completeness", "faithfulness")
    for pipeline in ("normal", "token_diet"):
        result = _mapping(evaluation.get(pipeline))
        scores = [_number(result.get(criterion)) for criterion in criteria]
        explanations = _mapping(result.get("explanations"))
        overall = _number(result.get("overall_score"))
        if (
            any(score is None or not 1 <= score <= 5 for score in scores)
            or any(
                not isinstance(explanations.get(criterion), str)
                or not explanations[criterion].strip()
                for criterion in criteria
            )
            or overall is None
            or not 1 <= overall <= 5
            or abs(overall - sum(scores) / len(scores)) > 0.01
        ):
            return False
    return True


def benchmark_chart_data(run):
    if run is None:
        return []
    rows = []
    for result in run.results.all()[:50]:
        normal_metrics = _mapping(result.normal_metrics)
        diet_metrics = _mapping(result.diet_metrics)
        normal_usage = _mapping(normal_metrics.get("token_usage"))
        diet_usage = _mapping(diet_metrics.get("token_usage"))
        automated_evaluation = _mapping(result.automated_evaluation)
        valid_evaluation = (
            result.automated_evaluation_status == "evaluated"
            and _complete_evaluation(automated_evaluation)
        )
        rows.append({
            "question_id": result.question_id,
            "normal_prompt": _number(normal_usage.get("prompt_tokens")),
            "diet_prompt": _number(diet_usage.get("prompt_tokens")),
            "normal_total": _number(normal_usage.get("total_tokens")),
            "diet_total": _number(diet_usage.get("total_tokens")),
            "normal_latency": _number(normal_metrics.get("total_response_seconds")),
            "diet_latency": _number(diet_metrics.get("total_response_seconds")),
            "normal_quality": _number(
                _mapping(automated_evaluation.get("normal")).get("overall_score")
            ) if valid_evaluation else None,
            "diet_quality": _number(
                _mapping(automated_evaluation.get("token_diet")).get("overall_score")
            ) if valid_evaluation else None,
            "auto_similarity_score": _number(result.auto_similarity_score),
            "judge_normal_score": _number(result.judge_normal_score),
            "judge_diet_score": _number(result.judge_diet_score),
            "judge_verdict": result.judge_verdict,
            "judge_rationale": result.judge_rationale,
            "quality_evaluation_status": result.quality_evaluation_status,
        })
    return rows


def benchmark_quality_summary(run):
    results = list(run.results.all()) if run else []
    auto_scores = [
        value for row in results
        for value in [_number(row.auto_similarity_score)]
        if value is not None
    ]
    judge_rows = [
        row for row in results
        if row.quality_evaluation_status == "evaluated"
        and _number(row.judge_normal_score) is not None
        and _number(row.judge_diet_score) is not None
    ]

    def average(field):
        values = [
            value for row in judge_rows
            for value in [_number(getattr(row, field))]
            if value is not None
        ]
        return sum(values) / len(values) if values else None

    verdicts = {
        "diet_wins": sum(row.judge_verdict == "diet_wins" for row in judge_rows),
        "ties": sum(row.judge_verdict == "tie" for row in judge_rows),
        "normal_wins": sum(row.judge_verdict == "normal_wins" for row in judge_rows),
    }
    return {
        "evaluated_count": len(auto_scores),
        "judge_evaluated_count": len(judge_rows),
        "total_cases": len(results),
        "failed_count": sum(
            row.quality_evaluation_status == "failed" for row in results
        ),
        "skipped_count": sum(
            row.quality_evaluation_status == "skipped" for row in results
        ),
        "avg_auto_similarity": (
            sum(auto_scores) / len(auto_scores) if auto_scores else None
        ),
        "avg_normal_judge_score": average("judge_normal_score"),
        "avg_diet_judge_score": average("judge_diet_score"),
        "win_tie_loss": verdicts,
        "per_case_scores": [
            {
                "question_id": row.question_id,
                "repeat_index": row.repeat_index,
                "auto_similarity_score": _number(row.auto_similarity_score),
                "judge_normal_score": _number(row.judge_normal_score),
                "judge_diet_score": _number(row.judge_diet_score),
                "judge_verdict": row.judge_verdict,
                "judge_rationale": row.judge_rationale,
                "status": row.quality_evaluation_status,
            }
            for row in results
        ],
    }


def automated_quality_summary(run):
    rows = list(run.results.all()) if run else []
    evaluated = []
    for row in rows:
        evaluation = _mapping(row.automated_evaluation)
        if (
            row.automated_evaluation_status == "evaluated"
            and _complete_evaluation(evaluation)
        ):
            evaluated.append(evaluation)
    criteria = ("correctness", "relevance", "completeness", "faithfulness")
    metric_averages = {}
    for criterion in criteria:
        pipeline_averages = {}
        for pipeline in ("normal", "token_diet"):
            values = [
                _number(_mapping(item.get(pipeline)).get(criterion))
                for item in evaluated
            ]
            values = [value for value in values if value is not None]
            pipeline_averages[pipeline] = (
                sum(values) / len(values) if values else None
            )
        metric_averages[criterion] = pipeline_averages

    def overall_average(pipeline):
        values = [
            _number(_mapping(item.get(pipeline)).get("overall_score"))
            for item in evaluated
        ]
        values = [value for value in values if value is not None]
        return sum(values) / len(values) if values else None

    return {
        "evaluated_count": len(evaluated),
        "failed_count": sum(
            row.automated_evaluation_status == "failed"
            or (
                row.automated_evaluation_status == "evaluated"
                and not _complete_evaluation(_mapping(row.automated_evaluation))
            )
            for row in rows
        ),
        "skipped_count": sum(row.automated_evaluation_status == "skipped" for row in rows),
        "metrics": metric_averages,
        "normal_overall": overall_average("normal"),
        "token_diet_overall": overall_average("token_diet"),
    }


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
        "evaluation_summary": automated_quality_summary(latest_run),
        "quality_summary": benchmark_quality_summary(latest_run),
    }
    return render(request, "dashboard/index.html", context)


@ensure_csrf_cookie
def documents_home(request):
    return render(request, "dashboard/documents.html")
