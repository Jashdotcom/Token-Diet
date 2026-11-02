from documents.retrieval import retrieve_chunks
from llm.prompt_builder import build_prompt
from llm.client import generate_answer

def normal_rag(query, top_k=5):

    #1. Retrieve Relevant Chunks
    retrieved_results = retrieve_chunks(
        query,
        top_k=top_k,
    )

    #2. Build prompt directly from retrieved chunks
    prompt = build_prompt(
        query,
        retrieved_results,
    )

    #3. Generate answer:
    answer = generate_answer(prompt)
    return answer