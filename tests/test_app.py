import hashlib
import math
import re
import uuid
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import create_app
from llm import EMBED_DIM, LLMError
from pipeline import MAX_PAGES, parse_pdf
from store import MemoryStore

SAMPLE = (Path(__file__).parent.parent / "static" / "sample.pdf").read_bytes()


class FakeLLM:
    """Deterministic stand-in for Gemini: bag-of-words embeddings and canned extraction."""

    model = "fake"

    def __init__(self) -> None:
        self.fail = False

    async def extract(self, filename, text):
        if self.fail:
            raise LLMError("quota exceeded")
        return {"title": "Kora SX-5", "document_type": "Manual", "summary": "A hybrid inverter.",
                "key_points": ["5 kVA"], "entities": [{"name": "MPPT Controller", "type": "Component",
                "description": "Tracks PV power", "page": 1}], "relationships": [], "tables": []}

    async def embed(self, texts, *, query=False):
        out = []
        for t in texts:
            v = [0.0] * EMBED_DIM
            for word in re.findall(r"[a-z0-9]+", t.lower()):
                v[int(hashlib.md5(word.encode()).hexdigest(), 16) % EMBED_DIM] += 1
            n = math.sqrt(sum(x * x for x in v)) or 1
            out.append([x / n for x in v])
        return out

    async def answer(self, question, sources):
        return f"See page {sources[0]['page_number']} [1]."


@pytest.fixture
def llm():
    return FakeLLM()


@pytest.fixture
def client(llm):
    return TestClient(create_app(MemoryStore(), llm))


def headers(cid=None):
    return {"X-Client-Id": cid or str(uuid.uuid4())}


def upload(client, h, data=SAMPLE, name="manual.pdf"):
    return client.post("/api/documents", headers=h, files={"file": (name, data, "application/pdf")})


def make_pdf(pages, text="Hello world. This is a test page."):
    doc = pymupdf.open()
    for i in range(pages):
        doc.new_page().insert_text((72, 72), f"{text} {i}")
    return doc.tobytes()


def test_parser_finds_sections_and_tables():
    pages, chunks = parse_pdf(SAMPLE)
    assert pages == 6
    assert [c.section for c in chunks][:2] == ["1. PRODUCT OVERVIEW", "2. TECHNICAL SPECIFICATIONS"]
    assert "Max. PV input voltage | 500 V DC" in chunks[1].text
    assert all("USER & INSTALLATION MANUAL" not in c.text for c in chunks)  # running header removed


def test_parser_rejects_bad_input():
    with pytest.raises(ValueError):
        parse_pdf(b"%PDF-not really")
    with pytest.raises(ValueError, match="limit"):
        parse_pdf(make_pdf(MAX_PAGES + 1))


def test_upload_then_ask_with_citations(client):
    h = headers()
    res = upload(client, h)
    assert res.status_code == 201, res.text
    doc = res.json()
    assert doc["status"] == "ready" and doc["page_count"] == 6
    assert doc["extracted"]["sections"][0] == "1. PRODUCT OVERVIEW"

    ans = client.post(f"/api/documents/{doc['id']}/ask", headers=h,
                      json={"question": "What fault code means over-temperature?"}).json()
    assert ans["citations"][0]["page_number"] == 6
    assert ans["citations"][0]["cited"] is True
    assert ans["answer"] == "See page 6 [1]."


def test_documents_are_private_to_their_browser(client):
    owner, other = headers(), headers()
    doc = upload(client, owner).json()
    assert [d["id"] for d in client.get("/api/documents", headers=owner).json()] == [doc["id"]]
    assert client.get("/api/documents", headers=other).json() == []
    assert client.get(f"/api/documents/{doc['id']}", headers=other).status_code == 404
    assert client.delete(f"/api/documents/{doc['id']}", headers=other).status_code == 404
    assert client.delete(f"/api/documents/{doc['id']}", headers=owner).status_code == 204


