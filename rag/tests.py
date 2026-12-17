import time
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from rag.admin import BenchmarkResultAdminForm
from rag.benchmark import summarize_results
from rag.evaluation_dataset import load_evaluation_dataset
from rag.models import QueryHistory
from rag.metrics import chunk_details, quality_summary
from rag.normal_rag import normal_rag
from rag.pipeline import answer_query


def _chunk(content):
    return {
        "chunk": SimpleNamespace(
            content=content,
            document=SimpleNamespace(title="Guide"),
            chunk_index=0,
            embedding=[],
        ),
        "similarity": 0.9,
    }


class DatasetTests(SimpleTestCase):
    def test_dataset_has_thirty_unique_grounded_questions_and_unanswerable_case(self):
        questions = load_evaluation_dataset()
        self.assertGreaterEqual(len(questions), 30)
        self.assertEqual(len({item["id"] for item in questions}), len(questions))
        unanswerable = [item for item in questions if item["category"] == "unanswerable"]
        self.assertTrue(unanswerable)
        self.assertEqual(unanswerable[0]["source_documents"], [])


class PipelineTests(SimpleTestCase):
    @patch(
        "rag.normal_rag.generate_answer",
        return_value={
            "answer": "Grounded answer",
            "usage": {"prompt_tokens": 25, "completion_tokens": 6, "total_tokens": 31},
        },
    )
    @patch("rag.normal_rag.retrieve_chunks", return_value=[_chunk("source text")])
    def test_normal_rag_reports_provider_tokens_and_separate_stages(self, _retrieve, _generate):
        result = normal_rag("question")
        metrics = result["metrics"]
        self.assertEqual(result["answer"], "Grounded answer")
        self.assertEqual(metrics["token_usage"]["prompt_tokens"], 25)
        self.assertEqual(metrics["token_usage_source"], "LLM provider")
        self.assertGreaterEqual(metrics["retrieval_latency_seconds"], 0)
        self.assertGreaterEqual(metrics["llm_generation_seconds"], 0)
        self.assertEqual(metrics["ttft"], "Not supported")
        self.assertEqual(metrics["original_tokens"], 2)

    @patch(
        "rag.pipeline.generate_answer",
        return_value={
            "answer": "Compressed grounded answer",
            "usage": {"prompt_tokens": 18, "completion_tokens": 5, "total_tokens": 23},
        },
    )
    @patch(
        "rag.pipeline.compress_context_detailed",
        side_effect=lambda query, rows, **kwargs: (rows, {
            "relevance_scoring_seconds": 0.01,
            "low_relevance_filtering_seconds": 0.001,
            "redundancy_removal_seconds": 0.002,
            "compression_seconds": 0.013,
        }),
    )
    @patch("rag.pipeline.retrieve_chunks", return_value=[_chunk("source text")])
    def test_token_diet_reports_context_and_latency_metrics(self, _retrieve, _compress, _generate):
        result = answer_query("question")
        metrics = result["metrics"]
        self.assertEqual(metrics["compressed_chunks"], 1)
        self.assertEqual(metrics["compressed_tokens"], 2)
        self.assertEqual(metrics["tokens_saved"], 0)
        self.assertEqual(metrics["compression_seconds"], 0.013)
        self.assertEqual(metrics["token_usage"]["total_tokens"], 23)

    def test_chunk_details_include_stable_chunk_identity(self):
        chunk = SimpleNamespace(
            id=42,
            content="Readable context",
            document=SimpleNamespace(title="Guide"),
            chunk_index=3,
        )
        details = chunk_details([{"chunk": chunk, "similarity": 0.9}])
        self.assertEqual(details[0]["chunk_id"], 42)
        self.assertEqual(details[0]["chunk_index"], 3)

    @patch("rag.pipeline.retrieve_chunks", return_value=[])
    def test_empty_token_diet_context_returns_refusal_without_llm_call(self, _retrieve):
        with patch("rag.pipeline.generate_answer") as generate:
            result = answer_query("question")
        self.assertIn("not contain enough information", result["answer"])
        self.assertIsNone(result["metrics"]["token_usage"])
        generate.assert_not_called()

    def test_empty_or_zero_token_compression_falls_back_to_retrieved_context(self):
        query = "What is the annual learning allowance?"
        retrieved = [_chunk("The annual learning allowance is INR 12,000 per year.")]
        timings = {
            "relevance_scoring_seconds": 0.18,
            "low_relevance_filtering_seconds": 0.0,
            "redundancy_removal_seconds": 0.0,
            "compression_seconds": 0.18,
        }
        compression_outputs = (
            [],
            [_chunk(" ")],
        )

        for invalid_compressed in compression_outputs:
            with self.subTest(compressed=invalid_compressed):
                captured_prompts = []

                def generate(prompt):
                    captured_prompts.append(prompt)
                    time.sleep(0.02)
                    return {
                        "answer": "The annual learning allowance is INR 12,000.",
                        "usage": {"prompt_tokens": 10, "completion_tokens": 8, "total_tokens": 18},
                    }

                with patch("rag.pipeline.retrieve_chunks", return_value=retrieved), patch(
                    "rag.pipeline.compress_context_detailed",
                    return_value=(invalid_compressed, timings),
                ), patch("rag.pipeline.generate_answer", side_effect=generate):
                    result = answer_query(query)

                self.assertIn("INR 12,000", result["answer"])
                self.assertIn("INR 12,000", captured_prompts[0])
                self.assertGreater(result["metrics"]["compressed_tokens"], 0)
                self.assertEqual(result["metrics"]["compressed_chunks"], 1)
                self.assertGreater(result["metrics"]["llm_generation_seconds"], 0.01)

    @patch("rag.normal_rag.retrieve_chunks", return_value=[])
    def test_normal_rag_refuses_when_no_chunks_are_found(self, _retrieve):
        with patch("rag.normal_rag.generate_answer") as generate:
            result = normal_rag("question")
        self.assertIn("not contain enough information", result["answer"])
        generate.assert_not_called()


