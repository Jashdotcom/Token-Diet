import json
import os
import tempfile
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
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
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="benchmark-api-test-user",
            password="Tundra!Amber-River-82",
        )
        self.client.force_login(self.user)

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
        self.assertEqual(row["case_id"], "rag-001")
        self.assertEqual(row["question"], "Question")
        self.assertEqual(row["normal_status"], "answered")
        self.assertEqual(row["diet_status"], "answered")
        self.assertEqual(set(row), {
            "case_id",
            "question_id",
            "question",
            "normal_status",
            "diet_status",
            "normal_prompt",
            "diet_prompt",
            "normal_total",
            "diet_total",
            "normal_latency",
            "diet_latency",
        })
        self.assertNotIn("evaluation_summary", response.data)
        self.assertNotIn("quality_summary", response.data)
        self.assertEqual(
            response.data["case_questions"][0],
            {
                "case_id": "rag-001",
                "question": "What is Retrieval-Augmented Generation (RAG)?",
            },
        )
        self.assertEqual(len(response.data["case_questions"]), 13)
        self.assertEqual(response.data["insights"]["average_prompt_reduction_percentage"], 50)
        self.assertEqual(response.data["insights"]["total_tokens_saved"], 70)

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
            "case_id": "rag-zero",
            "question_id": "rag-zero",
            "question": "Question with missing metrics",
            "normal_status": "answered",
            "diet_status": "answered",
            "normal_prompt": 0,
            "diet_prompt": None,
            "normal_total": None,
            "diet_total": None,
            "normal_latency": 0,
            "diet_latency": None,
        }])

    def test_summary_aggregates_only_the_thirteen_canonical_cases(self):
        run = BenchmarkRun.objects.create(summary={"question_count": 14})
        measured_cases = {
            "rag-001": {
                "normal": {"prompt": 100, "total": 150, "latency": 2},
                "diet": {"prompt": 50, "total": 80, "latency": 1},
            },
            "rag-002": {
                "normal": {"prompt": 200, "total": 260, "latency": 4},
                "diet": {"prompt": 100, "total": 120, "latency": 6},
            },
            "rag-003": {
                "normal": {"prompt": 300, "total": 300},
                "diet": {"total": 240},
            },
            "rag-004": {
                "normal": {"prompt": 0, "total": 0, "latency": 0},
                "diet": {"prompt": 0, "total": 0, "latency": 0},
            },
        }
        for index in range(1, 15):
            case_id = f"rag-{index:03d}"
            measured = measured_cases.get(case_id, {})
            normal = measured.get("normal", {})
            diet = measured.get("diet", {})
            BenchmarkResult.objects.create(
                run=run,
                question_id=case_id,
                question=f"Question {index}",
                normal_status="answered",
                diet_status="failed" if case_id == "rag-006" else "answered",
                normal_metrics={
                    "token_usage": {
                        "prompt_tokens": normal.get("prompt"),
                        "total_tokens": normal.get("total"),
                    },
                    "total_response_seconds": normal.get("latency"),
                },
                diet_metrics={
                    "token_usage": {
                        "prompt_tokens": diet.get("prompt"),
                        "total_tokens": diet.get("total"),
                    },
                    "total_response_seconds": diet.get("latency"),
                },
            )

        response = self.client.get("/api/benchmarks/latest/")
        self.assertEqual(response.status_code, 200)
        insights = response.data["insights"]
        self.assertEqual(insights["case_count"], 13)
        self.assertEqual(insights["average_prompt_reduction_percentage"], 50)
        self.assertEqual(insights["average_normal_prompt_tokens"], 100)
        self.assertEqual(insights["average_diet_prompt_tokens"], 50)
        self.assertEqual(insights["prompt_tokens_saved"], 150)
        self.assertEqual(insights["total_tokens_saved"], 270)
        self.assertEqual(insights["average_normal_latency_seconds"], 2)
        self.assertAlmostEqual(insights["average_diet_latency_seconds"], 7 / 3)
        self.assertAlmostEqual(insights["latency_change_percentage"], -16.6666667)
        self.assertEqual(insights["normal_completed_cases"], 3)
        self.assertEqual(insights["diet_completed_cases"], 3)
        self.assertIn("rag-006", insights["cases_with_na"])
        self.assertIn("rag-004", insights["cases_with_na"])
        self.assertNotIn("rag-014", insights["cases_with_na"])

    def test_coverage_excludes_a_case_with_missing_diet_metrics(self):
        run = BenchmarkRun.objects.create(summary={"question_count": 13})
        for index in range(1, 14):
            diet_prompt = None if index == 6 else 80
            BenchmarkResult.objects.create(
                run=run,
                question_id=f"rag-{index:03d}",
                question=f"Question {index}",
                normal_status="answered",
                diet_status="answered",
                normal_metrics={
                    "token_usage": {"prompt_tokens": 100, "total_tokens": 150},
                    "total_response_seconds": 1.5,
                },
                diet_metrics={
                    "token_usage": {"prompt_tokens": diet_prompt, "total_tokens": 120},
                    "total_response_seconds": 1.2,
                },
            )

        insights = self.client.get("/api/benchmarks/latest/").data["insights"]
        self.assertEqual(insights["normal_completed_cases"], 13)
        self.assertEqual(insights["diet_completed_cases"], 12)
        self.assertEqual(insights["cases_with_na"], ["rag-006"])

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
                self.assertEqual(response.data["charts"][0]["case_id"], expected_question_id)
                self.assertEqual(response.data["charts"][0]["question"], expected_question_id)
                self.assertEqual(response.data["charts"][0]["normal_prompt"], expected_prompt)
                self.assertEqual(len(response.data["case_questions"]), 13)

    def test_insights_payload_omits_unused_quality_metrics(self):
        run = BenchmarkRun.objects.create(summary={"question_count": 1})
        BenchmarkResult.objects.create(
            run=run,
            question_id="rag-001",
            question="Question",
            normal_status="answered",
            diet_status="answered",
            automated_evaluation_status="evaluated",
            automated_evaluation={"normal": {"overall_score": 4}},
            quality_evaluation_status="evaluated",
            auto_similarity_score=90,
            judge_normal_score=4,
            judge_diet_score=4.5,
            judge_verdict="diet_wins",
        )

        payload = self.client.get("/api/benchmarks/latest/").data
        self.assertNotIn("evaluation_summary", payload)
        self.assertNotIn("quality_summary", payload)
        self.assertNotIn("normal_quality", payload["charts"][0])
        self.assertNotIn("diet_quality", payload["charts"][0])
        dashboard = self.client.get("/")
        self.assertNotContains(dashboard, "LLM-AS-A-JUDGE")
        self.assertNotContains(dashboard, "Run evaluation")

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
        self.assertEqual(len(latest_response.data["case_questions"]), 13)
        self.assertIsNone(latest_response.data["insights"]["total_tokens_saved"])
        dashboard = self.client.get("/")
        self.assertContains(
            dashboard,
            "No benchmark results available. Run a benchmark to view insights.",
        )
        self.assertContains(dashboard, "Per-case breakdown (13 cases)")
        self.assertContains(dashboard, "What is Retrieval-Augmented Generation (RAG)?")
        self.assertContains(dashboard, 'id="insight-latency-normal"')
        self.assertContains(dashboard, 'id="insight-coverage-diet"')
        self.assertNotContains(dashboard, 'id="prompt-chart"')

    def test_dashboard_has_pipeline_empty_state_without_quality_ui(self):
        response = self.client.get("/")
        self.assertContains(
            response,
            "No benchmark results available. Run a benchmark to view insights.",
        )
        self.assertNotContains(response, "LLM-AS-A-JUDGE")
        self.assertNotContains(response, "Run evaluation")
        self.assertEqual(self.client.get("/admin/login/").status_code, 200)
