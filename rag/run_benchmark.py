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

    return results
    
if __name__ == "__main__":
    run_benchmark()