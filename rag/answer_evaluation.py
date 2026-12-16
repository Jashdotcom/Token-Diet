import json
import os
from statistics import mean

from openai import OpenAI


CRITERIA = ("correctness", "relevance", "completeness", "faithfulness")
RUBRIC_VERSION = "token-diet-answer-quality-v1"

_SYSTEM_PROMPT = """You are an impartial evaluator of a single answer to a user question.
Assess this answer independently; do not compare it with other answers or infer which
pipeline produced it. Apply the same rubric consistently and do not reward length by
itself. A concise answer that covers what is needed should score well.

Score each criterion from 1 to 5:
- correctness: factual accuracy against the reference answer when available and source evidence
- relevance: directly answers the question without irrelevant material
- completeness: includes the important information needed, without requiring unnecessary detail
- faithfulness: factual claims are supported by the supplied source context

Return only a JSON object with exactly these top-level keys:
{"question_id":"...","scores":{"correctness":1,"relevance":1,"completeness":1,"faithfulness":1},
 "explanations":{"correctness":"...","relevance":"...","completeness":"...","faithfulness":"..."},
 "overall_score":1,"warnings":[]}
Each explanation must be a short non-empty string. Each score must be numeric from 1 to 5.
The overall_score must be the mean of the four metric scores.
Use warnings for uncertainty or missing evidence; do not invent facts or scores."""


def evaluator_configuration():
    model = os.getenv("EVALUATOR_LLM_MODEL") or os.getenv("LLM_MODEL")
    api_key = os.getenv("EVALUATOR_LLM_API_KEY") or os.getenv("LLM_API_KEY")
    base_url = os.getenv("EVALUATOR_LLM_BASE_URL") or os.getenv("LLM_BASE_URL")
    if not model:
        raise RuntimeError("EVALUATOR_LLM_MODEL or LLM_MODEL must be configured.")
    if not api_key:
        raise RuntimeError(
            "EVALUATOR_LLM_API_KEY or LLM_API_KEY must be configured."
        )
    return {
        "model": model,
        "api_key": api_key,
        "base_url": base_url,
        "base_url_source": (
            "EVALUATOR_LLM_BASE_URL"
            if os.getenv("EVALUATOR_LLM_BASE_URL")
            else "LLM_BASE_URL fallback"
        ),
        "model_source": (
            "EVALUATOR_LLM_MODEL"
            if os.getenv("EVALUATOR_LLM_MODEL")
            else "LLM_MODEL fallback"
        ),
        "credentials_source": (
            "evaluator-specific"
            if os.getenv("EVALUATOR_LLM_API_KEY")
            else "answer-provider fallback"
        ),
    }


def _validate_response(content, question_id):
    try:
        payload = json.loads(content)
    except (TypeError, json.JSONDecodeError) as error:
        raise ValueError("Evaluator returned malformed JSON.") from error
    if not isinstance(payload, dict):
        raise ValueError("Evaluator response must be a JSON object.")
    if payload.get("question_id") != question_id:
        raise ValueError("Evaluator response question_id does not match the benchmark question.")

    scores = payload.get("scores")
    explanations = payload.get("explanations")
    if not isinstance(scores, dict) or not isinstance(explanations, dict):
        raise ValueError("Evaluator response is missing scores or explanations.")

    validated_scores = {}
    validated_explanations = {}
    for criterion in CRITERIA:
        score = scores.get(criterion)
        if (
            not isinstance(score, (int, float))
            or isinstance(score, bool)
            or not 1 <= score <= 5
        ):
            raise ValueError(f"Evaluator score for {criterion} must be from 1 to 5.")
        explanation = explanations.get(criterion)
        if not isinstance(explanation, str) or not explanation.strip():
            raise ValueError(f"Evaluator explanation for {criterion} is required.")
        validated_scores[criterion] = score
        validated_explanations[criterion] = explanation.strip()

    warnings = payload.get("warnings", [])
    if not isinstance(warnings, list) or any(
        not isinstance(warning, str) for warning in warnings
    ):
        raise ValueError("Evaluator warnings must be a list of strings.")
    overall_score = mean(validated_scores.values())
    reported_overall = payload.get("overall_score")
    if (
        not isinstance(reported_overall, (int, float))
        or isinstance(reported_overall, bool)
        or not 1 <= reported_overall <= 5
        or abs(reported_overall - overall_score) > 0.01
    ):
        raise ValueError("Evaluator overall_score must match the mean of its metric scores.")
    return {
        "question_id": question_id,
        **validated_scores,
        "explanations": validated_explanations,
        "overall_score": overall_score,
        "warnings": warnings,
    }


def evaluate_answer(question_id, question, answer, source_context, expected_answer=""):
    configuration = evaluator_configuration()
    client_options = {
        "api_key": configuration["api_key"],
        "timeout": 45.0,
        "max_retries": 2,
    }
    if configuration["base_url"]:
        client_options["base_url"] = configuration["base_url"]
    client = OpenAI(**client_options)
    prompt = (
        f"Question ID:\n{question_id}\n\n"
        f"Question:\n{question}\n\n"
        f"Reference answer (may be empty):\n{expected_answer or '[not provided]'}\n\n"
        f"Source context (may be empty):\n{source_context or '[no source context retrieved]'}\n\n"
        f"Answer to evaluate:\n{answer}"
    )
    response = client.chat.completions.create(
        model=configuration["model"],
        temperature=0,
        messages=[
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
    )
    if not response.choices or not response.choices[0].message.content:
        raise ValueError("Evaluator returned an empty response.")
    result = _validate_response(
        response.choices[0].message.content,
        question_id=question_id,
    )
    result["evaluator_model"] = configuration["model"]
    result["rubric_version"] = RUBRIC_VERSION
    return result
