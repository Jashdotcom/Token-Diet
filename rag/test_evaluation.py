import json
import os
import tempfile
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase

from rag.answer_evaluation import (
    _validate_response,
    evaluate_answer,
    evaluator_configuration,
)
from rag.benchmark import run_benchmark
from rag.models import BenchmarkResult, BenchmarkRun


def _judge_result(value=4):
    return {
        "correctness": value,
        "relevance": value,
        "completeness": value,
        "faithfulness": value,
        "explanations": {
            "correctness": "Supported by the evidence.",
            "relevance": "Addresses the question.",
            "completeness": "Includes the key information.",
            "faithfulness": "No unsupported claims.",
        },
        "overall_score": float(value),
        "warnings": [],
        "evaluator_model": "judge-model",
        "rubric_version": "token-diet-answer-quality-v1",
    }


class AutomatedEvaluationValidationTests(SimpleTestCase):
    def test_validates_scores_and_rejects_malformed_or_out_of_range_data(self):
        response = {
            "question_id": "rag-001",
            "scores": {
                "correctness": 5,
                "relevance": 4,
                "completeness": 3,
                "faithfulness": 2,
            },
            "explanations": {
                criterion: "Reason."
                for criterion in (
                    "correctness",
                    "relevance",
                    "completeness",
                    "faithfulness",
                )
            },
            "overall_score": 3.5,
            "warnings": [],
        }
        validated = _validate_response(json.dumps(response), "rag-001")
        self.assertEqual(validated["overall_score"], 3.5)
        response["scores"]["faithfulness"] = 6
        with self.assertRaisesRegex(ValueError, "faithfulness"):
            _validate_response(json.dumps(response), "rag-001")
        with self.assertRaisesRegex(ValueError, "malformed JSON"):
            _validate_response("{", "rag-001")

    def test_rejects_boolean_score_and_missing_explanation(self):
        response = {
            "question_id": "rag-001",
            "scores": {criterion: 4 for criterion in (
                "correctness", "relevance", "completeness", "faithfulness"
            )},
            "explanations": {criterion: "Reason." for criterion in (
                "correctness", "relevance", "completeness", "faithfulness"
            )},
            "overall_score": 4,
            "warnings": [],
        }
        response["scores"]["correctness"] = True
        with self.assertRaisesRegex(ValueError, "correctness"):
            _validate_response(json.dumps(response), "rag-001")
        response["scores"]["correctness"] = 4
        response["explanations"]["relevance"] = ""
        with self.assertRaisesRegex(ValueError, "relevance"):
            _validate_response(json.dumps(response), "rag-001")

    def test_evaluator_can_use_separate_provider_configuration(self):
        response_data = {
            "question_id": "rag-001",
            "scores": {criterion: 4 for criterion in (
                "correctness", "relevance", "completeness", "faithfulness"
            )},
            "explanations": {criterion: "Reason." for criterion in (
                "correctness", "relevance", "completeness", "faithfulness"
            )},
            "overall_score": 4,
            "warnings": [],
        }
        response = SimpleNamespace(choices=[
            SimpleNamespace(message=SimpleNamespace(content=json.dumps(response_data)))
        ])
        with patch.dict(os.environ, {
            "LLM_API_KEY": "answer-key",
            "LLM_MODEL": "answer-model",
            "LLM_BASE_URL": "https://answer.invalid/v1",
            "EVALUATOR_LLM_API_KEY": "judge-key",
            "EVALUATOR_LLM_MODEL": "judge-model",
            "EVALUATOR_LLM_BASE_URL": "https://judge.invalid/v1",
        }, clear=True), patch("rag.answer_evaluation.OpenAI") as openai:
            openai.return_value.chat.completions.create.return_value = response
            result = evaluate_answer(
                "rag-001",
                "Question",
                "Answer",
                "Evidence",
                "Reference",
            )
        self.assertEqual(result["evaluator_model"], "judge-model")
        self.assertEqual(openai.call_args.kwargs["api_key"], "judge-key")
        self.assertEqual(openai.call_args.kwargs["base_url"], "https://judge.invalid/v1")
        self.assertEqual(
            openai.return_value.chat.completions.create.call_args.kwargs["model"],
            "judge-model",
        )

    def test_evaluator_configuration_labels_shared_provider_fallback(self):
        with patch.dict(os.environ, {
            "LLM_API_KEY": "answer-key",
            "LLM_MODEL": "answer-model",
            "LLM_BASE_URL": "https://answer.invalid/v1",
        }, clear=True):
            configuration = evaluator_configuration()
        self.assertEqual(configuration["model_source"], "LLM_MODEL fallback")
        self.assertEqual(
            configuration["credentials_source"],
            "answer-provider fallback",
        )
        self.assertEqual(
            configuration["base_url_source"],
            "LLM_BASE_URL fallback",
        )


