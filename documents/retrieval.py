import numpy as np

from .embeddings import generate_embedding
from .models import Chunk

def cosine_similarity(a,b):
    a = np.array(a)
    b = np.array(b)

    return np.dot(a,b) / (np.linalg.norm(a) * np.linalg.norm(b))

def retrieve_chunks(query, top_k=5):
    query_embedding = generate_embedding(query)

    chunks = Chunk.objects.exclude(embedding=[])

    results = []
    seen_contents = set()

    for chunk in chunks:
        content = chunk.content.strip()

        if content in seen_contents:
            continue

        seen_contents.add(content)

        similarity = cosine_similarity(
            query_embedding,
            chunk.embedding
        )

        results.append({
            "chunk": chunk,
            "similarity": similarity
        })

    results.sort(
        key=lambda x: x["similarity"],
        reverse=True
    )

    return results[:top_k]