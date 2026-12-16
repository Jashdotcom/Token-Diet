import logging
import time

from compressor.pipeline import compress_context_detailed
from documents.retrieval import retrieve_chunks
from llm.client import generate_answer
from llm.prompt_builder import build_prompt
from rag.metrics import (
    INSUFFICIENT_CONTEXT_ANSWER,
    chunk_details,
    chunk_text,
    context_metrics,
)

logger = logging.getLogger(__name__)


def answer_query(
        query,
        top_k=5,
        relevance_threshold=0.0,
        redundancy_threshold=0.70,

):
    start_time = time.perf_counter()

    retrieval_started = time.perf_counter()
    retrieved_results = retrieve_chunks(
        query,
        top_k=top_k,
    )
    retrieval_seconds = time.perf_counter() - retrieval_started

    compressed_results, compression_timings = compress_context_detailed(
        query,
        retrieved_results,
        relevance_threshold=relevance_threshold,
        redundancy_threshold=redundancy_threshold,
    )
    token_metrics, original_context, compressed_context = context_metrics(
        retrieved_results,
        compressed_results,
    )

    if retrieved_results and token_metrics["compressed_tokens"] == 0:
        fallback_result = next(
            (
                result
                for result in retrieved_results
                if chunk_text(result).strip()
            ),
            None,
        )
        if fallback_result is not None:
            logger.warning(
                "Token-Diet compression returned zero tokens for %d retrieved chunks; "
                "falling back to the highest-ranked non-empty retrieved chunk.",
                len(retrieved_results),
            )
            compressed_results = [fallback_result]
            token_metrics, original_context, compressed_context = context_metrics(
                retrieved_results,
                compressed_results,
            )
        else:
            logger.warning(
                "Token-Diet retrieval returned %d chunks, but all contained empty text.",
                len(retrieved_results),
            )

    if not compressed_results or token_metrics["compressed_tokens"] == 0:
        elapsed = time.perf_counter() - start_time
        return{
            "answer": INSUFFICIENT_CONTEXT_ANSWER,
            "metrics": {
                "retrieved_chunks": len(retrieved_results),
                "compressed_chunks": 0,
                "response_time_seconds": round(elapsed, 6),
                "retrieval_latency_seconds": round(retrieval_seconds, 6),
                **compression_timings,
                "llm_generation_seconds": 0.0,
                "total_response_seconds": round(elapsed, 6),
                "ttft": "Not supported",
                "token_usage": None,
                "token_usage_source": "No LLM request was made",
                **token_metrics,
                "retrieved_chunk_details": chunk_details(retrieved_results),
                "compressed_chunk_details": [],
                "original_context": original_context,
                "compressed_context": compressed_context,
            },
        }

    prompt = build_prompt(query, compressed_results)

    llm_started = time.perf_counter()
    generation_result = generate_answer(prompt)
    llm_seconds = time.perf_counter() - llm_started

    answer = generation_result["answer"]
    token_usage = generation_result.get("usage") or {}

    elapsed_time = time.perf_counter() - start_time

    metrics = {
        "retrieved_chunks": len(retrieved_results),
        "compressed_chunks": len(compressed_results),
        "retrieval_latency_seconds": round(retrieval_seconds, 6),
        **compression_timings,
        "llm_generation_seconds": round(llm_seconds, 6),
        "total_response_seconds": round(elapsed_time, 6),
        "response_time_seconds": round(elapsed_time, 6),
        "ttft": "Not supported",
        "token_usage": token_usage,
        "token_usage_source": "LLM provider" if token_usage and token_usage.get("total_tokens") is not None else "Unavailable",
        **token_metrics,
        "retrieved_chunk_details": chunk_details(retrieved_results),
        "compressed_chunk_details": chunk_details(compressed_results),
        "original_context": original_context,
        "compressed_context": compressed_context,
    }

    return {
        "answer": answer,
        "metrics": metrics,
    }
