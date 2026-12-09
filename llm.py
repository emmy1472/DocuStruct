"""Google Gemini over its REST API: structured extraction, embeddings and grounded answers."""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any, Protocol

import httpx

EMBED_DIM = 768
API = "https://generativelanguage.googleapis.com/v1beta"
EXTRACT_CHAR_LIMIT = 60_000


class LLMError(RuntimeError):
    """The model call failed or returned something unusable."""


class ModelBusy(LLMError):
    """The model stayed overloaded (5xx) after retries, or its quota is used up (429)."""


class LLM(Protocol):
    async def extract(self, filename: str, text: str) -> dict[str, Any]: ...
    async def embed(self, texts: list[str], *, query: bool = False) -> list[list[float]]: ...
    async def answer(self, question: str, sources: list[dict[str, Any]]) -> str: ...


# Response schema for structured extraction (OpenAPI subset accepted by Gemini).
_S = {"type": "STRING"}
EXTRACTION_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "title": _S,
        "document_type": {**_S, "description": "e.g. Installation manual, Research paper, Contract, Policy"},
        "summary": {**_S, "description": "3-4 sentence overview of the whole document"},
        "key_points": {"type": "ARRAY", "items": _S, "description": "5-8 most important facts"},
        "entities": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "name": _S,
                    "type": {**_S, "description": "Component, Organization, Person, Standard, Metric, Process, Location, Product or Concept"},
                    "description": _S,
                    "page": {"type": "INTEGER"},
                },
                "required": ["name", "type", "description"],
            },
        },
        "relationships": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "source": _S,
                    "relation": {**_S, "description": "short verb phrase, e.g. depends on, powers, regulates"},
                    "target": _S,
                },
                "required": ["source", "relation", "target"],
            },
        },
        "tables": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "title": _S,
                    "page": {"type": "INTEGER"},
                    "headers": {"type": "ARRAY", "items": _S},
                    "rows": {"type": "ARRAY", "items": {"type": "ARRAY", "items": _S}},
                },
                "required": ["title", "headers", "rows"],
            },
        },
    },
    "required": ["title", "document_type", "summary", "key_points", "entities", "relationships", "tables"],
}

EXTRACT_PROMPT = """You are a document analyst. Read the document below and extract its structure.
Rules:
- Use only information in the document. Never invent values.
- Entities: the 8-25 most important named things. Give the page where each is first described.
- Relationships: up to 20 meaningful links between those entities, using their exact names.
- Tables: reproduce every real data table you can find (specs, limits, schedules, prices), with all rows.

Document: {filename}

{text}"""

ANSWER_PROMPT = """Answer the question using ONLY the numbered sources from a document.
Cite every claim with the source number in square brackets, like [1] or [2][3].
If the sources don't contain the answer, say you couldn't find it in this document.
Be concise and specific: quote exact figures, names and steps when they are given.

Question: {question}

Sources:
{sources}"""


class Gemini:
    def __init__(self, api_key: str, model: str, embed_model: str, fallback_model: str | None = None) -> None:
        self.model = model
        self.fallback_model = fallback_model
        self.embed_model = embed_model
        self._client = httpx.AsyncClient(base_url=API, headers={"x-goog-api-key": api_key}, timeout=90)

    async def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        for attempt in range(3):
            try:
                res = await self._client.post(path, json=body)
            except httpx.HTTPError as exc:
                if attempt == 2:
                    raise LLMError(f"Couldn't reach Gemini: {exc}") from exc
                await asyncio.sleep(1.5 * 2**attempt)
                continue
            if res.status_code not in (500, 502, 503, 504) or attempt == 2:
                break
            await asyncio.sleep(1.5 * 2**attempt)  # transient overload: back off 1.5s, then 3s
        if res.status_code in (500, 502, 503, 504):
            raise ModelBusy("The AI model is busy right now. Please try again in a moment.")
        if res.status_code == 429:
            raise ModelBusy("The free AI quota is used up for the moment. Please try again in a minute.")
        if res.status_code >= 400:
            try:
                message = res.json()["error"]["message"]
            except Exception:
                message = res.text[:200]
            raise LLMError(f"Gemini error {res.status_code}: {message}")
        return res.json()

    async def _generate(self, prompt: str, config: dict[str, Any]) -> str:
        body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": config}
        models = [self.model] + ([self.fallback_model] if self.fallback_model else [])
        for i, model in enumerate(models):
            try:
                data = await self._post(f"/models/{model}:generateContent", body)
                break
            except ModelBusy:
                if i == len(models) - 1:
                    raise  # every model is overloaded
        try:
            parts = data["candidates"][0]["content"]["parts"]
        except (KeyError, IndexError) as exc:
            raise LLMError("Gemini returned no answer.") from exc
        return "".join(p.get("text", "") for p in parts if not p.get("thought"))

    async def extract(self, filename: str, text: str) -> dict[str, Any]:
        raw = await self._generate(
            EXTRACT_PROMPT.format(filename=filename, text=text[:EXTRACT_CHAR_LIMIT]),
            {"temperature": 0.1, "responseMimeType": "application/json", "responseSchema": EXTRACTION_SCHEMA},
        )
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise LLMError("Gemini returned malformed JSON.") from exc

    async def embed(self, texts: list[str], *, query: bool = False) -> list[list[float]]:
        task = "RETRIEVAL_QUERY" if query else "RETRIEVAL_DOCUMENT"
        vectors: list[list[float]] = []
        for start in range(0, len(texts), 100):
            batch = texts[start : start + 100]
            data = await self._post(
                f"/models/{self.embed_model}:batchEmbedContents",
                {
                    "requests": [
                        {
                            "model": f"models/{self.embed_model}",
                            "content": {"parts": [{"text": t}]},
                            "taskType": task,
                            "outputDimensionality": EMBED_DIM,
                        }
                        for t in batch
                    ]
                },
            )
            vectors.extend(e["values"] for e in data["embeddings"])
        return vectors

    async def answer(self, question: str, sources: list[dict[str, Any]]) -> str:
        block = "\n\n".join(
            f"[{i}] (page {s['page_number']}, {s['section']})\n{s['content']}" for i, s in enumerate(sources, 1)
        )
        return (await self._generate(ANSWER_PROMPT.format(question=question, sources=block), {"temperature": 0.2})).strip()


def llm_from_env() -> LLM | None:
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        return None
    return Gemini(
        key,
        os.environ.get("GEMINI_MODEL", "gemini-flash-latest"),
        os.environ.get("GEMINI_EMBED_MODEL", "gemini-embedding-001"),
        os.environ.get("GEMINI_FALLBACK_MODEL", "gemini-flash-lite-latest") or None,
    )
