from django.test import TestCase

from dashboard.views import benchmark_insights_summary
from rag.models import BenchmarkResult, BenchmarkRun


class BenchmarkInsightsTests(TestCase):
    def setUp(self):
        self.run = BenchmarkRun.objects.create(
            summary={"question_count": 13},
        )
        for number in range(1, 14):
            diet_completed = number != 6
            BenchmarkResult.objects.create(
                run=self.run,
                question_id=f"rag-{number:03d}",
                question=f"Benchmark question {number}",
                normal_status="answered",
                diet_status="answered" if diet_completed else "error",
                normal_metrics={
                    "token_usage": {"prompt_tokens": 100, "total_tokens": 200},
                    "total_response_seconds": 2.0,
                },
                diet_metrics=(
                    {
                        "token_usage": {
                            "prompt_tokens": 75,
                            "total_tokens": 150,
                        },
                        "total_response_seconds": 1.0,
                    }
                    if diet_completed
                    else {}
                ),
            )

    def test_latest_benchmark_api_includes_all_cases_and_skips_missing_metrics(self):
        response = self.client.get("/api/benchmarks/latest/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["charts"]), 13)
        self.assertEqual(response.data["charts"][0]["case_id"], "rag-001")
        self.assertEqual(response.data["charts"][-1]["case_id"], "rag-013")
        self.assertTrue(response.data["charts"][0]["question"])
        self.assertEqual(len(response.data["case_questions"]), 13)
        self.assertEqual(
            [item["case_id"] for item in response.data["case_questions"]],
            [f"rag-{number:03d}" for number in range(1, 14)],
        )

        summary = response.data["insights"]
        self.assertEqual(summary["case_count"], 13)
        self.assertAlmostEqual(summary["average_prompt_reduction_percentage"], 25)
        self.assertEqual(summary["average_normal_prompt_tokens"], 100)
        self.assertEqual(summary["average_diet_prompt_tokens"], 75)
        self.assertEqual(summary["prompt_tokens_saved"], 300)
        self.assertEqual(summary["total_tokens_saved"], 600)
        self.assertEqual(summary["average_normal_latency_seconds"], 2)
        self.assertEqual(summary["average_diet_latency_seconds"], 1)
        self.assertEqual(summary["latency_change_percentage"], 50)
        self.assertEqual(summary["normal_completed_cases"], 13)
        self.assertEqual(summary["diet_completed_cases"], 12)
        self.assertEqual(summary["cases_with_na"], ["rag-006"])

    def test_summary_handles_no_valid_metrics_without_division_by_zero(self):
        summary = benchmark_insights_summary(
            [
                {
                    "case_id": "rag-001",
                    "normal_prompt": 0,
                    "diet_prompt": 20,
                    "normal_total": None,
                    "diet_total": None,
                    "normal_latency": 0,
                    "diet_latency": 1,
                    "normal_status": "answered",
                    "diet_status": "error",
                }
            ]
        )

        self.assertEqual(summary["case_count"], 13)
        self.assertIsNone(summary["average_prompt_reduction_percentage"])
        self.assertEqual(summary["prompt_tokens_saved"], -20)
        self.assertIsNone(summary["total_tokens_saved"])
        self.assertIsNone(summary["latency_change_percentage"])
        self.assertEqual(
            summary["cases_with_na"],
            [f"rag-{number:03d}" for number in range(1, 14)],
        )

    def test_dashboard_renders_benchmark_summary_without_nan_or_undefined(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["insights_summary"]["diet_completed_cases"], 12)
        self.assertEqual(len(response.context["chart_data"]), 13)
        self.assertNotContains(response, "NaN")
        self.assertNotContains(response, "undefined")


class EmptyDashboardTests(TestCase):
    def test_empty_dashboard_and_benchmark_api_return_safe_empty_values(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.context["document_count"], 0)
        self.assertEqual(page.context["chunk_count"], 0)
        self.assertIsNone(page.context["latest_run"])
        self.assertEqual(page.context["chart_data"], [])
        self.assertEqual(len(page.context["case_questions"]), 13)
        self.assertNotContains(page, "NaN")
        self.assertNotContains(page, "undefined")

        response = self.client.get("/api/benchmarks/latest/")
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data["run"])
        self.assertEqual(response.data["charts"], [])
        self.assertIsNone(
            response.data["insights"]["average_prompt_reduction_percentage"]
        )
        self.assertIsNone(response.data["insights"]["latency_change_percentage"])
        self.assertEqual(len(response.data["case_questions"]), 13)
