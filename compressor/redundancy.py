from documents.retrieval import cosine_similarity
from documents.embeddings import generate_embedding

def remove_redundant_chunks(results, threshold=0.85):

    selected = []
    selected_embeddings = []

    for result in results:
        chunk = result["chunk"]

        if isinstance(chunk, str):
            content = chunk
        else:
            content = chunk.content

        embedding = generate_embedding(content)

        is_redundant = False

        for selected_embedding in selected_embeddings:
            similarity = cosine_similarity(
                embedding,
                selected_embedding
            )

            if similarity >= threshold:
                is_redundant = True
                break

        if not is_redundant:
            selected.append(result)
            selected_embeddings.append(embedding)

    return selected