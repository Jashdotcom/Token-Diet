from compressor.relevance import score_chunks
from compressor.filtering import filter_low_value_chunks
from compressor.redundancy import remove_redundant_chunks

def compress_context(
    query,
    retrieved_results,
    relevance_threshold=0.0,
    redundancy_threshold=0.70,
):
    """
    Score, filter, and remove redundant retrieved chunks.
    """

    # 1. Score chunks based on query relevance
    scored_results = score_chunks(query, retrieved_results)

    # 2. Remove low-relevance chunks
    filtered_results = filter_low_value_chunks(
        scored_results,
        threshold=relevance_threshold,
    )

    # 3. Remove redundant chunks
    compressed_results = remove_redundant_chunks(
        filtered_results,
        similarity_threshold=redundancy_threshold,
    )

    return compressed_results
