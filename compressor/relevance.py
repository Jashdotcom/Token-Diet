def filter_by_relevance(results, threshold=0.5):
    filtered_results = [
        result
        for result in results
        if result["similarity"] >= threshold
    ]
    return filtered_results