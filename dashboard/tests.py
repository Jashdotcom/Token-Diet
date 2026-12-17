from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from dashboard.views import benchmark_insights_summary
from rag.models import BenchmarkResult, BenchmarkRun


class AuthenticatedTestCase(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="workspace-user",
            password="Tundra!Amber-River-82",
        )
        self.client.force_login(self.user)


class AuthenticationTests(TestCase):
    valid_password = "Tundra!Amber-River-82"

    def signup_data(self, **overrides):
        data = {
            "username": "new-workspace-user",
            "email": "new-user@example.com",
            "password1": self.valid_password,
            "password2": self.valid_password,
        }
        data.update(overrides)
        return data

    def test_anonymous_pages_redirect_to_login_and_auth_pages_are_public(self):
        for path in ("/", "/documents/"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertRedirects(
                    response,
                    f"/accounts/login/?next={path}",
                    fetch_redirect_response=False,
                )

        self.assertEqual(self.client.get("/accounts/login/").status_code, 200)
        signup_page = self.client.get("/accounts/signup/")
        self.assertEqual(signup_page.status_code, 200)
        self.assertContains(signup_page, "auth.css")

        from django.contrib.staticfiles import finders

        self.assertIsNotNone(finders.find("dashboard/auth.css"))

    def test_admin_keeps_its_own_staff_authentication(self):
        self.assertEqual(self.client.get("/admin/login/").status_code, 200)
        self.assertRedirects(
            self.client.get("/admin/"),
            "/admin/login/?next=/admin/",
            fetch_redirect_response=False,
        )

    def test_anonymous_api_requests_are_denied(self):
        from rest_framework.test import APIClient

        client = APIClient()
        responses = [
            client.get("/api/document/"),
            client.get("/api/document/1/"),
            client.get("/api/document/stats/"),
            client.get("/api/benchmarks/latest/"),
            client.get("/api/history/"),
            client.post(
                "/api/query/",
                {"query": "private question", "mode": "normal"},
                format="json",
            ),
            client.post(
                "/api/document/",
                {
                    "title": "Private document",
                    "file_type": "txt",
                    "file": SimpleUploadedFile("private.txt", b"private content"),
                },
                format="multipart",
            ),
            client.patch(
                "/api/document/1/",
                {"title": "Changed"},
                format="json",
            ),
        ]

        self.assertEqual([response.status_code for response in responses], [403] * 8)

    def test_signup_creates_hashed_user_logs_in_and_redirects_home(self):
        response = self.client.post("/accounts/signup/", self.signup_data())

        self.assertRedirects(response, "/", fetch_redirect_response=False)
        user = get_user_model().objects.get(username="new-workspace-user")
        self.assertEqual(user.email, "new-user@example.com")
        self.assertTrue(user.check_password(self.valid_password))
        self.assertNotEqual(user.password, self.valid_password)
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_signup_rejects_duplicate_username_and_email(self):
        get_user_model().objects.create_user(
            username="taken-user",
            email="taken@example.com",
            password=self.valid_password,
        )

        duplicate_username = self.client.post(
            "/accounts/signup/",
            self.signup_data(username="taken-user"),
        )
        self.assertEqual(duplicate_username.status_code, 200)
        self.assertIn("username", duplicate_username.context["form"].errors)

        duplicate_email = self.client.post(
            "/accounts/signup/",
            self.signup_data(
                username="another-user",
                email="TAKEN@example.com",
            ),
        )
        self.assertEqual(duplicate_email.status_code, 200)
        self.assertIn("email", duplicate_email.context["form"].errors)
        self.assertEqual(get_user_model().objects.count(), 1)

    def test_signup_rejects_invalid_email_password_and_confirmation(self):
        invalid_email = self.client.post(
            "/accounts/signup/",
            self.signup_data(email="not-an-email"),
        )
        self.assertIn("email", invalid_email.context["form"].errors)

        invalid_password = self.client.post(
            "/accounts/signup/",
            self.signup_data(password1="123", password2="123"),
        )
        self.assertIn("password2", invalid_password.context["form"].errors)

        mismatched_password = self.client.post(
            "/accounts/signup/",
            self.signup_data(password2="Different!Password-91"),
        )
        self.assertIn("password2", mismatched_password.context["form"].errors)
        self.assertFalse(get_user_model().objects.exists())

    def test_login_accepts_credentials_and_safe_next_path(self):
        get_user_model().objects.create_user(
            username="existing-user",
            password=self.valid_password,
        )

        response = self.client.post(
            "/accounts/login/?next=/documents/",
            {
                "username": "existing-user",
                "password": self.valid_password,
                "next": "/documents/",
            },
        )

        self.assertRedirects(response, "/documents/", fetch_redirect_response=False)
        self.assertEqual(self.client.get("/documents/").status_code, 200)

    def test_login_rejects_invalid_credentials_and_unsafe_next(self):
        get_user_model().objects.create_user(
            username="existing-user",
            password=self.valid_password,
        )

        invalid = self.client.post(
            "/accounts/login/",
            {"username": "existing-user", "password": "wrong-password"},
        )
        self.assertEqual(invalid.status_code, 200)
        self.assertTrue(invalid.context["form"].errors)

        unsafe_next = self.client.post(
            "/accounts/login/?next=https://attacker.example/",
            {
                "username": "existing-user",
                "password": self.valid_password,
                "next": "https://attacker.example/",
            },
        )
        self.assertRedirects(unsafe_next, "/", fetch_redirect_response=False)

    def test_logout_requires_post_and_ends_the_session(self):
        user = get_user_model().objects.create_user(
            username="existing-user",
            password=self.valid_password,
        )
        self.client.force_login(user)

        self.assertEqual(self.client.get("/accounts/logout/").status_code, 405)
        response = self.client.post("/accounts/logout/")
        self.assertRedirects(
            response,
            "/accounts/login/",
            fetch_redirect_response=False,
        )
        self.assertRedirects(
            self.client.get("/"),
            "/accounts/login/?next=/",
            fetch_redirect_response=False,
        )


class BenchmarkInsightsTests(AuthenticatedTestCase):
    def setUp(self):
        super().setUp()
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


class EmptyDashboardTests(AuthenticatedTestCase):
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
