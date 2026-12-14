
import csv
import os
from statistics import mean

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

        normal_result = None
        diet_result = None
        normal_error = None
        diet_error = None

        # Run Normal RAG independently
        try:
            normal_result = normal_rag(question, top_k=top_k)
        except Exception as error:
            normal_error = str(error)

        # Run Token-Diet independently
        try:
            diet_result = answer_query(
                question,
                top_k=top_k,
                relevance_threshold=0.0,
                redundancy_threshold=0.70,
            )
        except Exception as error:
            diet_error = str(error)

        normal_metrics = (
            normal_result["metrics"] if normal_result else {}
        )
        diet_metrics = (
            diet_result["metrics"] if diet_result else {}
        )

        normal_usage = normal_metrics.get("token_usage", {})
        diet_usage = diet_metrics.get("token_usage", {})

        normal_prompt = normal_usage.get("prompt_tokens")
        diet_prompt = diet_usage.get("prompt_tokens")

        normal_total = normal_usage.get("total_tokens")
        diet_total = diet_usage.get("total_tokens")

        normal_status = "answered" if normal_result else "error"

        if diet_error:
            diet_status = "error"
        elif diet_metrics.get("compressed_chunks", 0) == 0:
            diet_status = "empty_context"
        else:
            diet_status = "answered"

        # Prompt-token reduction measures input-token savings
        prompt_reduction = None

        if (
            diet_status == "answered"
            and normal_prompt is not None
            and diet_prompt is not None
            and normal_prompt > 0
        ):
            prompt_reduction = round(
                ((normal_prompt - diet_prompt) / normal_prompt) * 100,
                2,
            )

        # Total-token reduction is tracked separately
        total_reduction = None

        if (
            diet_status == "answered"
            and normal_total is not None
            and diet_total is not None
            and normal_total > 0
        ):
            total_reduction = round(
                ((normal_total - diet_total) / normal_total) * 100,
                2,
            )

        results.append({
            "question_number": index,
            "question": question,

            "normal_status": normal_status,
            "diet_status": diet_status,

            "normal_error": normal_error,
            "diet_error": diet_error,

            "normal_answer": (
                normal_result["answer"] if normal_result else ""
            ),
            "diet_answer": (
                diet_result["answer"] if diet_result else ""
            ),

            "normal_prompt_tokens": normal_prompt,
            "diet_prompt_tokens": diet_prompt,

            "normal_total_tokens": normal_total,
            "diet_total_tokens": diet_total,

            "normal_response_time": normal_metrics.get(
                "response_time_seconds"
            ),
            "diet_response_time": diet_metrics.get(
                "response_time_seconds"
            ),

            "normal_retrieved_chunks": normal_metrics.get(
                "retrieved_chunks"
            ),
            "diet_retrieved_chunks": diet_metrics.get(
                "retrieved_chunks"
            ),
            "diet_compressed_chunks": diet_metrics.get(
                "compressed_chunks"
            ),

            "prompt_token_reduction_percentage": prompt_reduction,
            "total_token_reduction_percentage": total_reduction,

            "answer_quality_review": (
                "pending_manual_review"
                if normal_result and diet_result and diet_status == "answered"
                else "not_comparable"
            ),
        })

        print("Normal RAG:", normal_status)
        print("Token-Diet:", diet_status)

        if prompt_reduction is not None:
            print("Prompt-token reduction:", prompt_reduction, "%")
        else:
            print("Prompt-token reduction: Not calculated")

    print_summary(results)

    return results


def print_summary(results):
    successful = [
        row for row in results
        if row["diet_status"] == "answered"
        and row["normal_status"] == "answered"
    ]

    reductions = [
        row["prompt_token_reduction_percentage"]
        for row in successful
        if row["prompt_token_reduction_percentage"] is not None
    ]

    normal_times = [
        row["normal_response_time"]
        for row in successful
        if row["normal_response_time"] is not None
    ]

    diet_times = [
        row["diet_response_time"]
        for row in successful
        if row["diet_response_time"] is not None
    ]

    print("\n========== BENCHMARK SUMMARY ==========")
    print("Total questions:", len(results))
    print("Successfully answered by both:", len(successful))
    print(
        "Token-Diet empty contexts:",
        sum(r["diet_status"] == "empty_context" for r in results),
    )
    print(
        "Token-Diet errors:",
        sum(r["diet_status"] == "error" for r in results),
    )

    if reductions:
        print(
            "Average prompt-token reduction:",
            round(mean(reductions), 2),
            "%",
        )
    else:
        print("Average prompt-token reduction: Not available")

    if normal_times and diet_times:
        print("Average Normal RAG response time:",
              round(mean(normal_times), 3), "seconds")
        print("Average Token-Diet response time:",
              round(mean(diet_times), 3), "seconds")

    print("=======================================")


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
