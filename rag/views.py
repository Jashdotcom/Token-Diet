import logging

from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from dashboard.views import (
    automated_quality_summary,
    benchmark_chart_data,
    benchmark_quality_summary,
    benchmark_run_options,
    benchmark_run_status,
    benchmark_runs,
    latest_completed_benchmark_run,
)
from rag.models import BenchmarkResult, BenchmarkRun, QueryHistory
from rag.normal_rag import normal_rag
from rag.pipeline import answer_query
from rag.quality_evaluation import evaluate_benchmark_run_quality


logger = logging.getLogger(__name__)


def _serialize_history(record):
    return {
        "id": record.pk,
        "question": record.question,
        "mode": record.mode,
        "created_at": record.created_at.isoformat(),
        "results": record.results,
    }


@method_decorator(csrf_protect, name="dispatch")
class QueryView(APIView):
    def post(self, request):
        body = request.data
        if not isinstance(body, dict):
            return Response({"error": "A JSON object is required."}, status=status.HTTP_400_BAD_REQUEST)

        query = body.get("query")
        mode = body.get("mode", "normal")
        top_k = body.get("top_k", 5)
        if not isinstance(query, str) or not query.strip():
            return Response({"error": "A non-empty query is required."}, status=status.HTTP_400_BAD_REQUEST)
        if len(query) > 2000:
            return Response({"error": "Query must be 2000 characters or fewer."}, status=status.HTTP_400_BAD_REQUEST)
        if mode not in {"normal", "token_diet", "compare"}:
            return Response({"error": "Mode must be normal, token_diet, or compare."}, status=status.HTTP_400_BAD_REQUEST)
        if not isinstance(top_k, int) or isinstance(top_k, bool) or not 1 <= top_k <= 20:
            return Response({"error": "top_k must be an integer from 1 to 20."}, status=status.HTTP_400_BAD_REQUEST)

        results = {}
        pipelines = []
        if mode in {"normal", "compare"}:
            pipelines.append(("normal", lambda: normal_rag(query.strip(), top_k=top_k)))
        if mode in {"token_diet", "compare"}:
            pipelines.append(("token_diet", lambda: answer_query(query.strip(), top_k=top_k)))

        for pipeline_name, run_pipeline in pipelines:
            try:
                results[pipeline_name] = run_pipeline()
            except Exception:
                logger.exception("%s pipeline failed for a dashboard query", pipeline_name)
                results[pipeline_name] = {
                    "error": "The pipeline could not complete this query. Check the server logs for details."
                }

        record = QueryHistory.objects.create(
            question=query.strip(),
            mode=mode,
            results=results,
        )
        response_data = {
            "id": record.pk,
            "query": record.question,
            "mode": mode,
            "created_at": record.created_at.isoformat(),
            "results": results,
        }
        if mode in {"normal", "token_diet"}:
            selected_result = results["normal"] if mode == "normal" else results["token_diet"]
            if "error" not in selected_result:
                response_data.update(selected_result)
        if all("error" in result for result in results.values()):
            return Response(response_data, status=status.HTTP_502_BAD_GATEWAY)
        return Response(response_data)


@method_decorator(csrf_protect, name="dispatch")
class QueryHistoryView(APIView):
    def get(self, request):
        records = QueryHistory.objects.all()
        search = request.query_params.get("q", "").strip()
        if search:
            records = records.filter(Q(question__icontains=search))
        return Response([_serialize_history(item) for item in records[:50]])


