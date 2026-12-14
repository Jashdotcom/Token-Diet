def chunk_text(text, chunk_size=200, overlap=40):
    if chunk_size <= 0:
        raise ValueError("chunk_size must be greater than zero.")
    if overlap < 0:
        raise ValueError("overlap must not be negative.")
    if overlap >= chunk_size:
        raise ValueError("Overlap must be smaller than chunk_size")
    if not text.strip():
        return []

    words = text.split()

    chunks = []
    start = 0

    while start < len(words):
        end = min(start + chunk_size, len(words))

        chunk = " ".join(words[start:end])
        chunks.append(chunk)

        if end == len(words):
            break
        start += chunk_size - overlap

    return chunks