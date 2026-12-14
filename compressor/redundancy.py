from documents.retrieval import cosine_similarity
from documents.embeddings import generate_embedding

def remove_redundant_chunks(scored_results, similarity_threshold=0.70):
    """
    Remove chunks that contain highly similar information.
    """

    if not 0 <= similarity_threshold <= 1:
        raise ValueError("similarity_threshold must be between 0 and 1.")
    if not scored_results:
        return []

    unique_results = []
    unique_embeddings = []

    for result in scored_results:
        chunk = result["chunk"]

        if isinstance(chunk, str):
            content = chunk
        else:
            content = chunk.content

        if hasattr(chunk, "embedding") and chunk.embedding:
            embedding = chunk.embedding
        else:
            embedding = generate_embedding(content)

        is_duplicate=False

        for existing_embedding in unique_embeddings:
            similarity = cosine_similarity(embedding, existing_embedding)

            if similarity >= similarity_threshold:
                is_duplicate = True
                break

        if not is_duplicate:
            unique_results.append(result)
            unique_embeddings.append(embedding)

    return unique_results