from .relevance import filter_by_relevance
from .redundancy import remove_redundant_chunks

def compress_context(results, relevance_threshold=0.5, redundancy_threshold=0.85):

    #Step 1: remove low-relevance chunks
    relevant_results = filter_by_relevance(
        results,
        threshold = relevance_threshold
    )

    #Step 2: Remove semantically redundant chunks
    compressed_results = remove_redundant_chunks(
        relevant_results,
        threshold=redundancy_threshold
    )

    return compressed_results