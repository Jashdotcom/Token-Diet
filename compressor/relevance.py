from functools import lru_cache
import os

from sentence_transformers import CrossEncoder

MODEL_NAME = os.getenv(
    "RERANKER_MODEL",
    "cross-encoder/ms-marco-MiniLM-L6-v2",
)


@lru_cache(maxsize=1)
def get_reranker():
    return CrossEncoder(MODEL_NAME)

def score_chunks(query, retrieved_results):
    """
    Score retrieved chunks based on their relevance to the query.
    """

    if not retrieved_results:
        return []

    pairs = []

    for result in retrieved_results:
        chunk = result["chunk"]

        if isinstance(chunk, str):
            content = chunk
        else:
            content = chunk.content

        pairs.append((query, content))

    scores = get_reranker().predict(pairs)

    scored_results = []

    for result, score in zip(retrieved_results, scores):
        scored_result = result.copy()
        scored_result["relevance_score"] = float(score)
        scored_results.append(scored_result)

    scored_results.sort(
        key=lambda result: result["relevance_score"],
        reverse=True,
    )

    return scored_results