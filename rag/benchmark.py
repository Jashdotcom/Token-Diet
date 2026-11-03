from rag.normal_rag import normal_rag
from rag.pipeline import answer_query

def compare_pipelines(query):

    #Run Normal RAG
    normal_result = normal_rag(query)

    #Run Token-Diet
    token_diet_result = answer_query(query)

    #Extract metrics
    normal_metrics = normal_result["metrics"]
    token_diet_metrics = token_diet_result["metrics"]

    normal_prompt_tokens = normal_metrics["token_usage"]["prompt_tokens"]
    token_diet_prompt_tokens = token_diet_metrics["token_usage"]["prompt_tokens"]

    #Calculate prompt token reduction
    if normal_prompt_tokens > 0:
        prompt_reduction = (
            (normal_prompt_tokens - token_diet_prompt_tokens)
            / normal_prompt_tokens
        ) * 100
    else:
        prompt_reduction = 0

    return {
        "query": query,
        "normal_rag": normal_metrics,
        "token_diet": token_diet_metrics,
        "prompt_token_reduction_percent": round(prompt_reduction, 2),
    }