class EvaluateBenchmarkCommandTests(TestCase):
    def setUp(self):
        self.run = BenchmarkRun.objects.create()
        self.result = BenchmarkResult.objects.create(
            run=self.run,
            question_id="rag-001",
            question="What is relevant?",
            expected_answer="The reference answer.",
            normal_status="answered",
            diet_status="answered",
            normal_answer="Normal answer.",
            diet_answer="Diet answer.",
            normal_metrics={"original_context": "Shared source evidence."},
            diet_metrics={"original_context": "Shared source evidence."},
            evaluation_status="manually_reviewed",
            manual_evaluation={"normal": {"correctness": 5}, "diet": {"correctness": 4}},
        )

    @patch("rag.management.commands.evaluate_benchmark.evaluator_configuration")
    @patch("rag.management.commands.evaluate_benchmark.evaluate_answer")
    def test_persists_blind_pipeline_scores_without_overwriting_manual_review(
        self, evaluate, configuration
    ):
        evaluate.side_effect = [_judge_result(4), _judge_result(5)]
        configuration.return_value = {
            "model": "judge-model",
            "model_source": "EVALUATOR_LLM_MODEL",
            "credentials_source": "evaluator-specific",
            "base_url_source": "EVALUATOR_LLM_BASE_URL",
            "base_url": "https://judge.invalid/v1",
        }
        output = StringIO()
        call_command(
            "evaluate_benchmark",
            "--run-id",
            str(self.run.pk),
            stdout=output,
        )
        self.result.refresh_from_db()
        self.assertEqual(self.result.automated_evaluation_status, "evaluated")
        self.assertEqual(self.result.automated_evaluation["normal"]["overall_score"], 4.0)
        self.assertEqual(self.result.automated_evaluation["token_diet"]["overall_score"], 5.0)
        self.assertEqual(
            self.result.automated_evaluation["metadata"]["model"],
            "judge-model",
        )
        self.assertEqual(self.result.evaluation_status, "manually_reviewed")
        self.assertEqual(
            self.result.manual_evaluation["normal"]["correctness"],
            5,
        )
        self.assertEqual(BenchmarkResult.objects.count(), 1)
        self.assertEqual(evaluate.call_count, 2)
        first_call, second_call = evaluate.call_args_list
        self.assertEqual(first_call.kwargs["question"], second_call.kwargs["question"])
        self.assertEqual(first_call.kwargs["expected_answer"], second_call.kwargs["expected_answer"])
        self.assertEqual(first_call.kwargs["source_context"], second_call.kwargs["source_context"])
        self.assertNotIn("pipeline", first_call.kwargs)
        self.assertNotIn("pipeline", second_call.kwargs)

    @patch("rag.management.commands.evaluate_benchmark.evaluator_configuration")
    @patch("rag.management.commands.evaluate_benchmark.evaluate_answer")
    def test_failures_are_recorded_and_retried_without_duplicate_records(
        self, evaluate, configuration
    ):
        evaluate.side_effect = [RuntimeError("provider unavailable"), _judge_result(), _judge_result()]
        configuration.return_value = {
            "model": "judge-model",
            "model_source": "LLM_MODEL fallback",
            "credentials_source": "answer-provider fallback",
            "base_url_source": "LLM_BASE_URL fallback",
            "base_url": "https://answer.invalid/v1",
        }
        call_command("evaluate_benchmark", "--run-id", str(self.run.pk), stdout=StringIO())
        self.result.refresh_from_db()
        self.assertEqual(self.result.automated_evaluation_status, "failed")
        self.assertIsNone(self.result.automated_evaluation["normal"])
        self.assertIn("provider unavailable", self.result.evaluation_error)
        call_command("evaluate_benchmark", "--run-id", str(self.run.pk), stdout=StringIO())
        self.result.refresh_from_db()
        self.assertEqual(self.result.automated_evaluation_status, "evaluated")
        self.assertEqual(BenchmarkResult.objects.count(), 1)

    @patch("rag.management.commands.evaluate_benchmark.evaluate_answer")
    def test_skips_incomplete_benchmark_results_without_calling_the_judge(self, evaluate):
        self.result.diet_status = "error"
        self.result.diet_answer = ""
        self.result.save(update_fields=["diet_status", "diet_answer"])
        call_command("evaluate_benchmark", "--run-id", str(self.run.pk), stdout=StringIO())
        self.result.refresh_from_db()
        self.assertEqual(self.result.automated_evaluation_status, "skipped")
        evaluate.assert_not_called()

    @patch("rag.management.commands.evaluate_benchmark.evaluator_configuration")
    @patch("rag.management.commands.evaluate_benchmark.evaluate_answer")
    def test_selection_can_target_one_question_and_successful_retries_are_idempotent(
        self, evaluate, configuration
    ):
        evaluate.side_effect = [_judge_result(), _judge_result()]
        configuration.return_value = {
            "model": "judge-model",
            "model_source": "LLM_MODEL fallback",
            "credentials_source": "answer-provider fallback",
            "base_url_source": "LLM_BASE_URL fallback",
            "base_url": "https://answer.invalid/v1",
        }
        for _ in range(2):
            call_command(
                "evaluate_benchmark",
                "--run-id",
                str(self.run.pk),
                "--question-id",
                "rag-001",
                stdout=StringIO(),
            )
        self.assertEqual(evaluate.call_count, 2)
        self.assertEqual(BenchmarkResult.objects.count(), 1)


