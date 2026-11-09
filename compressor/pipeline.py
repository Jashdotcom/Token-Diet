from compressor.relevance import score_chunks
from compressor.filtering import filter_low_value_chunks
from compressor.redundancy import remove_redundant_chunks

def compress_context(query, retrieved_results):
    """
    Compress retrieved context by scoring, filtering,
    and removing redundant chunks.
    """

    # Step 1: Score chunks based on relevance
    scored_results = score_chunks(query, retrieved_results)

    # Step 2: Remove low-relevance chunks
    filtered_chunks = filter_low_value_chunks(scored_results)

    # Step 3: Remove redundant chunks
    compressed_results = remove_redundant_chunks(filtered_chunks)

    return compressed_results
