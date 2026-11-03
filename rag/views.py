from django.shortcuts import render
from rest_framework.response import Response
from rest_framework import status
from rest_framework.views import APIView

from rag.normal_rag import normal_rag

class NormalRAGView(APIView):

    def post(self, request):
        query = request.data.get("query")

        if not query or not query.strip():
            return Response(
                {"error": "Query is required"},
                status = status.HTTP_400_BAD_REQUEST,
            )

        result = normal_rag(query)

        return Response({
            "query": query,
            "answer": result["answer"],
            "metrics": result["metrics"],
        })