class BenchmarkSummaryTests(SimpleTestCase):
    def test_summary_distinguishes_average_and_aggregate_reductions(self):
        rows = [
            {
                "normal_status": "answered",
                "diet_status": "answered",
                "normal_metrics": {
                    "token_usage": {"prompt_tokens": 100, "total_tokens": 150},
                    "total_response_seconds": 1.0,
                },
                "diet_metrics": {
                    "token_usage": {"prompt_tokens": 50, "total_tokens": 100},
                    "total_response_seconds": 2.0,
                    "retrieval_latency_seconds": 0.2,
                    "compression_seconds": 0.3,
                    "llm_generation_seconds": 1.4,
                },
            },
            {
                "normal_status": "answered",
                "diet_status": "answered",
                "normal_metrics": {
                    "token_usage": {"prompt_tokens": 1000, "total_tokens": 1100},
                    "total_response_seconds": 1.0,
                },
                "diet_metrics": {
                    "token_usage": {"prompt_tokens": 900, "total_tokens": 1000},
                    "total_response_seconds": 2.0,
                    "retrieval_latency_seconds": 0.2,
                    "compression_seconds": 0.3,
                    "llm_generation_seconds": 1.4,
                },
            },
        ]
        summary = summarize_results(rows)
        self.assertEqual(summary["average_prompt_token_reduction_percentage"], 30)
        self.assertAlmostEqual(summary["aggregate_prompt_token_reduction_percentage"], 150 / 1100 * 100)
        self.assertAlmostEqual(summary["average_normal_latency_seconds"], 1)
        self.assertAlmostEqual(summary["average_token_diet_latency_seconds"], 2)
        self.assertIsNone(summary["average_answer_quality_score"])

    def test_failures_and_empty_contexts_are_counted(self):
        rows = [{
            "normal_status": "error",
            "diet_status": "empty_context",
            "normal_metrics": {},
            "diet_metrics": {},
        }]
        summary = summarize_results(rows)
        self.assertEqual(summary["failed_query_count"], 1)
        self.assertEqual(summary["empty_context_count"], 1)

    def test_quality_summary_uses_reviewed_scores_and_finds_quality_regression(self):
        results = [{
            "question_id": "rag-001",
            "manual_evaluation": {
                "normal": {
                    "correctness": 5,
                    "relevance": 4,
                    "completeness": 4,
                    "faithfulness": 5,
                },
                "diet": {
                    "correctness": 3,
                    "relevance": 4,
                    "completeness": 4,
                    "faithfulness": 4,
                },
            },
        }]
        summary = quality_summary(results)
        self.assertEqual(summary["average_answer_quality_score"], 4.125)
        self.assertEqual(summary["answer_quality_status"], "manually_reviewed")
        self.assertEqual(summary["questions_where_compression_reduced_quality"], ["rag-001"])


