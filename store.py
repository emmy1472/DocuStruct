"""Document and vector storage.

`SupabaseStore` keeps documents in Postgres and chunk embeddings in pgvector,
through Supabase's REST API. `MemoryStore` does the same in memory for tests
and local runs without a database.
"""

from __future__ import annotations

import math
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Protocol

import httpx

PUBLIC = "public"
DOC_FIELDS = "id,owner,filename,status,error,page_count,extracted,created_at"


class Store(Protocol):
    async def create_document(self, owner: str, filename: str) -> dict[str, Any]: ...
    async def finish_document(self, doc_id: str, page_count: int, extracted: dict[str, Any]) -> None: ...
    async def fail_document(self, doc_id: str, error: str) -> None: ...
    async def list_documents(self, owner: str) -> list[dict[str, Any]]: ...
    async def get_document(self, doc_id: str) -> dict[str, Any] | None: ...
    async def delete_document(self, doc_id: str) -> None: ...
    async def count_owned(self, owner: str) -> int: ...
    async def add_chunks(self, doc_id: str, chunks: list[dict[str, Any]]) -> None: ...
    async def get_chunks(self, doc_id: str) -> list[dict[str, Any]]: ...
    async def search(self, doc_id: str, vector: list[float], k: int) -> list[dict[str, Any]]: ...


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


class MemoryStore:
    def __init__(self) -> None:
        self.docs: dict[str, dict[str, Any]] = {}
        self.chunks: dict[str, list[dict[str, Any]]] = {}

    async def create_document(self, owner: str, filename: str) -> dict[str, Any]:
        doc = {"id": str(uuid.uuid4()), "owner": owner, "filename": filename, "status": "processing",
               "error": None, "page_count": None, "extracted": None, "created_at": _now()}
        self.docs[doc["id"]] = doc
        return dict(doc)

    async def finish_document(self, doc_id: str, page_count: int, extracted: dict[str, Any]) -> None:
        self.docs[doc_id].update(status="ready", page_count=page_count, extracted=extracted)

    async def fail_document(self, doc_id: str, error: str) -> None:
        self.docs[doc_id].update(status="failed", error=error)

    async def list_documents(self, owner: str) -> list[dict[str, Any]]:
        rows = [d for d in self.docs.values() if d["owner"] in (owner, PUBLIC)]
        return sorted(rows, key=lambda d: d["created_at"], reverse=True)

    async def get_document(self, doc_id: str) -> dict[str, Any] | None:
        doc = self.docs.get(doc_id)
        return dict(doc) if doc else None

    async def delete_document(self, doc_id: str) -> None:
        self.docs.pop(doc_id, None)
        self.chunks.pop(doc_id, None)

    async def count_owned(self, owner: str) -> int:
        return sum(1 for d in self.docs.values() if d["owner"] == owner)

    async def add_chunks(self, doc_id: str, chunks: list[dict[str, Any]]) -> None:
        self.chunks.setdefault(doc_id, []).extend(chunks)

    async def get_chunks(self, doc_id: str) -> list[dict[str, Any]]:
        return [{k: v for k, v in c.items() if k != "embedding"} for c in self.chunks.get(doc_id, [])]

    async def search(self, doc_id: str, vector: list[float], k: int) -> list[dict[str, Any]]:
        scored = [
            {**{key: v for key, v in c.items() if key != "embedding"}, "similarity": _cosine(vector, c["embedding"])}
            for c in self.chunks.get(doc_id, [])
        ]
        return sorted(scored, key=lambda c: c["similarity"], reverse=True)[:k]


class SupabaseStore:
    def __init__(self, url: str, service_key: str) -> None:
        self._client = httpx.AsyncClient(
            base_url=url.rstrip("/") + "/rest/v1",
            headers={"apikey": service_key, "Authorization": f"Bearer {service_key}"},
            timeout=20,
        )

    async def _req(self, method: str, path: str, **kw: Any) -> Any:
        res = await self._client.request(method, path, **kw)
        res.raise_for_status()
        return res.json() if res.content else None

    async def create_document(self, owner: str, filename: str) -> dict[str, Any]:
        rows = await self._req("POST", "/docustruct_documents", json={"owner": owner, "filename": filename},
                               headers={"Prefer": "return=representation"}, params={"select": DOC_FIELDS})
        return rows[0]

    async def finish_document(self, doc_id: str, page_count: int, extracted: dict[str, Any]) -> None:
        await self._req("PATCH", "/docustruct_documents", params={"id": f"eq.{doc_id}"},
                        json={"status": "ready", "page_count": page_count, "extracted": extracted})

    async def fail_document(self, doc_id: str, error: str) -> None:
        await self._req("PATCH", "/docustruct_documents", params={"id": f"eq.{doc_id}"},
                        json={"status": "failed", "error": error[:500]})

    async def list_documents(self, owner: str) -> list[dict[str, Any]]:
        return await self._req("GET", "/docustruct_documents", params={
            "select": DOC_FIELDS, "owner": f"in.({PUBLIC},{owner})", "order": "created_at.desc"})

    async def get_document(self, doc_id: str) -> dict[str, Any] | None:
        rows = await self._req("GET", "/docustruct_documents", params={"select": DOC_FIELDS, "id": f"eq.{doc_id}"})
        return rows[0] if rows else None

    async def delete_document(self, doc_id: str) -> None:
        await self._req("DELETE", "/docustruct_documents", params={"id": f"eq.{doc_id}"})

    async def count_owned(self, owner: str) -> int:
        res = await self._client.head("/docustruct_documents", params={"owner": f"eq.{owner}"},
                                      headers={"Prefer": "count=exact"})
        res.raise_for_status()
        return int(res.headers.get("content-range", "*/0").split("/")[-1] or 0)

    async def add_chunks(self, doc_id: str, chunks: list[dict[str, Any]]) -> None:
        rows = [{**c, "document_id": doc_id, "embedding": "[" + ",".join(f"{x:.6f}" for x in c["embedding"]) + "]"}
                for c in chunks]
        for start in range(0, len(rows), 50):
            await self._req("POST", "/docustruct_chunks", json=rows[start : start + 50])

    async def get_chunks(self, doc_id: str) -> list[dict[str, Any]]:
        return await self._req("GET", "/docustruct_chunks", params={
            "select": "id,chunk_index,page_number,section,content", "document_id": f"eq.{doc_id}",
            "order": "chunk_index.asc"})

    async def search(self, doc_id: str, vector: list[float], k: int) -> list[dict[str, Any]]:
        return await self._req("POST", "/rpc/match_docustruct_chunks", json={
            "query_embedding": "[" + ",".join(f"{x:.6f}" for x in vector) + "]",
            "p_document_id": doc_id, "match_count": k})


def store_from_env() -> Store:
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    if url and key:
        return SupabaseStore(url, key)
    return MemoryStore()
