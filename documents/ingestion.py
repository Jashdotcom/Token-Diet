from .chunking import chunk_text
from .models import Chunk
from .services import extract_text
from .embeddings import generate_embedding

def ingest_document(document):

    document.status = 'processing'
    document.save(update_fields=["status"])

    try:
        with document.file.open("rb") as uploaded_file:
            text = extract_text(uploaded_file, name=document.file.name)
        if not text or not text.strip():
            raise ValueError("The uploaded file contains no extractable text.")
        chunks = chunk_text(text)

        Chunk.objects.filter(document=document).delete()

        chunk_objects =[
            Chunk(
                document=document,
                content=content,
                chunk_index=index,
                token_count=len(content.split()),
                embedding=generate_embedding(content),
            )
            for index, content in enumerate(chunks)
        ]
        Chunk.objects.bulk_create(chunk_objects)

        document.status = "processed"
        document.save(update_fields=["status"])

        return chunk_objects

    except Exception:
        document.status = "failed"
        document.save(update_fields=["status"])
        raise

    