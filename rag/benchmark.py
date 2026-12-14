import csv
import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean

from django.conf import settings
from rag.evaluation_dataset import load_evaluation_dataset
from rag.models import BenchmarkResult, BenchmarkRun
from rag.normal_rag import normal_rag
from rag.pipeline import answer_query


logger = logging.getLogger(__name__)


def _usage(metrics):
    return metrics.get("token_usage") or {}


def _metric(metrics, name):
    value = metrics.get(name)
    return value if isinstance(value, (int, float)) else None


def _average_metric(rows, metrics_key, metric_name):
    values = [
        value
        for row in rows
        for value in [_metric(row[metrics_key], metric_name)]
        if value is not None
    ]
    return mean(values) if values else None


def _metric_values(rows, metrics_key, metric_name):
    return [
        value
        for row in rows
        for value in [_metric(row[metrics_key], metric_name)]
        if value is not None
    ]


def _percentage(saved, original):
    if original in (None, 0):
        return None
    return (saved / original) * 100


def summarize_results(results):
    normal_prompt = []
    diet_prompt = []
    normal_total = []
    diet_total = []
    prompt_reductions = []
    total_reductions = []

    def collect_usage(rows, normal_name, diet_name, metric_name):
        values = []
        for row in rows:
            normal_value = _usage(row[normal_name]).get(metric_name)
            diet_value = _usage(row[diet_name]).get(metric_name)
            if isinstance(normal_value, (int, float)) and isinstance(diet_value, (int, float)):
                values.append((normal_value, diet_value))
        return values

    prompt_pairs = collect_usage(results, "normal_metrics", "diet_metrics", "prompt_tokens")
    total_pairs = collect_usage(results, "normal_metrics", "diet_metrics", "total_tokens")
    normal_prompt = [pair[0] for pair in prompt_pairs]
    diet_prompt = [pair[1] for pair in prompt_pairs]
    normal_total = [pair[0] for pair in total_pairs]
    diet_total = [pair[1] for pair in total_pairs]

    for baseline, compressed in prompt_pairs:
        reduction = _percentage(baseline - compressed, baseline)
        if reduction is not None:
            prompt_reductions.append(reduction)
    for baseline, compressed in total_pairs:
        reduction = _percentage(baseline - compressed, baseline)
        if reduction is not None:
            total_reductions.append(reduction)

    def average_for(rows, metric):
        values = [
            value
            for row in rows
            for value in [_metric(row[metric], "total_response_seconds")]
            if value is not None
        ]
        return mean(values) if values else None

    def average_stage(rows, stage):
        values = [
            value
            for row in rows
            for value in [_metric(row["diet_metrics"], stage)]
            if value is not None
        ]
        return mean(values) if values else None

    failed = [
        row for row in results
        if row["normal_status"] == "error" or row["diet_status"] == "error"
    ]
    successful = [
        row for row in results
        if row["normal_status"] == "answered" and row["diet_status"] == "answered"
    ]
    normal_retrieval = _metric_values(
        results, "normal_metrics", "retrieval_latency_seconds"
    )
    diet_retrieval = _metric_values(
        results, "diet_metrics", "retrieval_latency_seconds"
    )
    normal_llm = _metric_values(
        results, "normal_metrics", "llm_generation_seconds"
    )
    diet_llm = _metric_values(
        results, "diet_metrics", "llm_generation_seconds"
    )
    return {
        "question_count": len(results),
        "successful_query_count": len(successful),
        "failed_query_count": len(failed),
        "empty_context_count": sum(
            row["normal_status"] == "empty_context"
            or row["diet_status"] == "empty_context"
            for row in results
        ),
        "normal_empty_context_count": sum(
            row["normal_status"] == "empty_context" for row in results
        ),
        "token_diet_empty_context_count": sum(
            row["diet_status"] == "empty_context" for row in results
        ),
        "average_prompt_token_reduction_percentage": (
            mean(prompt_reductions) if prompt_reductions else None
        ),
        "aggregate_prompt_token_reduction_percentage": _percentage(
            sum(normal_prompt) - sum(diet_prompt),
            sum(normal_prompt),
        ) if normal_prompt else None,
        "average_total_token_reduction_percentage": (
            mean(total_reductions) if total_reductions else None
        ),
        "aggregate_total_token_reduction_percentage": _percentage(
            sum(normal_total) - sum(diet_total),
            sum(normal_total),
        ) if normal_total else None,
        "average_normal_latency_seconds": average_for(results, "normal_metrics"),
        "average_token_diet_latency_seconds": average_for(results, "diet_metrics"),
        "average_successful_normal_latency_seconds": average_for(
            successful, "normal_metrics"
        ),
        "average_successful_token_diet_latency_seconds": average_for(
            successful, "diet_metrics"
        ),
        "average_normal_retrieval_latency_seconds": (
            mean(normal_retrieval) if normal_retrieval else None
        ),
        "average_token_diet_retrieval_latency_seconds": (
            mean(diet_retrieval) if diet_retrieval else None
        ),
        "average_retrieval_latency_seconds": (
            mean(normal_retrieval + diet_retrieval)
            if normal_retrieval or diet_retrieval
            else None
        ),
        "average_compression_latency_seconds": average_stage(
            results, "compression_seconds"
        ),
        "average_normal_llm_latency_seconds": (
            mean(normal_llm) if normal_llm else None
        ),
        "average_token_diet_llm_latency_seconds": (
            mean(diet_llm) if diet_llm else None
        ),
        "average_llm_latency_seconds": (
            mean(normal_llm + diet_llm) if normal_llm or diet_llm else None
        ),
        "average_answer_quality_score": None,
        "answer_quality_status": "requires_manual_review",
        "questions_where_compression_reduced_quality": [],
    }


