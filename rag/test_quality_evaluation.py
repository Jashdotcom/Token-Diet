import json
import os
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase

from rag.models import BenchmarkResult, BenchmarkRun
from rag.quality_evaluation import (
    _validate_comparison,
    answer_similarity_score,
    evaluate_answer_pair,
    evaluate_benchmark_run_quality,
)


def _comparison(normal=4, diet=5, verdict="diet_wins"):
    return {
        "normal_score": normal,
        "diet_score": diet,
        "verdict": verdict,
        "rationale": "The Diet answer is more complete while remaining supported.",
    }


class AnswerQualityMetricTests(TestCase):
    def test_similarity_is_a_deterministic_token_f1_percentage(self):
        self.assertEqual(answer_similarity_score("Cat eats fish", "cat eats fish"), 100)
        self.assertEqual(answer_similarity_score("one two", "one three"), 50)
        self.assertEqual(answer_similarity_score("", "answer"), 0)
        self.assertEqual(answer_similarity_score("", ""), 100)
        self.assertIsNone(answer_similarity_score(None, "answer"))

    def test_comparative_judge_response_is_validated(self):
        self.assertEqual(
            _validate_comparison(json.dumps(_comparison()))["verdict"],
            "diet_wins",
        )
        for invalid in (
            {**_comparison(), "diet_score": 6},
            {**_comparison(), "normal_score": True},
            {**_comparison(), "verdict": "diet_wins_or_tie"},
            {**_comparison(), "rationale": "First sentence. Second sentence."},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                _validate_comparison(json.dumps(invalid))

    def test_judge_uses_configured_client_and_compares_both_answers(self):
        response = SimpleNamespace(choices=[
            SimpleNamespace(message=SimpleNamespace(content=json.dumps(_comparison())))
        ])
        with patch.dict(os.environ, {
            "EVALUATOR_LLM_API_KEY": "test-key",
            "EVALUATOR_LLM_MODEL": "test-model",
            "EVALUATOR_LLM_BASE_URL": "https://judge.invalid/v1",
        }, clear=True), patch("rag.quality_evaluation.OpenAI") as openai:
            openai.return_value.chat.completions.create.return_value = response
            result = evaluate_answer_pair(
                question="Question?",
                normal_answer="Normal answer.",
                diet_answer="Diet answer.",
                expected_answer="Reference answer.",
            )

        self.assertEqual(result["verdict"], "diet_wins")
        self.assertEqual(openai.call_args.kwargs["api_key"], "test-key")
        self.assertEqual(
            openai.call_args.kwargs["base_url"],
            "https://judge.invalid/v1",
        )
        request = openai.return_value.chat.completions.create.call_args.kwargs
        self.assertEqual(request["model"], "test-model")
        self.assertEqual(request["temperature"], 0)
        prompt = request["messages"][1]["content"]
        self.assertIn("Normal answer.", prompt)
        self.assertIn("Diet answer.", prompt)
        self.assertIn("Reference answer.", prompt)


class BenchmarkQualityServiceTests(TestCase):
    def setUp(self):
        self.run = BenchmarkRun.objects.create(summary={"question_count": 3})
        self.results = [
            BenchmarkResult.objects.create(
                run=self.run,
                question_id=f"rag-{index:03d}",
                question=f"Question {index}?",
                expected_answer="Reference answer.",
                normal_status="answered",
                diet_status="answered",
                normal_answer=normal,
                diet_answer=diet,
                manual_evaluation={"preserve": True},
            )
            for index, (normal, diet) in enumerate((
                ("A dog runs.", "A dog runs."),
                ("normal answer", "diet answer"),
                ("", "answer"),
            ), start=1)
        ]
        self.results[2].normal_status = "error"
        self.results[2].save(update_fields=["normal_status"])

    @patch("rag.quality_evaluation.evaluate_answer_pair")
    def test_evaluates_cases_independently_and_preserves_manual_review(self, judge):
        judge.side_effect = [_comparison(), RuntimeError("judge unavailable")]

        counts = evaluate_benchmark_run_quality(self.run)

        self.assertEqual(counts, {
            "evaluated": 1,
            "failed": 1,
            "skipped": 1,
            "unchanged": 0,
        })
        for result in self.results:
            result.refresh_from_db()
        self.assertEqual(self.results[0].auto_similarity_score, 100)
        self.assertEqual(self.results[0].judge_normal_score, 4)
        self.assertEqual(self.results[0].judge_diet_score, 5)
        self.assertEqual(self.results[0].judge_verdict, "diet_wins")
        self.assertIsNotNone(self.results[0].evaluated_at)
        self.assertEqual(self.results[0].manual_evaluation, {"preserve": True})
        self.assertEqual(self.results[1].quality_evaluation_status, "failed")
        self.assertEqual(self.results[1].auto_similarity_score, 50)
        self.assertIn("judge unavailable", self.results[1].quality_evaluation_error)
        self.assertEqual(self.results[2].quality_evaluation_status, "skipped")
        self.assertIsNone(self.results[2].auto_similarity_score)
        self.assertEqual(
            BenchmarkResult.objects.filter(auto_similarity_score__isnull=False).count(),
            2,
        )

    @patch("rag.quality_evaluation.evaluate_answer_pair")
    def test_successful_cases_are_idempotent_unless_forced(self, judge):
        judge.return_value = _comparison()

        evaluate_benchmark_run_quality(self.run)
        judge.reset_mock()
        judge.side_effect = None
        judge.return_value = _comparison()
        counts = evaluate_benchmark_run_quality(self.run)

        self.assertEqual(judge.call_count, 0)
        self.assertEqual(counts["unchanged"], 2)
        self.assertEqual(counts["evaluated"], 0)
        self.assertEqual(counts["failed"], 0)
        self.assertEqual(counts["skipped"], 1)
        evaluate_benchmark_run_quality(self.run, force=True)
        self.assertEqual(judge.call_count, 2)


class BenchmarkQualityRouteRemovalTests(TestCase):
    def test_dashboard_evaluation_route_is_removed(self):
        response = self.client.post("/api/benchmarks/1/evaluate-quality/")
        self.assertEqual(response.status_code, 404)

