import logging

from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from dashboard.views import (
    benchmark_chart_data,
    benchmark_case_questions,
    benchmark_insights_summary,
    benchmark_run_options,
    benchmark_run_status,
    benchmark_runs,
    latest_completed_benchmark_run,
)
from rag.models import BenchmarkResult, BenchmarkRun, QueryHistory
from rag.normal_rag import normal_rag
from rag.pipeline import answer_query


logger = logging.getLogger(__name__)


def _normalize_history_question(question):
    return " ".join(question.split()).casefold()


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

        query_text = query.strip()
        normalized_query = _normalize_history_question(query_text)
        results = {}
        pipelines = []
        if mode in {"normal", "compare"}:
            pipelines.append(("normal", lambda: normal_rag(query_text, top_k=top_k)))
        if mode in {"token_diet", "compare"}:
            pipelines.append(("token_diet", lambda: answer_query(query_text, top_k=top_k)))

        for pipeline_name, run_pipeline in pipelines:
            try:
                results[pipeline_name] = run_pipeline()
            except Exception:
                logger.exception("%s pipeline failed for a dashboard query", pipeline_name)
                results[pipeline_name] = {
                    "error": "The pipeline could not complete this query. Check the server logs for details."
                }

        record = next(
            (
                item
                for item in QueryHistory.objects.filter(mode=mode)
                .only("pk", "question", "created_at")
                .order_by("-created_at", "-pk")
                .iterator()
                if _normalize_history_question(item.question) == normalized_query
            ),
            None,
        )
        if record is None:
            record = QueryHistory.objects.create(
                question=query_text,
                mode=mode,
                results=results,
            )
        else:
            record.question = query_text
            record.results = results
            record.created_at = timezone.now()
            record.save(update_fields=["question", "results", "created_at"])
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
        records = QueryHistory.objects.order_by("-created_at", "-pk")
        search = request.query_params.get("q", "").strip()
        if search:
            records = records.filter(Q(question__icontains=search))

        unique_records = []
        seen_queries = set()
        for item in records.iterator():
            query_key = (item.mode, _normalize_history_question(item.question))
            if query_key in seen_queries:
                continue
            seen_queries.add(query_key)
            unique_records.append(item)
            if len(unique_records) == 50:
                break
        return Response([_serialize_history(item) for item in unique_records])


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
        charts = benchmark_chart_data(run)
        return Response({
            "run": _serialize_benchmark_run(run) if run else None,
            "charts": charts,
            "insights": benchmark_insights_summary(charts),
            "case_questions": benchmark_case_questions(),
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
        charts = benchmark_chart_data(run)
        return Response({
            "run": _serialize_benchmark_run(run),
            "charts": charts,
            "insights": benchmark_insights_summary(charts),
            "case_questions": benchmark_case_questions(),
        })
