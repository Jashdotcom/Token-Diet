import json

from django.core.management.base import BaseCommand, CommandError

from rag.benchmark import run_benchmark


class Command(BaseCommand):
    help = "Run and persist a Token-Diet vs Normal RAG evaluation benchmark."

    def add_arguments(self, parser):
        parser.add_argument("--question-id", action="append", dest="question_ids")
        parser.add_argument("--limit", type=int)
        parser.add_argument("--top-k", type=int, default=5)
        parser.add_argument("--relevance-threshold", type=float, default=0.0)
        parser.add_argument("--redundancy-threshold", type=float, default=0.70)
        parser.add_argument("--repeats", type=int, default=1)
        parser.add_argument("--output-dir")

    def handle(self, *args, **options):
        if options["limit"] is not None and options["limit"] < 1:
            raise CommandError("--limit must be at least 1.")
        if options["top_k"] < 1:
            raise CommandError("--top-k must be at least 1.")
        if options["repeats"] < 1:
            raise CommandError("--repeats must be at least 1.")
        if not 0 <= options["redundancy_threshold"] <= 1:
            raise CommandError("--redundancy-threshold must be between 0 and 1.")

        try:
            result = run_benchmark(
                question_ids=options["question_ids"],
                limit=options["limit"],
                top_k=options["top_k"],
                relevance_threshold=options["relevance_threshold"],
                redundancy_threshold=options["redundancy_threshold"],
                repeats=options["repeats"],
                output_dir=options["output_dir"],
            )
        except ValueError as error:
            raise CommandError(str(error)) from error
        self.stdout.write(self.style.SUCCESS(f"Benchmark run {result['run_id']} completed."))
        self.stdout.write(json.dumps(result["summary"], indent=2))
        self.stdout.write(f"CSV: {result['exports']['csv']}")
        self.stdout.write(f"JSON: {result['exports']['json']}")
