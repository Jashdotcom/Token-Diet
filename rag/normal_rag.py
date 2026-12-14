import time

from documents.retrieval import retrieve_chunks
from llm.client import generate_answer
from llm.prompt_builder import build_prompt
from rag.metrics import INSUFFICIENT_CONTEXT_ANSWER, chunk_details, context_metrics


def normal_rag(query, top_k=5):
    start_time = time.perf_counter()

    retrieval_started = time.perf_counter()
    retrieved_results = retrieve_chunks(
        query,
        top_k=top_k,
    )
    retrieval_seconds = time.perf_counter() - retrieval_started
    token_metrics, original_context, _ = context_metrics(
        retrieved_results,
        retrieved_results,
    )

    if not retrieved_results:
        elapsed = time.perf_counter() - start_time
        return {
            "answer": INSUFFICIENT_CONTEXT_ANSWER,
            "metrics": {
                "retrieved_chunks": 0,
                "retrieval_latency_seconds": round(retrieval_seconds, 6),
                "compression_seconds": 0.0,
                "relevance_scoring_seconds": 0.0,
                "redundancy_removal_seconds": 0.0,
                "llm_generation_seconds": 0.0,
                "total_response_seconds": round(elapsed, 6),
                "response_time_seconds": round(elapsed, 6),
                "ttft": "Not supported",
                "token_usage": None,
                "token_usage_source": "No LLM request was made",
                **token_metrics,
                "retrieved_chunk_details": [],
                "compressed_chunk_details": [],
                "original_context": original_context,
                "compressed_context": original_context,
            },
        }

    prompt = build_prompt(query, retrieved_results)

    llm_started = time.perf_counter()
    generation_result = generate_answer(prompt)
    llm_seconds = time.perf_counter() - llm_started

    elapsed_time = time.perf_counter() - start_time
    usage = generation_result.get("usage") or {}

    metrics = {
        "retrieved_chunks": len(retrieved_results),
        "retrieval_latency_seconds": round(retrieval_seconds, 6),
        "compression_seconds": 0.0,
        "relevance_scoring_seconds": 0.0,
        "redundancy_removal_seconds": 0.0,
        "llm_generation_seconds": round(llm_seconds, 6),
        "total_response_seconds": round(elapsed_time, 6),
        "response_time_seconds": round(elapsed_time, 6),
        "ttft": "Not supported",
        "token_usage": usage,
        "token_usage_source": "LLM provider" if usage.get("total_tokens") is not None else "Unavailable",
        **token_metrics,
        "retrieved_chunk_details": chunk_details(retrieved_results),
        "compressed_chunk_details": chunk_details(retrieved_results),
        "original_context": original_context,
        "compressed_context": original_context,
    }

    return {
        "answer": generation_result["answer"],
        "metrics": metrics,
    }