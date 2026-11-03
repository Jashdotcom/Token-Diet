# Token Diet

Token Diet is a Django-based system focused on optimizing RAG pipelines by reducing unnecessary LLM context.

The project aims to reduce:

- Token usage
- API costs
- LLM latency

while maintaining relevant information and answer quality.

## Tech Stack

- Python
- Django
- Django REST Framework
- PostgreSQL
- RAG
- Vector Search
- BM25
- Reranking
- Context Compression
- LLM APIs

## Project Status

🚧 Currently under development.

## Planned Features

- Document ingestion
- Document retrieval
- Semantic search
- BM25 retrieval
- Reranking
- Context compression
- Token usage tracking
- Cost analysis
- Latency measurement
- REST APIs
- Evaluation and comparison

## Local Setup

### Clone the repository

```bash
git clone <repository-url>
cd Token-Diet

## Phase 4: Normal RAG Baseline and Token-Diet Evaluation

The project implements two RAG pipelines:

- Normal RAG retrieves relevant document chunks and sends them directly to the LLM.
- Token-Diet retrieves relevant chunks, compresses the context, and then sends it to the LLM.

Both pipelines track retrieved chunks, response time, and OpenRouter token usage.
Token-Diet additionally tracks the number of chunks remaining after compression.

### Evaluation

The evaluation dataset contains five questions.

| Metric | Result |
|---|---:|
| Evaluation questions | 5 |
| Average prompt-token reduction | 75.91% |
| Total prompt tokens before compression | 1,092 |
| Total prompt tokens after compression | 260 |
| Overall prompt-token reduction | 76.19% |

These are initial results from a small evaluation dataset. Further testing with more questions is needed to assess general performance.
