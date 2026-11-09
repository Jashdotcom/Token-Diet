from documents.retrieval import retrieve_chunks
from compressor.pipeline import compress_context
from llm.prompt_builder import build_prompt
from llm.client import generate_answer
import time

def answer_query(
        query,
        top_k=5,
        relevance_threshold=0.0,
        redundancy_threshold=0.70,

):
    start_time = time.perf_counter()

    #1. Retrieve relevant chunks
    retrieved_results = retrieve_chunks(
        query,
        top_k=top_k,
    )

    #2. Compress the retrieved context
    compressed_results = compress_context(
        query,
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
    generation_result = generate_answer(prompt)
    answer = generation_result["answer"]
    token_usage = generation_result["usage"]

    #5. Calculate Metrics
    elapsed_time = time.perf_counter() - start_time

    metrics = {
        "retrieved_chunks": len(retrieved_results),
        "compressed_chunks": len(compressed_results),
        "response_time_seconds": round(elapsed_time, 3),
        "token_usage": token_usage,
    }

    return{
        "answer": answer,
        "metrics": metrics,
    }