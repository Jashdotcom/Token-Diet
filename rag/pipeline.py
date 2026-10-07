from documents.retrieval import retrieve_chunks
from compressor.pipeline import compress_context
from llm.prompt_builder import build_prompt
from llm.client import generate_answer

def answer_query(
        query,
        top_k=5,
        relevance_threshold=0.5,
        redundancy_threshold=0.85,

):
    #1. Retrieve relevant chunks
    retrieved_results = retrieve_chunks(
        query,
        top_k=top_k,
    )

    #2. Compress the retrieved context
    compressed_results = compress_context(
        retrieved_results,
        relevance_threshold=relevance_threshold,
        redundancy_threshold=redundancy_threshold,
    )

    #3. Build the LLM prompt
    prompt = build_prompt(
        query,
        compressed_results,
    )

    #4. Generate the final answer
    answer = generate_answer(prompt)
    return answer