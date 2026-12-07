
import csv
import os

from rag.normal_rag import normal_rag
from rag.pipeline import answer_query


BENCHMARK_QUESTIONS = [
    "What is Retrieval-Augmented Generation (RAG)?",
    "Why does RAG retrieve information from external knowledge sources?",
    "How are documents processed before retrieval in a RAG system?",
    "What are embeddings, and why are they useful?",
    "How does cosine similarity help retrieve relevant chunks?",
    "What is the role of a vector database in RAG?",
    "How does a language model use retrieved context to generate an answer?",
    "How does context compression remove unnecessary information?",
    "What is the difference between low-relevance filtering and redundancy removal?",
    "What are the risks of excessive context compression, and how should a compression system be evaluated?",
]


def run_benchmark(top_k=5):
    results = []

    for index, question in enumerate(BENCHMARK_QUESTIONS, start=1):

        print(f"\nRunning question {index}/10: {question}")

        # 1. Run Normal RAG
        normal_result = normal_rag(
            question,
            top_k=top_k,
        )

        # 2. Run Token-Diet
        diet_result = answer_query(
            question,
            top_k=top_k,
            relevance_threshold=0.0,
            redundancy_threshold=0.70,
        )

        normal_metrics = normal_result["metrics"]
        diet_metrics = diet_result["metrics"]

        normal_tokens = normal_metrics["token_usage"]["total_tokens"]
        diet_tokens = diet_metrics["token_usage"]["total_tokens"]

        # 3. Identify whether Token-Diet generated an answer
        if diet_metrics["compressed_chunks"] == 0:
            diet_status = "empty_context"
            token_reduction = None

        else:
            diet_status = "answered"

            if normal_tokens > 0:
                token_reduction = round(
                    ((normal_tokens - diet_tokens) / normal_tokens) * 100,
                    2,
                )
            else:
                token_reduction = None

        # 4. Store benchmark results
        results.append({
            "question_number": index,
            "question": question,

            "diet_status": diet_status,

            "normal_answer": normal_result["answer"],
            "diet_answer": diet_result["answer"],

            "normal_prompt_tokens": normal_metrics["token_usage"]["prompt_tokens"],
            "diet_prompt_tokens": diet_metrics["token_usage"]["prompt_tokens"],

            "normal_total_tokens": normal_tokens,
            "diet_total_tokens": diet_tokens,

            "normal_response_time": normal_metrics["response_time_seconds"],
            "diet_response_time": diet_metrics["response_time_seconds"],

            "normal_retrieved_chunks": normal_metrics["retrieved_chunks"],
            "diet_retrieved_chunks": diet_metrics["retrieved_chunks"],
            "diet_compressed_chunks": diet_metrics["compressed_chunks"],

            "token_reduction_percentage": token_reduction,
        })

        # 5. Display results
        print("Normal RAG tokens:", normal_tokens)
        print("Token-Diet tokens:", diet_tokens)
        print("Token-Diet status:", diet_status)

        if token_reduction is not None:
            print("Token reduction:", token_reduction, "%")
        else:
            print("Token reduction: Not calculated")

    return results


def export_results(results):

    if not results:
        print("No benchmark results to export.")
        return

    os.makedirs("benchmark_results", exist_ok=True)

    filename = os.path.join(
        "benchmark_results",
        "token_diet_benchmark.csv",
    )

    with open(filename, "w", newline="", encoding="utf-8-sig") as file:

        writer = csv.DictWriter(
            file,
            fieldnames=results[0].keys(),
        )

        writer.writeheader()
        writer.writerows(results)

    print(f"\nBenchmark results saved to: {filename}")
