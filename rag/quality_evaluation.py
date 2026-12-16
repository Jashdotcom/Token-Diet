import json
import logging
import math
import re
from collections import Counter

from django.utils import timezone
from openai import OpenAI

from rag.answer_evaluation import evaluator_configuration
from rag.models import BenchmarkRun


logger = logging.getLogger(__name__)
_VERDICTS = {"diet_wins", "tie", "normal_wins"}
_JUDGE_SYSTEM_PROMPT = """You are an impartial judge comparing two answers to the same question.
Score each answer from 1 to 5 for accuracy, completeness, and faithfulness to the
reference answer when one is provided. Use the same standards for both answers and do
not reward length by itself. Compare the answers and select exactly one verdict:
"diet_wins", "tie", or "normal_wins". Return only a JSON object with exactly these
keys: {"normal_score": 1, "diet_score": 1, "verdict": "tie", "rationale": "One sentence."}.
Both scores must be numeric from 1 to 5. The rationale must be one concise sentence."""


def answer_similarity_score(normal_answer, diet_answer):
    if not isinstance(normal_answer, str) or not isinstance(diet_answer, str):
        return None
    normal_tokens = re.findall(r"\w+", normal_answer.casefold())
    diet_tokens = re.findall(r"\w+", diet_answer.casefold())
    if not normal_tokens or not diet_tokens:
        return (
            100.0
            if normal_answer.strip().casefold() == diet_answer.strip().casefold()
            else 0.0
        )
    overlap = sum((Counter(normal_tokens) & Counter(diet_tokens)).values())
    precision = overlap / len(diet_tokens)
    recall = overlap / len(normal_tokens)
    if precision + recall == 0:
        return 0.0
    return round((2 * precision * recall / (precision + recall)) * 100, 2)


def _validate_comparison(content):
    try:
        payload = json.loads(content)
    except (TypeError, json.JSONDecodeError) as error:
        raise ValueError("Answer-quality judge returned malformed JSON.") from error
    if not isinstance(payload, dict):
        raise ValueError("Answer-quality judge response must be a JSON object.")

    scores = {}
    for field in ("normal_score", "diet_score"):
        value = payload.get(field)
        if (
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not math.isfinite(value)
            or not 1 <= value <= 5
        ):
            raise ValueError(f"{field} must be a number from 1 to 5.")
        scores[field] = float(value)

    verdict = payload.get("verdict")
    if verdict not in _VERDICTS:
        raise ValueError("verdict must be diet_wins, tie, or normal_wins.")
    rationale = payload.get("rationale")
    rationale_sentences = re.split(r"(?<=[.!?])\s+", rationale.strip()) if isinstance(rationale, str) else []
    if (
        not isinstance(rationale, str)
        or not rationale.strip()
        or len(rationale.strip()) > 500
        or "\n" in rationale.strip()
        or len(rationale_sentences) != 1
    ):
        raise ValueError("rationale must be one concise sentence.")
    return {
        **scores,
        "verdict": verdict,
        "rationale": rationale.strip(),
    }


def evaluate_answer_pair(question, normal_answer, diet_answer, expected_answer=""):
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
        f"Question:\n{question}\n\n"
        f"Reference answer (may be empty):\n{expected_answer or '[not provided]'}\n\n"
        f"Normal RAG answer:\n{normal_answer}\n\n"
        f"Token-Diet answer:\n{diet_answer}"
    )
    response = client.chat.completions.create(
        model=configuration["model"],
        temperature=0,
        messages=[
            {"role": "system", "content": _JUDGE_SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
    )
    if not response.choices or not response.choices[0].message.content:
        raise ValueError("Answer-quality judge returned an empty response.")
    return _validate_comparison(response.choices[0].message.content)


def evaluate_benchmark_run_quality(run, force=False):
    if not isinstance(run, BenchmarkRun):
        raise TypeError("run must be a BenchmarkRun instance.")

    counts = {"evaluated": 0, "failed": 0, "skipped": 0, "unchanged": 0}
    for result in run.results.all():
        if (
            result.quality_evaluation_status == "evaluated"
            and result.evaluated_at
            and not force
        ):
            counts["unchanged"] += 1
            continue

        if (
            result.normal_status not in {"answered", "empty_context"}
            or result.diet_status not in {"answered", "empty_context"}
            or not result.normal_answer.strip()
            or not result.diet_answer.strip()
        ):
            result.quality_evaluation_status = "skipped"
            result.quality_evaluation_error = (
                "Both pipeline answers must be present before quality evaluation."
            )
            result.auto_similarity_score = None
            result.judge_normal_score = None
            result.judge_diet_score = None
            result.judge_verdict = None
            result.judge_rationale = ""
            result.evaluated_at = None
            result.save(update_fields=[
                "quality_evaluation_status",
                "quality_evaluation_error",
                "auto_similarity_score",
                "judge_normal_score",
                "judge_diet_score",
                "judge_verdict",
                "judge_rationale",
                "evaluated_at",
            ])
            counts["skipped"] += 1
            continue

        result.auto_similarity_score = answer_similarity_score(
            result.normal_answer,
            result.diet_answer,
        )
        try:
            comparison = evaluate_answer_pair(
                question=result.question,
                normal_answer=result.normal_answer,
                diet_answer=result.diet_answer,
                expected_answer=result.expected_answer,
            )
        except Exception as error:
            logger.exception(
                "Answer-quality evaluation failed for benchmark result %s.",
                result.pk,
            )
            result.quality_evaluation_status = "failed"
            result.quality_evaluation_error = f"{type(error).__name__}: {error}"[:2000]
            result.judge_normal_score = None
            result.judge_diet_score = None
            result.judge_verdict = None
            result.judge_rationale = ""
            result.evaluated_at = None
            counts["failed"] += 1
        else:
            result.quality_evaluation_status = "evaluated"
            result.quality_evaluation_error = ""
            result.judge_normal_score = comparison["normal_score"]
            result.judge_diet_score = comparison["diet_score"]
            result.judge_verdict = comparison["verdict"]
            result.judge_rationale = comparison["rationale"]
            result.evaluated_at = timezone.now()
            counts["evaluated"] += 1

        result.save(update_fields=[
            "quality_evaluation_status",
            "quality_evaluation_error",
            "auto_similarity_score",
            "judge_normal_score",
            "judge_diet_score",
            "judge_verdict",
            "judge_rationale",
            "evaluated_at",
        ])
    return counts
