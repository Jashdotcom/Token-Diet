from documents.retrieval import retrieve_chunks
from llm.prompt_builder import build_prompt
from llm.client import generate_answer
import time

def normal_rag(query, top_k=5):

    start_time = time.perf_counter()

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
    generation_result = generate_answer(prompt)
    answer = generation_result["answer"]
    token_usage = generation_result["usage"]

    #4. Calculate Baseline metrics
    elapsed_time = time.perf_counter() - start_time

    metrics = {
        "retrieved_chunks": len(retrieved_results),
        "response_time_seconds": round(elapsed_time, 3),
        "token_usage": token_usage,
    }

    return{
        "answer": answer,
        "metrics": metrics,
    }