def _run_one(question, top_k, relevance_threshold, redundancy_threshold, repeat_index):
    row = {
        "question_id": question["id"],
        "repeat_index": repeat_index,
        "question": question["question"],
        "expected_answer": question["expected_answer"],
        "category": question["category"],
        "source_documents": question.get("source_documents", []),
        "evaluation_status": "requires_manual_review",
        "normal_status": "error",
        "diet_status": "error",
        "normal_answer": "",
        "diet_answer": "",
        "normal_error": "",
        "diet_error": "",
        "normal_metrics": {},
        "diet_metrics": {},
    }

    try:
        result = normal_rag(question["question"], top_k=top_k)
        row["normal_answer"] = result["answer"]
        row["normal_metrics"] = result["metrics"]
        row["normal_status"] = (
            "answered" if result["metrics"].get("retrieved_chunks", 0) else "empty_context"
        )
    except Exception as error:
        row["normal_error"] = str(error)[:1000]
        logger.exception("Normal RAG failed for evaluation item %s", question["id"])

    try:
        result = answer_query(
            question["question"],
            top_k=top_k,
            relevance_threshold=relevance_threshold,
            redundancy_threshold=redundancy_threshold,
        )
        row["diet_answer"] = result["answer"]
        row["diet_metrics"] = result["metrics"]
        row["diet_status"] = (
            "answered" if result["metrics"].get("compressed_chunks", 0) else "empty_context"
        )
    except Exception as error:
        row["diet_error"] = str(error)[:1000]
        logger.exception("Token-Diet failed for evaluation item %s", question["id"])
    return row


def run_benchmark(
    question_ids=None,
    limit=None,
    top_k=5,
    relevance_threshold=0.0,
    redundancy_threshold=0.70,
    repeats=1,
    output_dir=None,
):
    if top_k < 1:
        raise ValueError("top_k must be at least 1.")
    if repeats < 1:
        raise ValueError("repeats must be at least 1.")
    if limit is not None and limit < 1:
        raise ValueError("limit must be at least 1.")
    if not 0 <= redundancy_threshold <= 1:
        raise ValueError("redundancy_threshold must be between 0 and 1.")

    questions = load_evaluation_dataset()
    if question_ids:
        selected = set(question_ids)
        questions = [question for question in questions if question["id"] in selected]
        missing = selected - {question["id"] for question in questions}
        if missing:
            raise ValueError(f"Unknown question IDs: {', '.join(sorted(missing))}")
    if limit is not None:
        questions = questions[:limit]
    if not questions:
        raise ValueError("No evaluation questions were selected.")

    configuration = {
        "top_k": top_k,
        "relevance_threshold": relevance_threshold,
        "redundancy_threshold": redundancy_threshold,
        "repeats": repeats,
    }
    run = BenchmarkRun.objects.create(configuration=configuration)
    results = []
    for repeat_index in range(1, repeats + 1):
        for question in questions:
            result = _run_one(
                question,
                top_k,
                relevance_threshold,
                redundancy_threshold,
                repeat_index,
            )
            result["run_id"] = run.pk
            results.append(result)
            BenchmarkResult.objects.create(
                run=run,
                question_id=result["question_id"],
                repeat_index=repeat_index,
                question=result["question"],
                expected_answer=result["expected_answer"],
                category=result["category"],
                normal_status=result["normal_status"],
                diet_status=result["diet_status"],
                normal_answer=result["normal_answer"],
                diet_answer=result["diet_answer"],
                normal_error=result["normal_error"],
                diet_error=result["diet_error"],
                normal_metrics=result["normal_metrics"],
                diet_metrics=result["diet_metrics"],
                evaluation_status=result["evaluation_status"],
            )

    summary = summarize_results(results)
    run.summary = summary
    run.save(update_fields=["summary"])
    exports = export_results(results, summary, output_dir=output_dir)
    return {"run_id": run.pk, "results": results, "summary": summary, "exports": exports}


def export_results(results, summary, output_dir=None):
    directory = Path(output_dir) if output_dir else Path(settings.BASE_DIR) / "benchmark_results"
    directory.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    suffix = uuid.uuid4().hex[:8]
    base = directory / f"token_diet_benchmark_{timestamp}_{suffix}"
    json_path = base.with_suffix(".json")
    csv_path = base.with_suffix(".csv")

    with json_path.open("w", encoding="utf-8") as result_file:
        json.dump({"summary": summary, "results": results}, result_file, indent=2, ensure_ascii=False)
    columns = [
        "run_id",
        "question_id",
        "repeat_index",
        "question",
        "expected_answer",
        "category",
        "source_documents",
        "normal_status",
        "diet_status",
        "normal_answer",
        "diet_answer",
        "normal_error",
        "diet_error",
        "normal_metrics",
        "diet_metrics",
        "evaluation_status",
    ]
    with csv_path.open("w", newline="", encoding="utf-8-sig") as result_file:
        writer = csv.DictWriter(result_file, fieldnames=columns)
        writer.writeheader()
        for result in results:
            row = result.copy()
            for field in ("source_documents", "normal_metrics", "diet_metrics"):
                row[field] = json.dumps(row[field], ensure_ascii=False)
            writer.writerow({column: row.get(column) for column in columns})
    return {"json": str(json_path), "csv": str(csv_path)}