@method_decorator(csrf_protect, name="dispatch")
class BenchmarkResultView(APIView):
    def get(self, request, result_id):
        try:
            result = BenchmarkResult.objects.get(pk=result_id)
        except BenchmarkResult.DoesNotExist:
            return Response({"error": "Benchmark result was not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response({
            "question_id": result.question_id,
            "question": result.question,
            "expected_answer": result.expected_answer,
            "category": result.category,
            "normal_status": result.normal_status,
            "diet_status": result.diet_status,
            "normal_answer": result.normal_answer,
            "diet_answer": result.diet_answer,
            "normal_metrics": result.normal_metrics,
            "diet_metrics": result.diet_metrics,
            "evaluation_status": result.evaluation_status,
            "automated_evaluation_status": result.automated_evaluation_status,
            "automated_evaluation": result.automated_evaluation,
            "evaluation_error": result.evaluation_error,
            "manual_evaluation": result.manual_evaluation,
            "quality_evaluation_status": result.quality_evaluation_status,
            "quality_evaluation_error": result.quality_evaluation_error,
            "auto_similarity_score": result.auto_similarity_score,
            "judge_normal_score": result.judge_normal_score,
            "judge_diet_score": result.judge_diet_score,
            "judge_verdict": result.judge_verdict,
            "judge_rationale": result.judge_rationale,
            "evaluated_at": (
                result.evaluated_at.isoformat() if result.evaluated_at else None
            ),
        })


class LatestBenchmarkView(APIView):
    def get(self, request):
        runs = benchmark_runs()
        run = latest_completed_benchmark_run(runs)
        return Response({
            "run": _serialize_benchmark_run(run) if run else None,
            "charts": benchmark_chart_data(run),
            "evaluation_summary": automated_quality_summary(run),
            "quality_summary": benchmark_quality_summary(run),
            "runs": benchmark_run_options(runs),
            "latest_completed_run_id": run.pk if run else None,
        })


def _serialize_benchmark_run(run):
    return {
        "id": run.pk,
        "created_at": run.created_at.isoformat(),
        "status": benchmark_run_status(run),
        "result_count": run.result_count,
        "summary": run.summary if isinstance(run.summary, dict) else {},
    }


class BenchmarkRunsView(APIView):
    def get(self, request):
        runs = benchmark_runs()
        latest_run = latest_completed_benchmark_run(runs)
        return Response({
            "runs": benchmark_run_options(runs),
            "latest_completed_run_id": latest_run.pk if latest_run else None,
        })


class BenchmarkRunInsightsView(APIView):
    def get(self, request, run_id):
        run = get_object_or_404(
            BenchmarkRun.objects.annotate(result_count=Count("results"))
            .prefetch_related("results"),
            pk=run_id,
        )
        if benchmark_run_status(run) != "completed":
            return Response(
                {
                    "error": "This benchmark run is incomplete and cannot be charted.",
                    "run": _serialize_benchmark_run(run),
                },
                status=status.HTTP_409_CONFLICT,
            )
        return Response({
            "run": _serialize_benchmark_run(run),
            "charts": benchmark_chart_data(run),
            "evaluation_summary": automated_quality_summary(run),
            "quality_summary": benchmark_quality_summary(run),
        })


@method_decorator(csrf_protect, name="dispatch")
class BenchmarkRunQualityEvaluationView(APIView):
    def post(self, request, run_id):
        run = get_object_or_404(
            BenchmarkRun.objects.annotate(result_count=Count("results"))
            .prefetch_related("results"),
            pk=run_id,
        )
        if benchmark_run_status(run) != "completed":
            return Response(
                {"error": "Only completed benchmark runs can be evaluated."},
                status=status.HTTP_409_CONFLICT,
            )
        if not isinstance(request.data, dict):
            return Response(
                {"error": "A JSON object is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        force = request.data.get("force", False)
        if not isinstance(force, bool):
            return Response(
                {"error": "force must be a boolean."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        counts = evaluate_benchmark_run_quality(run, force=force)
        run.refresh_from_db()
        return Response({
            "run": _serialize_benchmark_run(run),
            "charts": benchmark_chart_data(run),
            "evaluation_summary": automated_quality_summary(run),
            "quality_summary": benchmark_quality_summary(run),
            "evaluation_counts": counts,
        })
