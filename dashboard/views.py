from django.db.models import Count
from django.shortcuts import render
from django.views.decorators.csrf import ensure_csrf_cookie

from documents.models import Chunk, Document
from rag.evaluation_dataset import load_evaluation_dataset
from rag.metrics import overall_quality_score, quality_summary
from rag.models import BenchmarkRun


@ensure_csrf_cookie
def dashboard_home(request):
    latest_run = BenchmarkRun.objects.first()
    summary = latest_run.summary if latest_run else {}
    chart_data = []
    if latest_run:
        for result in latest_run.results.all()[:50]:
            normal_usage = result.normal_metrics.get("token_usage") or {}
            diet_usage = result.diet_metrics.get("token_usage") or {}
            normal_evaluation = result.manual_evaluation.get("normal") or {}
            diet_evaluation = result.manual_evaluation.get("diet") or {}
            chart_data.append({
                "question_id": result.question_id,
                "normal_prompt": normal_usage.get("prompt_tokens"),
                "diet_prompt": diet_usage.get("prompt_tokens"),
                "normal_total": normal_usage.get("total_tokens"),
                "diet_total": diet_usage.get("total_tokens"),
                "normal_latency": result.normal_metrics.get("total_response_seconds"),
                "diet_latency": result.diet_metrics.get("total_response_seconds"),
                "normal_quality": overall_quality_score(normal_evaluation),
                "diet_quality": overall_quality_score(diet_evaluation),
            })
        summary = {**summary, **quality_summary([
            {
                "question_id": result.question_id,
                "manual_evaluation": result.manual_evaluation,
            }
            for result in latest_run.results.all()
        ])}

    documents = Document.objects.annotate(
        chunk_count=Count("chunks"),
    ).order_by("-uploaded_at")
    context = {
        "document_count": Document.objects.count(),
        "chunk_count": Chunk.objects.count(),
        "processed_count": Document.objects.filter(status="processed").count(),
        "failed_count": Document.objects.filter(status="failed").count(),
        "processing_count": Document.objects.filter(status="processing").count(),
        "question_count": len(load_evaluation_dataset()),
        "file_types": Document.objects.values("file_type").annotate(count=Count("id")).order_by("file_type"),
        "recent_documents": documents[:6],
        "latest_run": latest_run,
        "summary": summary,
        "chart_data": chart_data,
    }
    return render(request, "dashboard/index.html", context)
