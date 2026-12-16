import logging
import time

from compressor.relevance import score_chunks
from compressor.filtering import filter_low_value_chunks
from compressor.redundancy import remove_redundant_chunks

logger = logging.getLogger(__name__)


def compress_context(
    query,
    retrieved_results,
    relevance_threshold=0.0,
    redundancy_threshold=0.70,
):
    compressed_results, _ = compress_context_detailed(
        query,
        retrieved_results,
        relevance_threshold=relevance_threshold,
        redundancy_threshold=redundancy_threshold,
    )
    return compressed_results


def compress_context_detailed(
    query,
    retrieved_results,
    relevance_threshold=0.0,
    redundancy_threshold=0.70,
):
    try:
        scoring_started = time.perf_counter()
        scored_results = score_chunks(query, retrieved_results)
        scoring_seconds = time.perf_counter() - scoring_started

        filtering_started = time.perf_counter()
        filtered_results = filter_low_value_chunks(
            scored_results,
            threshold=relevance_threshold,
        )
        filtering_seconds = time.perf_counter() - filtering_started

        dropped_count = len(scored_results) - len(filtered_results)
        if dropped_count and filtered_results:
            logger.info(
                "Relevance threshold %.3f removed %d of %d scored chunks.",
                relevance_threshold,
                dropped_count,
                len(scored_results),
            )
        elif retrieved_results and not filtered_results:
            if scored_results:
                logger.warning(
                    "Relevance threshold %.3f removed all %d scored chunks; "
                    "retaining the highest-scoring retrieved chunk (score %.6f).",
                    relevance_threshold,
                    len(scored_results),
                    scored_results[0]["relevance_score"],
                )
                filtered_results = [scored_results[0]]
            else:
                logger.warning(
                    "Relevance scoring returned no results for %d retrieved chunks; "
                    "retaining the highest-ranked retrieved chunk.",
                    len(retrieved_results),
                )
                filtered_results = [retrieved_results[0]]

        redundancy_started = time.perf_counter()
        compressed_results = remove_redundant_chunks(
            filtered_results,
            similarity_threshold=redundancy_threshold,
        )
        redundancy_seconds = time.perf_counter() - redundancy_started
    except Exception:
        logger.exception(
            "Context compression failed for %d retrieved chunks; propagating the error.",
            len(retrieved_results),
        )
        raise

    if retrieved_results and not compressed_results:
        fallback_result = (
            filtered_results[0]
            if filtered_results
            else scored_results[0]
            if scored_results
            else retrieved_results[0]
        )
        logger.warning(
            "Redundancy removal returned no chunks; retaining one retrieved chunk."
        )
        compressed_results = [fallback_result]

    return compressed_results, {
        "relevance_scoring_seconds": scoring_seconds,
        "low_relevance_filtering_seconds": filtering_seconds,
        "redundancy_removal_seconds": redundancy_seconds,
        "compression_seconds": scoring_seconds + filtering_seconds + redundancy_seconds,
    }
