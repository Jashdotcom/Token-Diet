def filter_low_value_chunks(scored_results, threshold=0.0):
    """
    Remove chunks whose relevance score is below the threshold.
    """

    filtered_results = []

    for result in scored_results:
        if result["relevance_score"] >= threshold:
            filtered_results.append(result)

    return filtered_results