class BenchmarkStorageTests(TestCase):
    @patch("rag.benchmark.load_evaluation_dataset")
    @patch("rag.benchmark.normal_rag")
    @patch("rag.benchmark.answer_query")
    def test_run_persists_both_pipeline_answers_and_exports(
        self, answer_query, normal_rag, load_dataset
    ):
        load_dataset.return_value = [{
            "id": "rag-test",
            "question": "Test question?",
            "expected_answer": "Test reference.",
            "category": "test",
            "source_documents": [],
        }]
        normal_rag.return_value = {
            "answer": "Normal answer.",
            "metrics": {
                "retrieved_chunks": 1,
                "total_response_seconds": 1.0,
                "token_usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 10,
                    "total_tokens": 110,
                },
                "original_context": "Source.",
            },
        }
        answer_query.return_value = {
            "answer": "Compressed answer.",
            "metrics": {
                "retrieved_chunks": 1,
                "compressed_chunks": 1,
                "total_response_seconds": 0.8,
                "token_usage": {
                    "prompt_tokens": 50,
                    "completion_tokens": 9,
                    "total_tokens": 59,
                },
                "original_context": "Source.",
            },
        }
        with tempfile.TemporaryDirectory() as output_directory:
            result = run_benchmark(output_dir=output_directory)
            stored = BenchmarkResult.objects.get(run_id=result["run_id"])
            self.assertEqual(stored.normal_answer, "Normal answer.")
            self.assertEqual(stored.diet_answer, "Compressed answer.")
            self.assertEqual(stored.normal_metrics["token_usage"]["total_tokens"], 110)
            self.assertEqual(stored.diet_metrics["token_usage"]["total_tokens"], 59)
            self.assertEqual(stored.normal_status, "answered")
            self.assertEqual(stored.diet_status, "answered")
            self.assertEqual(result["summary"]["average_prompt_token_reduction_percentage"], 50)
            self.assertTrue(Path(result["exports"]["json"]).exists())
            self.assertTrue(Path(result["exports"]["csv"]).exists())
        normal_rag.assert_called_once()
        answer_query.assert_called_once()


