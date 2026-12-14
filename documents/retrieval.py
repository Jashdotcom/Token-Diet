import numpy as np

from .embeddings import generate_embedding
from .models import Chunk

def cosine_similarity(a, b):
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    if a.shape != b.shape or a.size == 0:
        return 0.0

    denominator = np.linalg.norm(a) * np.linalg.norm(b)
    if denominator == 0:
        return 0.0
    return float(np.dot(a, b) / denominator)

def retrieve_chunks(query, top_k=5):
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Query must not be empty.")
    if top_k < 1:
        raise ValueError("top_k must be at least 1.")

    query_embedding = generate_embedding(query)

    chunks = Chunk.objects.filter(
        document__status="processed",
    ).exclude(embedding=[])

    results = []
    seen_contents = set()

    for chunk in chunks:
        content = chunk.content.strip()

        if content in seen_contents:
            continue

        seen_contents.add(content)

        try:
            similarity = cosine_similarity(query_embedding, chunk.embedding)
        except (TypeError, ValueError):
            continue

        results.append({
            "chunk": chunk,
            "similarity": similarity
        })

    results.sort(
        key=lambda x: (x["similarity"], -x["chunk"].pk),
        reverse=True
    )

    return results[:top_k]