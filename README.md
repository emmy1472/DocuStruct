# DocuStruct

**Agentic document ingestion and structured knowledge extraction, with retrieval-augmented Q&A and page-level citations.**

![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?logo=postgresql&logoColor=white)
![Qdrant](https://img.shields.io/badge/Qdrant-vector%20DB-DC244C)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)
![CI](https://github.com/emmy1472/DocuStruct/actions/workflows/ci.yml/badge.svg)

DocuStruct turns long PDF documents (technical manuals, specs, reports) into **structured, queryable knowledge**. Upload a PDF and the pipeline parses it page by page, uses an LLM to extract entities, relationships and tables into a strict schema, embeds every chunk into a vector database, and lets you ask natural-language questions that are answered **only from the document**, with citations back to the source page.

## Features

- **PDF parsing with layout awareness.** PyMuPDF splits documents into page chunks and detects section headings heuristically.
- **Schema-enforced LLM extraction.** Google Gemini returns JSON that is validated against Pydantic models (`Entity`, `Relationship`, `ExtractedTable`), so the output is predictable and type-safe.
- **Vector indexing.** Each chunk is embedded (`text-embedding-004`, 768-dim) and stored in Qdrant with page and section metadata.
- **RAG query endpoint.** Retrieves the top matching chunks, optionally filtered to a single document, and generates a grounded answer with page citations.
- **Asynchronous processing.** Uploads return `202 Accepted` immediately. Parsing and indexing run in the background, and document status moves through `PROCESSING` to `COMPLETED` or `FAILED`.
- **Production setup.** Async SQLAlchemy and asyncpg, Docker, docker-compose, GitHub Actions CI (Ruff, Black, pipeline tests) and a one-click Render blueprint.

## Architecture

```
          ┌─────────────┐   upload PDF    ┌──────────────────────────────┐
 Client ─▶│  FastAPI    │ ──────────────▶ │ Background task              │
          │  /api/v1    │                 │  1. Parse (PyMuPDF)          │
          └─────┬───────┘                 │  2. Extract (Gemini → JSON)  │
                │                         │  3. Embed + index (Qdrant)   │
                │ status / metadata       └──────────┬───────────────────┘
                ▼                                    │
          ┌─────────────┐                    ┌───────▼──────┐
          │ PostgreSQL  │◀── extracted data ─│   Qdrant     │◀── /query (RAG)
          └─────────────┘                    └──────────────┘
```

## API

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/v1/documents/upload` | Upload a PDF and start background processing |
| `GET` | `/api/v1/documents` | List documents and their processing status |
| `GET` | `/api/v1/documents/{id}` | Get one document with its extracted structured data |
| `POST` | `/api/v1/query` | Ask a question and get an answer with page citations |

Interactive docs are available at `/docs` (Swagger UI) once the server is running.

**Example query**

```bash
curl -X POST http://localhost:8000/api/v1/query \
  -H "Content-Type: application/json" \
  -d '{"query": "What are the electrical limits of the CoreProcessor?"}'
```

```json
{
  "query": "What are the electrical limits of the CoreProcessor?",
  "answer": "The CoreProcessor operates within ...",
  "citations": [{ "source_chunk_id": "…", "page_number": 2, "text_segment": "…" }]
}
```

## Getting started

**Prerequisites:** Python 3.11+, Poetry, Docker and a [Google Gemini API key](https://aistudio.google.com/app/apikey).

```bash
git clone https://github.com/emmy1472/DocuStruct.git
cd DocuStruct

# 1. Start PostgreSQL, Qdrant and Redis
docker compose up -d

# 2. Configure the environment
cp .env.example .env        # then add your GEMINI_API_KEY

# 3. Install and run
poetry install
poetry run uvicorn src.api.main:app --reload
```

Then open http://localhost:8000/docs.

**Run the pipeline test** (it generates a sample PDF and runs it through parsing and extraction):

```bash
poetry run python test_pipeline.py
```

## Deployment

See [DEPLOYMENT.md](DEPLOYMENT.md) for a free hosted setup on Render, with Qdrant Cloud and Upstash Redis.

## Project structure

```
src/
├── api/            # FastAPI app and routers
├── core/           # Settings, database and Qdrant clients
└── pipeline/       # PDF parser, Gemini extractor, Pydantic schemas
```

## Roadmap

- [ ] Move background processing to Celery workers (Redis is already provisioned)
- [ ] Knowledge-graph view of extracted entities and relationships
- [ ] Support for DOCX and scanned PDFs (OCR)
- [ ] Web UI for uploads and chat
