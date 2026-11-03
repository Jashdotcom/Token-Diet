from rag.benchmark import compare_pipelines
from rag.evaluation_dataset import evaluation_questions
import csv
from pathlib import Path

def run_benchmark():
    results = []

    for query in evaluation_questions:
        print(f"\nRunning benchmark for: {query}")

        result = compare_pipelines(query)
        results.append(result)

        print("Prompt token reduction: ",
            result["prompt_token_reduction_percent"],
            "%",
        )

    #Save results to CSV
    csv_path = Path(__file__).resolve().parent / "benchmark_results.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=[
                "query",
                "normal_prompt_tokens",
                "token_diet_prompt_tokens",
                "prompt_token_reduction_percent",
            ],
        )
        writer.writeheader()

        for result in results:
            writer.writerow({
                "query": result["query"],
                "normal_prompt_tokens": result["normal_rag"]["token_usage"]["prompt_tokens"],
                "token_diet_prompt_tokens": result["token_diet"]["token_usage"]["prompt_tokens"],
                "prompt_token_reduction_percent": result["prompt_token_reduction_percent"],
            })

    print(f"\nBenchmark results saved to: {csv_path}")

    #Calculate average metrics
    average_prompt_reduction = sum(
        result["prompt_token_reduction_percent"]
        for result in results
    ) / len(results)

    normal_times = [
        result["normal_rag"]["response_time_seconds"]
        for result in results
    ]

    token_diet_times = [
        result["token_diet"]["response_time_seconds"]
        for result in results
    ]

    average_normal_time = sum(normal_times) / len(normal_times)
    average_token_diet_time = sum(token_diet_times) / len(token_diet_times)

    print("\n===== Benchmark Summary =====")
    print(f"Average prompt token reduction: {average_prompt_reduction:.2f}%")
    print(f"Average Normal RAG response time: {average_normal_time:.3f} seconds")
    print(f"Average Token-Diet response time: {average_token_diet_time:.3f} seconds")
    
if __name__ == "__main__":
    run_benchmark()