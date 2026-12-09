"""DocuStruct: turn a PDF into structured knowledge and ask it questions with page citations."""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from llm import LLM, LLMError, llm_from_env
from pipeline import PdfError, parse_pdf
from store import PUBLIC, Store, store_from_env

ROOT = Path(__file__).parent
STATIC = ROOT / "static"
MAX_BYTES = 4 * 1024 * 1024  # Vercel caps request bodies at 4.5 MB
MAX_DOCS_PER_CLIENT = 10
TOP_K = 5
CLIENT_RE = re.compile(r"^[0-9a-fA-F-]{32,36}$")
SAMPLE_FILE = STATIC / "sample.pdf"
SAMPLE_NAME = "Kora SX-5 Hybrid Inverter Manual.pdf"


class Ask(BaseModel):
    question: str = Field(..., min_length=3, max_length=500, examples=["What is the maximum PV input voltage?"])


class Citation(BaseModel):
    n: int
    page_number: int
    section: str
    chunk_index: int
    snippet: str
    similarity: float
    cited: bool


class Answer(BaseModel):
    question: str
    answer: str
    citations: list[Citation]


def _client(client_id: str | None) -> str:
    if not client_id or not CLIENT_RE.match(client_id):
        raise HTTPException(400, "Missing or invalid X-Client-Id header (a UUID that identifies your browser)")
    return client_id.lower()


def _summary(doc: dict[str, Any]) -> dict[str, Any]:
    """List view: everything except the heavy extraction payload."""
    ex = doc.get("extracted") or {}
    return {k: v for k, v in doc.items() if k != "extracted"} | {
        "title": ex.get("title"), "document_type": ex.get("document_type"), "public": doc["owner"] == PUBLIC}


