from django.db import models


class BenchmarkRun(models.Model):
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    dataset_name = models.CharField(max_length=100, default="evaluation_questions")
    configuration = models.JSONField(default=dict, blank=True)
    summary = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Benchmark {self.pk} ({self.created_at:%Y-%m-%d %H:%M})"


class BenchmarkResult(models.Model):
    QUALITY_EVALUATION_STATUSES = [
        ("not_evaluated", "Not evaluated"),
        ("evaluated", "Evaluated"),
        ("failed", "Failed"),
        ("skipped", "Skipped"),
    ]

    run = models.ForeignKey(
        BenchmarkRun,
        on_delete=models.CASCADE,
        related_name="results",
    )
    question_id = models.CharField(max_length=40)
    repeat_index = models.PositiveIntegerField(default=1)
    question = models.TextField()
    expected_answer = models.TextField(blank=True)
    category = models.CharField(max_length=80, blank=True)
    normal_status = models.CharField(max_length=30, default="not_run")
    diet_status = models.CharField(max_length=30, default="not_run")
    normal_answer = models.TextField(blank=True)
    diet_answer = models.TextField(blank=True)
    normal_error = models.TextField(blank=True)
    diet_error = models.TextField(blank=True)
    normal_metrics = models.JSONField(default=dict, blank=True)
    diet_metrics = models.JSONField(default=dict, blank=True)
    evaluation_status = models.CharField(
        max_length=40,
        default="requires_manual_review",
    )
    automated_evaluation_status = models.CharField(
        max_length=30,
        default="not_evaluated",
    )
    automated_evaluation = models.JSONField(default=dict, blank=True)
    evaluation_error = models.TextField(blank=True)
    manual_evaluation = models.JSONField(default=dict, blank=True)
    quality_evaluation_status = models.CharField(
        max_length=20,
        choices=QUALITY_EVALUATION_STATUSES,
        default="not_evaluated",
        blank=True,
        db_index=True,
    )
    quality_evaluation_error = models.TextField(blank=True)
    auto_similarity_score = models.FloatField(null=True, blank=True)
    judge_normal_score = models.FloatField(null=True, blank=True)
    judge_diet_score = models.FloatField(null=True, blank=True)
    judge_verdict = models.CharField(max_length=20, null=True, blank=True)
    judge_rationale = models.TextField(blank=True)
    evaluated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["run_id", "question_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["run", "question_id", "repeat_index"],
                name="unique_benchmark_question_per_run",
            ),
        ]

    def __str__(self):
        return f"{self.question_id} in benchmark {self.run_id}"


class QueryHistory(models.Model):
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    question = models.TextField()
    mode = models.CharField(max_length=20)
    results = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.mode}: {self.question[:60]}"
