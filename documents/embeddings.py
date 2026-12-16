from functools import lru_cache
import os

from sentence_transformers import SentenceTransformer

MODEL_NAME = os.getenv("EMBEDDING_MODEL", "all-MiniLM-L6-v2")


@lru_cache(maxsize=1)
def get_embedding_model():
    return SentenceTransformer(MODEL_NAME)

def generate_embedding(text):
    if not text or not text.strip():
        raise ValueError("Text must not be empty.")

    embedding = get_embedding_model().encode(text)
    return embedding.tolist()