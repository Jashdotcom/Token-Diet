import time

from compressor.relevance import score_chunks
from compressor.filtering import filter_low_value_chunks
from compressor.redundancy import remove_redundant_chunks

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
    scoring_started = time.perf_counter()
    scored_results = score_chunks(query, retrieved_results)
    scoring_seconds = time.perf_counter() - scoring_started

    filtering_started = time.perf_counter()
    filtered_results = filter_low_value_chunks(
        scored_results,
        threshold=relevance_threshold,
    )
    filtering_seconds = time.perf_counter() - filtering_started

    redundancy_started = time.perf_counter()
    compressed_results = remove_redundant_chunks(
        filtered_results,
        similarity_threshold=redundancy_threshold,
    )

    redundancy_seconds = time.perf_counter() - redundancy_started
    return compressed_results, {
        "relevance_scoring_seconds": scoring_seconds,
        "low_relevance_filtering_seconds": filtering_seconds,
        "redundancy_removal_seconds": redundancy_seconds,
        "compression_seconds": scoring_seconds + filtering_seconds + redundancy_seconds,
    }
