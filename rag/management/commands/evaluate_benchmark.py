import hashlib
import logging
from datetime import datetime, timezone

from django.core.management.base import BaseCommand, CommandError

from rag.answer_evaluation import RUBRIC_VERSION, evaluate_answer, evaluator_configuration
from rag.models import BenchmarkRun


logger = logging.getLogger(__name__)


def _stored_context(result):
    normal_metrics = (
        result.normal_metrics if isinstance(result.normal_metrics, dict) else {}
    )
    diet_metrics = result.diet_metrics if isinstance(result.diet_metrics, dict) else {}
    context = (
        normal_metrics.get("original_context")
        or diet_metrics.get("original_context")
        or ""
    )
    return context if isinstance(context, str) else ""


class Command(BaseCommand):
    help = "Evaluate stored benchmark answers with an LLM judge."

    def add_arguments(self, parser):
        parser.add_argument("--run-id", type=int, required=True)
        parser.add_argument("--question-id")
        parser.add_argument("--result-id", type=int)
        parser.add_argument(
            "--force",
            action="store_true",
            help="Re-evaluate results that already have a successful judge evaluation.",
        )

    def handle(self, *args, **options):
        if options["question_id"] and options["result_id"]:
            raise CommandError("--question-id and --result-id cannot be used together.")
        try:
            run = BenchmarkRun.objects.get(pk=options["run_id"])
        except BenchmarkRun.DoesNotExist as error:
            raise CommandError(f"Benchmark run {options['run_id']} was not found.") from error

        results = run.results.all()
        if options["result_id"]:
            results = results.filter(pk=options["result_id"])
        elif options["question_id"]:
            results = results.filter(question_id=options["question_id"])
        results = list(results)
        if not results:
            raise CommandError("No benchmark results matched the requested selection.")

        evaluated = failed = skipped = unchanged = 0
        configuration = None
        for result in results:
            if (
                result.automated_evaluation_status == "evaluated"
                and result.automated_evaluation
                and not options["force"]
            ):
                unchanged += 1
                continue

            if result.normal_status not in {"answered", "empty_context"} or (
                result.diet_status not in {"answered", "empty_context"}
                or not result.normal_answer
                or not result.diet_answer
            ):
                result.automated_evaluation_status = "skipped"
                result.evaluation_error = (
                    "Both pipeline answers must be present before evaluation."
                )
                result.automated_evaluation = {
                    "question_id": result.question_id,
                    "normal": None,
                    "token_diet": None,
                    "warnings": [result.evaluation_error],
                }
                result.save(update_fields=[
                    "automated_evaluation_status",
                    "automated_evaluation",
                    "evaluation_error",
                ])
                skipped += 1
                continue

            context = _stored_context(result)
            evaluation = {
                "question_id": result.question_id,
                "normal": None,
                "token_diet": None,
                "warnings": [],
            }
            try:
                for pipeline, answer in (
                    ("normal", result.normal_answer),
                    ("token_diet", result.diet_answer),
                ):
                    evaluation[pipeline] = evaluate_answer(
                        question_id=result.question_id,
                        question=result.question,
                        answer=answer,
                        source_context=context,
                        expected_answer=result.expected_answer,
                    )

                if configuration is None:
                    configuration = evaluator_configuration()
                evaluation["metadata"] = {
                    "model": configuration["model"],
                    "model_source": configuration["model_source"],
                    "credentials_source": configuration["credentials_source"],
                    "base_url_source": configuration["base_url_source"],
                    "provider_base_url": configuration["base_url"],
                    "rubric_version": RUBRIC_VERSION,
                    "source_context_sha256": hashlib.sha256(
                        context.encode("utf-8")
                    ).hexdigest(),
                    "evaluated_at": datetime.now(timezone.utc).isoformat(),
                }
                evaluation["warnings"] = [
                    warning
                    for pipeline in ("normal", "token_diet")
                    for warning in evaluation[pipeline]["warnings"]
                ]
                result.automated_evaluation_status = "evaluated"
                result.evaluation_error = ""
                evaluated += 1
            except Exception as error:
                logger.exception(
                    "Automated evaluation failed for benchmark result %s.",
                    result.pk,
                )
                result.automated_evaluation_status = "failed"
                result.evaluation_error = f"{type(error).__name__}: {error}"[:2000]
                evaluation["warnings"].append("Evaluation failed; no complete scores were produced.")
                evaluation["metadata"] = {
                    "rubric_version": RUBRIC_VERSION,
                    "source_context_sha256": hashlib.sha256(
                        context.encode("utf-8")
                    ).hexdigest(),
                    "evaluated_at": datetime.now(timezone.utc).isoformat(),
                }
                failed += 1
            result.automated_evaluation = evaluation
            result.save(update_fields=[
                "automated_evaluation_status",
                "automated_evaluation",
                "evaluation_error",
            ])

        self.stdout.write(self.style.SUCCESS(
            f"Run {run.pk}: {evaluated} evaluated, {failed} failed, "
            f"{skipped} skipped, {unchanged} already evaluated."
        ))
