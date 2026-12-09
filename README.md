# DocuStruct

**Upload a PDF. Get its structure. Ask it questions and get answers cited to the page.**

**Live demo: [docustruct-emmy.vercel.app](https://docustruct-emmy.vercel.app)** · API docs: [/docs](https://docustruct-emmy.vercel.app/docs) · Try a question: [fault code 02](https://docustruct-emmy.vercel.app/?ask=What+does+fault+code+02+mean+and+how+is+it+fixed%3F)

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Gemini](https://img.shields.io/badge/Google%20Gemini-8E75B2?logo=googlegemini&logoColor=white)
![Postgres + pgvector](https://img.shields.io/badge/Postgres-pgvector-4169E1?logo=postgresql&logoColor=white)
![tests](https://github.com/emmy1472/DocuStruct/actions/workflows/tests.yml/badge.svg)

![DocuStruct screenshot](docs/screenshot.jpg)

DocuStruct turns long PDFs (technical manuals, specs, papers, policies) into structured, queryable knowledge:

- **Structure.** Gemini extracts a title, summary, key points, entities, relationships and every data table into a strict JSON schema.
- **Ask.** Questions are answered by retrieval-augmented generation (RAG) over the document's own text. Every claim carries a citation like `[2]`, and clicking it jumps to the highlighted passage on its page.
- **Private by default.** Each browser gets its own library. A sample inverter manual is shared, so visitors can try it in one click.

## How it works

```
 PDF ──▶ PyMuPDF ──────────────▶ chunks (page, section, text)
          · headings by font size        │
          · running headers removed      ├──▶ Gemini structured output ──▶ entities · relations · tables
          · tables rebuilt row by row    │                                       │
                                         └──▶ gemini-embedding-001 (768-d) ──▶ Postgres + pgvector (HNSW)
                                                                                 │
 question ──▶ embed ──▶ cosine top-5 (match_docustruct_chunks) ──▶ Gemini answers only from sources, cites [n]
```

1. **Parse.** PyMuPDF reads each page with font sizes and positions. Section headings are found by font size, running headers and page numbers are dropped, and lines on the same baseline are joined so table rows stay intact (`Max. PV input voltage | 500 V DC`). Long pages are split into overlapping ~1,400-character chunks.
2. **Structure and embed, in parallel.** One Gemini call returns schema-validated JSON (`responseSchema`), while all chunks are embedded in batched calls.
3. **Store.** Documents and extraction go in Postgres (`jsonb`). Chunks and their 768-dimension vectors go in a pgvector table with an HNSW cosine index.
4. **Answer.** The question is embedded, the five closest chunks are retrieved with a SQL function, and Gemini answers using only those numbered sources. The API reports which sources the answer actually cited.

## API

All document endpoints take an `X-Client-Id` header (a UUID the frontend stores in `localStorage`), which scopes the library to one browser.

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/documents` | Upload a PDF (multipart, ≤ 4 MB, ≤ 40 pages). Returns the processed document |
| `GET` | `/api/documents` | Your documents plus the public sample |
| `GET` | `/api/documents/{id}` | One document with its full extraction |
| `GET` | `/api/documents/{id}/chunks` | Indexed text chunks in reading order |
| `POST` | `/api/documents/{id}/ask` | `{"question": "..."}` → answer with citations |
| `DELETE` | `/api/documents/{id}` | Delete one of your documents |
| `GET` | `/health` | Storage backend and whether the model is configured |

```bash
curl -X POST https://docustruct-emmy.vercel.app/api/documents/<id>/ask \
  -H "X-Client-Id: 3f0c8f9e-5b1a-4c55-9f2e-0d8f6b2a1c77" -H "Content-Type: application/json" \
  -d '{"question": "What is the maximum PV input voltage?"}'
```

```json
{
  "answer": "The maximum PV input voltage is 500 V DC open-circuit, measured on the coldest day [1].",
  "citations": [{ "n": 1, "page_number": 2, "section": "2. TECHNICAL SPECIFICATIONS", "similarity": 0.81, "cited": true, "...": "..." }]
}
```

## Run it locally

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env    # add GEMINI_API_KEY (free at aistudio.google.com/apikey)
uvicorn app:app --reload
```

Without Supabase settings it stores everything in memory. To use Postgres, run [`supabase/schema.sql`](supabase/schema.sql) in your Supabase project and set `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`.

```bash
pytest -q          # 13 tests; Gemini is replaced by a deterministic fake
```

## Project layout

```
app.py              FastAPI routes, upload/ask flow, per-browser access control
pipeline.py         PDF parsing: headings, running-header removal, table rows, chunking
llm.py              Gemini REST client: structured extraction, batch embeddings, grounded answers
store.py            Supabase (PostgREST + pgvector RPC) and in-memory stores
static/index.html   The web app (vanilla JS, no build step)
static/sample.pdf   Demo document, generated by scripts/make_sample.py
supabase/schema.sql Tables, HNSW index, match function, RLS
tests/              API and parser tests
```

## Deployment

Hosted on Vercel as a Python function (`vercel.json` raises the time limit for long PDFs), with Supabase Postgres + pgvector. Environment variables: `GEMINI_API_KEY`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`. When the main model is overloaded or out of free quota, requests retry and then fall back to `gemini-flash-lite-latest`.

## License

MIT