def test_sample_is_shared_and_seeded_once(client):
    first = client.post("/api/sample").json()
    second = client.post("/api/sample").json()
    assert first["id"] == second["id"] and first["public"] is True
    h = headers()
    assert [d["id"] for d in client.get("/api/documents", headers=h).json()] == [first["id"]]
    assert client.delete(f"/api/documents/{first['id']}", headers=h).status_code == 403


def test_rejects_non_pdf_and_missing_client(client):
    assert upload(client, headers(), data=b"hello", name="x.txt").status_code == 415
    assert client.get("/api/documents").status_code == 400
    assert client.get("/api/documents", headers={"X-Client-Id": "nope"}).status_code == 400


def test_model_failure_marks_document_failed(client, llm):
    llm.fail = True
    h = headers()
    res = upload(client, h)
    assert res.status_code == 502 and "quota" in res.json()["detail"]
    [doc] = client.get("/api/documents", headers=h).json()
    assert doc["status"] == "failed"


def test_without_api_key_reports_ai_unavailable():
    c = TestClient(create_app(MemoryStore(), None, use_env_llm=False))
    assert c.get("/health").json()["ai"] is False
    assert upload(c, headers()).status_code == 503


def test_document_limit_per_browser(client, monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module, "MAX_DOCS_PER_CLIENT", 1)
    h = headers()
    assert upload(client, h).status_code == 201
    assert upload(client, h).status_code == 429


def test_gemini_retries_transient_overload(monkeypatch):
    import asyncio
    import httpx
    import llm as llm_module

    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) < 3:
            return httpx.Response(503, json={"error": {"message": "high demand"}})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "ok [1]"}]}}]})

    async def no_sleep(_):
        return None

    monkeypatch.setattr(llm_module.asyncio, "sleep", no_sleep)
    g = llm_module.Gemini("k", "m", "e")
    g._client = httpx.AsyncClient(base_url="https://x", transport=httpx.MockTransport(handler))
    src = [{"page_number": 1, "section": "S", "content": "c"}]
    assert asyncio.run(g.answer("q?", src)) == "ok [1]"
    assert len(calls) == 3


def test_falls_back_to_second_model_when_first_is_overloaded(monkeypatch):
    import asyncio
    import httpx
    import llm as llm_module

    seen = []

    def handler(request):
        seen.append(request.url.path.split("/")[-1])
        if "primary" in request.url.path:
            return httpx.Response(503, json={"error": {"message": "high demand"}})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "fallback [1]"}]}}]})

    async def no_sleep(_):
        return None

    monkeypatch.setattr(llm_module.asyncio, "sleep", no_sleep)
    g = llm_module.Gemini("k", "primary", "e", "backup")
    g._client = httpx.AsyncClient(base_url="https://x", transport=httpx.MockTransport(handler))
    assert asyncio.run(g.answer("q?", [{"page_number": 1, "section": "S", "content": "c"}])) == "fallback [1]"
    assert seen == ["primary:generateContent"] * 3 + ["backup:generateContent"]


def test_duplicate_samples_are_collapsed(client):
    store = client.app.state.store
    first = client.post("/api/sample").json()
    # simulate a racing second seed that also finished
    dup = asyncio_run(store.create_document("public", "dup.pdf"))
    asyncio_run(store.finish_document(dup["id"], 1, {}))
    assert client.post("/api/sample").json()["id"] == first["id"]
    assert [d["id"] for d in client.get("/api/documents", headers=headers()).json()] == [first["id"]]


def asyncio_run(coro):
    import asyncio
    return asyncio.run(coro)


def test_quota_error_also_falls_back(monkeypatch):
    import asyncio
    import httpx
    import llm as llm_module

    def handler(request):
        if "primary" in request.url.path:
            return httpx.Response(429, json={"error": {"message": "quota"}})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "lite [1]"}]}}]})

    g = llm_module.Gemini("k", "primary", "e", "backup")
    g._client = httpx.AsyncClient(base_url="https://x", transport=httpx.MockTransport(handler))
    assert asyncio.run(g.answer("q?", [{"page_number": 1, "section": "S", "content": "c"}])) == "lite [1]"