def create_app(store: Store | None = None, llm: LLM | None = None, *, use_env_llm: bool = True) -> FastAPI:
    app = FastAPI(
        title="DocuStruct API",
        version="2.0.0",
        description="Upload a PDF, get its structure (summary, entities, relationships, tables) "
        "and ask questions answered only from the document, with page citations.",
    )
    app.state.store = store or store_from_env()
    app.state.llm = llm if llm is not None or not use_env_llm else llm_from_env()

    def need_llm() -> LLM:
        if app.state.llm is None:
            raise HTTPException(503, "The AI model isn't configured on this server (GEMINI_API_KEY is missing).")
        return app.state.llm

    async def visible(doc_id: str, client: str) -> dict[str, Any]:
        doc = await app.state.store.get_document(doc_id) if re.match(r"^[0-9a-f-]{36}$", doc_id) else None
        if not doc or doc["owner"] not in (client, PUBLIC):
            raise HTTPException(404, "Document not found")
        return doc

    async def ingest(owner: str, filename: str, data: bytes) -> dict[str, Any]:
        llm = need_llm()
        try:
            page_count, chunks = parse_pdf(data)
        except PdfError as exc:
            raise HTTPException(422, str(exc))
        doc = await app.state.store.create_document(owner, filename)
        try:
            full_text = "\n\n".join(f"--- Page {c.page_number} ---\n{c.text}" for c in chunks)
            extracted, vectors = await asyncio.gather(
                llm.extract(filename, full_text), llm.embed([f"{c.section}\n{c.text}" for c in chunks]))
            await app.state.store.add_chunks(doc["id"], [
                {"chunk_index": c.index, "page_number": c.page_number, "section": c.section, "content": c.text,
                 "embedding": v} for c, v in zip(chunks, vectors)])
            extracted["sections"] = list(dict.fromkeys(c.section for c in chunks))
            await app.state.store.finish_document(doc["id"], page_count, extracted)
        except LLMError as exc:
            await app.state.store.fail_document(doc["id"], str(exc))
            raise HTTPException(502, str(exc))
        return await app.state.store.get_document(doc["id"])

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    async def home() -> str:
        return (STATIC / "index.html").read_text(encoding="utf-8")

    @app.get("/sample.pdf", include_in_schema=False)
    async def sample_pdf() -> FileResponse:
        return FileResponse(SAMPLE_FILE, media_type="application/pdf", filename=SAMPLE_NAME)

    @app.get("/health", tags=["meta"])
    async def health() -> dict[str, Any]:
        return {"status": "ok", "storage": type(app.state.store).__name__, "ai": app.state.llm is not None,
                "model": getattr(app.state.llm, "model", None)}

    @app.get("/api/documents", tags=["documents"])
    async def list_documents(x_client_id: str | None = Header(None)) -> list[dict[str, Any]]:
        """Your documents plus the public sample."""
        return [_summary(d) for d in await app.state.store.list_documents(_client(x_client_id))]

    @app.post("/api/documents", status_code=201, tags=["documents"])
    async def upload(file: UploadFile = File(...), x_client_id: str | None = Header(None)) -> dict[str, Any]:
        """Upload a PDF (max 4 MB, 40 pages). It is parsed, structured and indexed before the response returns."""
        client = _client(x_client_id)
        name = Path(file.filename or "document.pdf").name[:200]
        data = await file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(413, "That file is over 4 MB.")
        if not data.startswith(b"%PDF"):
            raise HTTPException(415, "Only PDF files are supported.")
        if await app.state.store.count_owned(client) >= MAX_DOCS_PER_CLIENT:
            raise HTTPException(429, f"You can keep up to {MAX_DOCS_PER_CLIENT} documents. Delete one to upload another.")
        return await ingest(client, name, data)

    @app.get("/api/documents/{doc_id}", tags=["documents"])
    async def get_document(doc_id: str, x_client_id: str | None = Header(None)) -> dict[str, Any]:
        """One document with its full structured extraction."""
        doc = await visible(doc_id, _client(x_client_id))
        return doc | {"public": doc["owner"] == PUBLIC}

    @app.get("/api/documents/{doc_id}/chunks", tags=["documents"])
    async def get_chunks(doc_id: str, x_client_id: str | None = Header(None)) -> list[dict[str, Any]]:
        """The indexed text chunks, in reading order."""
        await visible(doc_id, _client(x_client_id))
        return await app.state.store.get_chunks(doc_id)

    @app.delete("/api/documents/{doc_id}", status_code=204, tags=["documents"])
    async def delete_document(doc_id: str, x_client_id: str | None = Header(None)) -> None:
        client = _client(x_client_id)
        doc = await visible(doc_id, client)
        if doc["owner"] != client:
            raise HTTPException(403, "The sample document can't be deleted.")
        await app.state.store.delete_document(doc_id)

    @app.post("/api/documents/{doc_id}/ask", response_model=Answer, tags=["questions"])
    async def ask(doc_id: str, body: Ask, x_client_id: str | None = Header(None)) -> Answer:
        """Retrieve the most relevant chunks with vector search and answer only from them."""
        doc = await visible(doc_id, _client(x_client_id))
        if doc["status"] != "ready":
            raise HTTPException(409, "This document isn't ready yet.")
        llm = need_llm()
        try:
            [vector] = await llm.embed([body.question], query=True)
            hits = await app.state.store.search(doc_id, vector, TOP_K)
            text = await llm.answer(body.question, hits) if hits else "I couldn't find anything relevant in this document."
        except LLMError as exc:
            raise HTTPException(502, str(exc))
        cited = {int(n) for n in re.findall(r"\[(\d+)\]", text)}
        return Answer(question=body.question, answer=text, citations=[
            Citation(n=i, page_number=h["page_number"], section=h["section"], chunk_index=h["chunk_index"],
                     snippet=h["content"][:360], similarity=round(float(h["similarity"]), 4), cited=i in cited)
            for i, h in enumerate(hits, 1)])

    @app.post("/api/sample", tags=["meta"])
    async def ensure_sample() -> dict[str, Any]:
        """Index the bundled sample manual once, so every visitor has something to try."""
        existing = [d for d in await app.state.store.list_documents(PUBLIC) if d["owner"] == PUBLIC]
        ready = sorted((d for d in existing if d["status"] == "ready"), key=lambda d: d["created_at"])
        if ready:
            for extra in ready[1:]:  # two first visitors can race; keep the oldest copy
                await app.state.store.delete_document(extra["id"])
            return _summary(ready[0])
        busy = [d for d in existing if d["status"] == "processing"
                and datetime.now(timezone.utc) - datetime.fromisoformat(d["created_at"]) < timedelta(minutes=3)]
        if busy:
            return _summary(busy[0])
        for d in existing:
            await app.state.store.delete_document(d["id"])
        return _summary(await ingest(PUBLIC, SAMPLE_NAME, SAMPLE_FILE.read_bytes()))

    return app


app = create_app()
