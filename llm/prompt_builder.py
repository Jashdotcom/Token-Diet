def build_context(compressed_results):
    context_parts = []

    for result in compressed_results:
        chunk = result["chunk"]

        if isinstance(chunk, str):
            content = chunk
        else:
            content = chunk.content

        context_parts.append(content)

    return "\n\n".join(context_parts)

def build_prompt(query, compressed_results):
    context = build_context(compressed_results)

    prompt = f"""Use the following context to answer the question.
               Context: {context}
               Question: {query}
               Answer: """

    return prompt.strip()