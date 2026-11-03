from rag.benchmark import compare_pipelines
from rag.evaluation_dataset import evaluation_questions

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

    return results

if __name__ == "__main__":
    run_benchmark()