class LatestBenchmarkDashboardTests(TestCase):
    def test_latest_endpoint_uses_stored_tokens_and_end_to_end_latency(self):
        run = BenchmarkRun.objects.create(summary={"question_count": 1})
        BenchmarkResult.objects.create(
            run=run,
            question_id="rag-001",
            question="Question",
            normal_status="answered",
            diet_status="answered",
            normal_metrics={
                "token_usage": {"prompt_tokens": 100, "total_tokens": 150},
                "total_response_seconds": 1.25,
            },
            diet_metrics={
                "token_usage": {"prompt_tokens": 50, "total_tokens": 80},
                "compression_seconds": 0.4,
                "total_response_seconds": 2.5,
            },
            manual_evaluation={
                "normal": {"overall_score": 5},
                "diet": {"overall_score": 5},
            },
        )
        response = self.client.get("/api/benchmarks/latest/")
        self.assertEqual(response.status_code, 200)
        row = response.data["charts"][0]
        self.assertEqual(row["normal_prompt"], 100)
        self.assertEqual(row["diet_prompt"], 50)
        self.assertEqual(row["normal_total"], 150)
        self.assertEqual(row["diet_total"], 80)
        self.assertEqual(row["normal_latency"], 1.25)
        self.assertEqual(row["diet_latency"], 2.5)
        self.assertIsNone(row["normal_quality"])
        self.assertEqual(response.data["evaluation_summary"]["evaluated_count"], 0)

    def test_chart_api_preserves_zero_values_and_nulls_missing_metrics(self):
        run = BenchmarkRun.objects.create(summary={"question_count": 1})
        BenchmarkResult.objects.create(
            run=run,
            question_id="rag-zero",
            question="Question with missing metrics",
            normal_status="answered",
            diet_status="answered",
            normal_metrics={
                "token_usage": {"prompt_tokens": 0, "total_tokens": None},
                "total_response_seconds": 0,
            },
            diet_metrics={
                "token_usage": {"prompt_tokens": "unknown"},
                "total_response_seconds": None,
            },
        )

        response = self.client.get("/api/benchmarks/latest/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["charts"], [{
            "question_id": "rag-zero",
            "normal_prompt": 0,
            "diet_prompt": None,
            "normal_total": None,
            "diet_total": None,
            "normal_latency": 0,
            "diet_latency": None,
            "normal_quality": None,
            "diet_quality": None,
            "auto_similarity_score": None,
            "judge_normal_score": None,
            "judge_diet_score": None,
            "judge_verdict": None,
            "judge_rationale": "",
            "quality_evaluation_status": "not_evaluated",
        }])

    def test_historical_completed_runs_return_their_own_chart_data(self):
        run_ids = []
        for question_id, prompt_tokens in (("older", 40), ("newer", 80)):
            run = BenchmarkRun.objects.create(summary={"question_count": 1})
            run_ids.append(run.pk)
            BenchmarkResult.objects.create(
                run=run,
                question_id=question_id,
                question=question_id,
                normal_status="answered",
                diet_status="answered",
                normal_metrics={"token_usage": {"prompt_tokens": prompt_tokens}},
                diet_metrics={"token_usage": {"prompt_tokens": prompt_tokens // 2}},
            )

        for run_id, expected_question_id, expected_prompt in (
            (run_ids[0], "older", 40),
            (run_ids[1], "newer", 80),
        ):
            with self.subTest(run_id=run_id):
                response = self.client.get(f"/api/benchmarks/{run_id}/")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data["run"]["id"], run_id)
                self.assertEqual(response.data["charts"][0]["question_id"], expected_question_id)
                self.assertEqual(response.data["charts"][0]["normal_prompt"], expected_prompt)

    def test_dashboard_only_displays_completed_automated_evaluations(self):
        run = BenchmarkRun.objects.create(summary={"question_count": 3})
        successful_scores = {
            "correctness": 4,
            "relevance": 5,
            "completeness": 3,
            "faithfulness": 4,
            "overall_score": 4,
            "explanations": {
                "correctness": "Reason.",
                "relevance": "Reason.",
                "completeness": "Reason.",
                "faithfulness": "Reason.",
            },
        }
        successful_diet_scores = {
            **successful_scores,
            "correctness": 4,
            "relevance": 5,
            "completeness": 4,
            "faithfulness": 5,
            "overall_score": 4.5,
        }
        BenchmarkResult.objects.create(
            run=run,
            question_id="rag-001",
            question="Question",
            normal_status="answered",
            diet_status="answered",
            automated_evaluation_status="evaluated",
            automated_evaluation={
                "normal": successful_scores,
                "token_diet": successful_diet_scores,
            },
            quality_evaluation_status="evaluated",
            auto_similarity_score=90,
            judge_normal_score=4,
            judge_diet_score=4.5,
            judge_verdict="diet_wins",
        )
        BenchmarkResult.objects.create(
            run=run,
            question_id="rag-002",
            question="Failed",
            normal_status="answered",
            diet_status="answered",
            automated_evaluation_status="failed",
            evaluation_error="Provider unavailable",
        )
        BenchmarkResult.objects.create(
            run=run,
            question_id="rag-003",
            question="Skipped",
            normal_status="answered",
            diet_status="answered",
            automated_evaluation_status="skipped",
        )
        response = self.client.get("/")
        self.assertContains(response, '<strong id="quality-evaluation-overview">1 / 3</strong>')
        payload = self.client.get("/api/benchmarks/latest/").data
        summary = payload["evaluation_summary"]
        self.assertEqual(summary["evaluated_count"], 1)
        self.assertEqual(summary["metrics"]["correctness"]["normal"], 4)
        self.assertEqual(summary["normal_overall"], 4)
        self.assertEqual(summary["token_diet_overall"], 4.5)
        self.assertEqual(payload["quality_summary"]["avg_auto_similarity"], 90)
        self.assertEqual(payload["quality_summary"]["avg_diet_judge_score"], 4.5)
        self.assertEqual(payload["quality_summary"]["win_tie_loss"]["diet_wins"], 1)

    def test_latest_completed_run_wins_over_newer_incomplete_run(self):
        complete_run = BenchmarkRun.objects.create(summary={"question_count": 1})
        BenchmarkResult.objects.create(
            run=complete_run,
            question_id="rag-complete",
            question="Completed question",
            normal_status="answered",
            diet_status="answered",
            normal_metrics={"token_usage": {"prompt_tokens": 10, "total_tokens": 15}},
            diet_metrics={"token_usage": {"prompt_tokens": 5, "total_tokens": 8}},
        )
        incomplete_run = BenchmarkRun.objects.create()

        list_response = self.client.get("/api/benchmarks/")
        self.assertEqual(list_response.status_code, 200)
        self.assertEqual(
            list_response.data["latest_completed_run_id"],
            complete_run.pk,
        )
        self.assertEqual(
            [run["status"] for run in list_response.data["runs"]],
            ["incomplete", "completed"],
        )
        latest_response = self.client.get("/api/benchmarks/latest/")
        self.assertEqual(latest_response.data["run"]["id"], complete_run.pk)
        incomplete_response = self.client.get(
            f"/api/benchmarks/{incomplete_run.pk}/"
        )
        self.assertEqual(incomplete_response.status_code, 409)
        self.assertIn("incomplete", incomplete_response.data["error"])

    def test_latest_endpoint_and_dashboard_have_empty_state_without_runs(self):
        latest_response = self.client.get("/api/benchmarks/latest/")
        self.assertEqual(latest_response.data["run"], None)
        self.assertEqual(latest_response.data["charts"], [])
        self.assertEqual(latest_response.data["runs"], [])
        self.assertContains(
            self.client.get("/"),
            "No benchmark results available. Run a benchmark to view insights.",
        )

    def test_dashboard_has_exact_empty_state_and_keeps_admin_accessible(self):
        response = self.client.get("/")
        self.assertContains(response, "No benchmark answers have been evaluated yet.")
        self.assertContains(response, 'href="/admin/"')
        self.assertEqual(self.client.get("/admin/login/").status_code, 200)