class ManualEvaluationFormTests(TestCase):
    def setUp(self):
        from rag.models import BenchmarkResult, BenchmarkRun

        self.run = BenchmarkRun.objects.create()
        self.result = BenchmarkResult.objects.create(
            run=self.run,
            question_id="rag-001",
            question="What is RAG?",
        )

    def form_data(self, evaluation):
        return {
            "run": self.run.pk,
            "question_id": "rag-001",
            "repeat_index": 1,
            "question": "What is RAG?",
            "expected_answer": "",
            "category": "",
            "normal_status": "answered",
            "diet_status": "answered",
            "normal_answer": "Normal answer",
            "diet_answer": "Diet answer",
            "normal_error": "",
            "diet_error": "",
            "normal_metrics": "{}",
            "diet_metrics": "{}",
            "evaluation_status": "requires_manual_review",
            "automated_evaluation_status": "not_evaluated",
            "manual_evaluation": evaluation,
        }

    def test_manual_evaluation_requires_both_scored_answers_and_derives_overall(self):
        evaluation = {
            "normal": {
                "correctness": 5,
                "relevance": 4,
                "completeness": 3,
                "faithfulness": 4,
            },
            "diet": {
                "correctness": 4,
                "relevance": 4,
                "completeness": 4,
                "faithfulness": 4,
            },
        }
        form = BenchmarkResultAdminForm(
            data=self.form_data(evaluation),
            instance=self.result,
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["manual_evaluation"]["normal"]["overall_score"], 4.0)
        self.assertEqual(form.save(commit=False).evaluation_status, "manually_reviewed")

    def test_manual_evaluation_rejects_scores_outside_zero_to_five(self):
        evaluation = {
            "normal": {
                "correctness": 6,
                "relevance": 4,
                "completeness": 4,
                "faithfulness": 4,
            },
            "diet": {
                "correctness": 4,
                "relevance": 4,
                "completeness": 4,
                "faithfulness": 4,
            },
        }
        form = BenchmarkResultAdminForm(
            data=self.form_data(evaluation),
            instance=self.result,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("manual_evaluation", form.errors)


class DashboardApiTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="rag-api-test-user",
            password="Tundra!Amber-River-82",
        )
        self.client.force_login(self.user)

    def authenticated_api_client(self, **kwargs):
        client = APIClient(**kwargs)
        client.force_login(self.user)
        return client

    def test_query_api_validates_and_persists_results(self):
        client = self.authenticated_api_client()
        with patch(
            "rag.views.normal_rag",
            return_value={"answer": "answer", "metrics": {"token_usage": {"total_tokens": 3}}},
        ):
            response = client.post(
                "/api/query/",
                {"query": "What is RAG?", "mode": "normal"},
                format="json",
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(QueryHistory.objects.count(), 1)
        self.assertEqual(QueryHistory.objects.get().results["normal"]["answer"], "answer")
        self.assertEqual(response.data["answer"], "answer")

    def test_repeated_query_updates_matching_history_entry(self):
        client = self.authenticated_api_client()
        answers = [
            {"answer": "first answer", "metrics": {}},
            {"answer": "latest answer", "metrics": {}},
        ]
        with patch("rag.views.normal_rag", side_effect=answers):
            first_response = client.post(
                "/api/query/",
                {"query": "What is RAG?", "mode": "normal"},
                format="json",
            )
            record = QueryHistory.objects.get()
            record.created_at = timezone.now() - timedelta(days=1)
            record.save(update_fields=["created_at"])

            second_response = client.post(
                "/api/query/",
                {"query": "  WHAT   IS RAG?  ", "mode": "normal"},
                format="json",
            )

        record.refresh_from_db()
        self.assertEqual(QueryHistory.objects.count(), 1)
        self.assertEqual(first_response.data["id"], second_response.data["id"])
        self.assertEqual(record.results["normal"]["answer"], "latest answer")
        self.assertGreater(record.created_at, timezone.now() - timedelta(minutes=1))
        with patch("rag.views.normal_rag", return_value={"answer": "compare normal"}), patch(
            "rag.views.answer_query", return_value={"answer": "compare diet"}
        ):
            compare_response = client.post(
                "/api/query/",
                {"query": "What is RAG?", "mode": "compare"},
                format="json",
            )
        self.assertNotEqual(compare_response.data["id"], record.pk)
        self.assertEqual(QueryHistory.objects.count(), 2)

    def test_query_history_returns_latest_row_per_normalized_question_and_mode(self):
        client = self.authenticated_api_client()
        question = "How many paid annual leave days does an employee receive?"
        older = QueryHistory.objects.create(
            question=question,
            mode="compare",
            results={"version": "old"},
        )
        older.created_at = timezone.now() - timedelta(hours=1)
        older.save(update_fields=["created_at"])
        newest = QueryHistory.objects.create(
            question=f"  {question.lower()}  ",
            mode="compare",
            results={"version": "latest"},
        )
        newest.created_at = timezone.now() - timedelta(minutes=1)
        newest.save(update_fields=["created_at"])
        other_mode = QueryHistory.objects.create(
            question=question,
            mode="normal",
            results={"version": "normal"},
        )

        response = client.get("/api/history/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 2)
        compare_record = next(item for item in response.data if item["mode"] == "compare")
        self.assertEqual(compare_record["id"], newest.pk)
        self.assertEqual(compare_record["results"]["version"], "latest")
        self.assertIn(other_mode.pk, {item["id"] for item in response.data})

    def test_empty_query_history_returns_an_empty_list(self):
        response = self.authenticated_api_client().get("/api/history/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, [])

    def test_query_api_rejects_invalid_mode_and_empty_query(self):
        client = self.authenticated_api_client()
        self.assertEqual(
            client.post("/api/query/", {"query": "  "}, format="json").status_code,
            400,
        )
        self.assertEqual(
            client.post(
                "/api/query/",
                {"query": "question", "mode": "other"},
                format="json",
            ).status_code,
            400,
        )

    def test_compare_mode_runs_pipelines_independently_and_returns_both(self):
        client = self.authenticated_api_client()
        normal = {"answer": "Normal answer", "metrics": {"response_time_seconds": 1}}
        diet = {"answer": "Diet answer", "metrics": {"response_time_seconds": 2}}
        with patch("rag.views.normal_rag", return_value=normal) as normal_pipeline, patch(
            "rag.views.answer_query", return_value=diet
        ) as diet_pipeline:
            response = client.post(
                "/api/query/",
                {"query": "Compare this question", "mode": "compare"},
                format="json",
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["results"]["normal"], normal)
        self.assertEqual(response.data["results"]["token_diet"], diet)
        normal_pipeline.assert_called_once()
        diet_pipeline.assert_called_once()

    def test_query_api_returns_clear_error_when_a_pipeline_fails(self):
        client = self.authenticated_api_client()
        with patch("rag.views.normal_rag", side_effect=RuntimeError("provider unavailable")):
            response = client.post(
                "/api/query/",
                {"query": "Question", "mode": "normal"},
                format="json",
            )
        self.assertEqual(response.status_code, 502)
        self.assertIn("pipeline could not complete", response.data["results"]["normal"]["error"])

    def test_dashboard_renders_live_database_counts_and_empty_metrics(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Context, measured.")
        self.assertContains(response, "N/A")

    def test_csrf_is_required_for_query_submission(self):
        client = self.authenticated_api_client(enforce_csrf_checks=True)
        client.get("/")
        response = client.post(
            "/api/query/",
            {"query": "question", "mode": "normal"},
            format="json",
        )
        self.assertEqual(response.status_code, 403)
