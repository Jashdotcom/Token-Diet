def build_context(compressed_results):
    context_parts = []

    for result in compressed_results:
        chunk = result["chunk"]

        if isinstance(chunk, str):
            content = chunk
        else:
            content = chunk.content

        if content.strip():
            context_parts.append(content.strip())

    return "\n\n".join(context_parts)

def build_prompt(query, compressed_results):
    context = build_context(compressed_results)

    prompt = f""" You are a helpful assistant that answers questions using the
provided context.

Instructions:
1. Answer the question using only the provided context.
2. Do not make up information.
3. If the context does not contain the answer, clearly say:
   "The provided context does not contain enough information
   to answer this question."
4. Give a clear and concise answer.

Context:
{context if context else "No relevant context was found."}

Question:
{query}

Answer:
"""

    return prompt.strip()

