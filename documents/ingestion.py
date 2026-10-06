from .chunking.py import chunk_text
from .models.py import Chunk
from .services.py import extract_text

def ingest_document(document):
    text = extract_text(document.file.path)

    chunks = chunk_text(text)

    Chunk.objects.filter(document=document).delete()

    chunk_objects = [
        Chunk(
            document=document,
            content=content,
            chunk_index=index,
            token_count=len(content.split()),
        )
        for index, content in enumerate(chunks)
    ]
    Chunk.objects.bulk_create(chunk_objects)

    return chunk_objects