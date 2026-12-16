from django.contrib import admin
from django import forms

from .metrics import overall_quality_score
from .models import BenchmarkResult, BenchmarkRun, QueryHistory


class BenchmarkResultAdminForm(forms.ModelForm):
    class Meta:
        model = BenchmarkResult
        fields = "__all__"

    def clean_manual_evaluation(self):
        evaluation = self.cleaned_data.get("manual_evaluation") or {}
        if not isinstance(evaluation, dict):
            raise forms.ValidationError("Evaluation must be a JSON object.")
        if not evaluation:
            return {}
        if set(evaluation) != {"normal", "diet"}:
            raise forms.ValidationError(
                "Provide both 'normal' and 'diet' evaluation objects."
            )

        required_scores = ("correctness", "relevance", "completeness", "faithfulness")
        for mode, scores in evaluation.items():
            if not isinstance(scores, dict):
                raise forms.ValidationError(f"The {mode} evaluation must be a JSON object.")
            for criterion in required_scores:
                score = scores.get(criterion)
                if (
                    not isinstance(score, (int, float))
                    or isinstance(score, bool)
                    or not 0 <= score <= 5
                ):
                    raise forms.ValidationError(
                        f"{mode}.{criterion} must be a number from 0 to 5."
                    )
            if "explanation" in scores and not isinstance(scores["explanation"], str):
                raise forms.ValidationError(f"{mode}.explanation must be text.")
            scores["overall_score"] = overall_quality_score(scores)
        return evaluation

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.evaluation_status = (
            "manually_reviewed"
            if instance.manual_evaluation
            else "requires_manual_review"
        )
        if commit:
            instance.save()
            self.save_m2m()
        return instance


class BenchmarkResultInline(admin.TabularInline):
    model = BenchmarkResult
    form = BenchmarkResultAdminForm
    extra = 0
    fields = (
        "question_id",
        "evaluation_status",
        "manual_evaluation",
        "automated_evaluation_status",
        "automated_evaluation",
        "evaluation_error",
        "quality_evaluation_status",
        "auto_similarity_score",
        "judge_normal_score",
        "judge_diet_score",
        "judge_verdict",
        "judge_rationale",
        "evaluated_at",
        "quality_evaluation_error",
    )
    readonly_fields = (
        "question_id",
        "automated_evaluation_status",
        "automated_evaluation",
        "evaluation_error",
        "quality_evaluation_status",
        "auto_similarity_score",
        "judge_normal_score",
        "judge_diet_score",
        "judge_verdict",
        "judge_rationale",
        "evaluated_at",
        "quality_evaluation_error",
    )


@admin.register(BenchmarkRun)
class BenchmarkRunAdmin(admin.ModelAdmin):
    list_display = ("id", "created_at", "dataset_name")
    readonly_fields = ("created_at", "configuration", "summary")
    inlines = [BenchmarkResultInline]
    actions = ("run_answer_quality_evaluation",)

    @admin.action(description="Run answer quality evaluation")
    def run_answer_quality_evaluation(self, request, queryset):
        from .quality_evaluation import evaluate_benchmark_run_quality

        totals = {"evaluated": 0, "failed": 0, "skipped": 0, "unchanged": 0}
        for run in queryset:
            counts = evaluate_benchmark_run_quality(run)
            for key, value in counts.items():
                totals[key] += value
        self.message_user(
            request,
            (
                f"Answer-quality evaluation: {totals['evaluated']} evaluated, "
                f"{totals['failed']} failed, {totals['skipped']} skipped, "
                f"{totals['unchanged']} unchanged."
            ),
        )

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        from .metrics import quality_summary

        results = list(form.instance.results.values("question_id", "manual_evaluation"))
        form.instance.summary.update(quality_summary(results))
        form.instance.save(update_fields=["summary"])


@admin.register(BenchmarkResult)
class BenchmarkResultAdmin(admin.ModelAdmin):
    form = BenchmarkResultAdminForm
    list_display = (
        "question_id",
        "run",
        "evaluation_status",
        "automated_evaluation_status",
        "quality_evaluation_status",
    )
    list_filter = (
        "evaluation_status",
        "automated_evaluation_status",
        "quality_evaluation_status",
        "run",
    )
    search_fields = ("question", "expected_answer", "normal_answer", "diet_answer")
    readonly_fields = (
        "run",
        "question_id",
        "question",
        "expected_answer",
        "automated_evaluation_status",
        "automated_evaluation",
        "evaluation_error",
        "quality_evaluation_status",
        "quality_evaluation_error",
        "auto_similarity_score",
        "judge_normal_score",
        "judge_diet_score",
        "judge_verdict",
        "judge_rationale",
        "evaluated_at",
    )
    fields = (
        "run",
        "question_id",
        "question",
        "expected_answer",
        "normal_answer",
        "diet_answer",
        "evaluation_status",
        "manual_evaluation",
        "automated_evaluation_status",
        "automated_evaluation",
        "evaluation_error",
        "quality_evaluation_status",
        "quality_evaluation_error",
        "auto_similarity_score",
        "judge_normal_score",
        "judge_diet_score",
        "judge_verdict",
        "judge_rationale",
        "evaluated_at",
    )

    def save_model(self, request, obj, form, change):
        obj.evaluation_status = (
            "manually_reviewed"
            if obj.manual_evaluation
            else "requires_manual_review"
        )
        super().save_model(request, obj, form, change)

        results = list(obj.run.results.values(
            "question_id",
            "manual_evaluation",
        ))
        from .metrics import quality_summary

        obj.run.summary.update(quality_summary(results))
        obj.run.save(update_fields=["summary"])


@admin.register(QueryHistory)
class QueryHistoryAdmin(admin.ModelAdmin):
    list_display = ("created_at", "mode", "question")
    list_filter = ("mode", "created_at")
    search_fields = ("question",)
    readonly_fields = ("created_at", "question", "mode", "results")
