from statistics import mean

from compressor.token_counter import calculate_compression_metrics


INSUFFICIENT_CONTEXT_ANSWER = (
    "The provided context does not contain enough information to answer this question."
)


def chunk_text(result):
    chunk = result["chunk"]
    return chunk if isinstance(chunk, str) else chunk.content


def chunk_details(results):
    details = []
    for result in results:
        chunk = result["chunk"]
        details.append({
            "content": chunk_text(result),
            "chunk_id": getattr(chunk, "id", None),
            "document": getattr(getattr(chunk, "document", None), "title", None),
            "chunk_index": getattr(chunk, "chunk_index", None),
            "similarity": result.get("similarity"),
            "relevance_score": result.get("relevance_score"),
        })
    return details


def context_metrics(original_results, compressed_results):
    original_context = "\n\n".join(chunk_text(item) for item in original_results)
    compressed_context = "\n\n".join(chunk_text(item) for item in compressed_results)
    metrics = calculate_compression_metrics(original_context, compressed_context)
    metrics["context_token_estimate_method"] = "whitespace-separated words"
    return metrics, original_context, compressed_context


def overall_quality_score(evaluation):
    if not isinstance(evaluation, dict):
        return None
    score = evaluation.get("overall_score")
    if isinstance(score, (int, float)) and not isinstance(score, bool):
        return float(score)
    criteria = [
        evaluation.get(name)
        for name in ("correctness", "relevance", "completeness", "faithfulness")
    ]
    if all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in criteria):
        return mean(criteria)
    return None


def quality_summary(results):
    normal_scores = []
    diet_scores = []
    reduced_quality = []
    for result in results:
        evaluation = result.get("manual_evaluation") or {}
        normal_score = overall_quality_score(evaluation.get("normal"))
        diet_score = overall_quality_score(evaluation.get("diet"))
        if normal_score is not None:
            normal_scores.append(normal_score)
        if diet_score is not None:
            diet_scores.append(diet_score)
        if normal_score is not None and diet_score is not None and diet_score < normal_score:
            reduced_quality.append(result.get("question_id"))

    scores = normal_scores + diet_scores
    return {
        "average_answer_quality_score": mean(scores) if scores else None,
        "answer_quality_status": "manually_reviewed" if scores else "requires_manual_review",
        "questions_where_compression_reduced_quality": reduced_quality,
    }
