"""Sync Markdown articles into an OpenAI Vector Store, uploading only the delta.

State lives in the vector store itself: every file carries attributes
{article_id, content_hash}, so the daily job needs no database or volume.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field

import tiktoken
from openai import OpenAI

from scraper import Article

log = logging.getLogger(__name__)

# Help Center articles are short and split into H2/H3 sections, so smaller chunks
# keep one sub-topic per chunk; the overlap keeps steps that straddle a boundary.
MAX_CHUNK_TOKENS = 600
CHUNK_OVERLAP_TOKENS = 150
CHUNKING_STRATEGY = {
    "type": "static",
    "static": {"max_chunk_size_tokens": MAX_CHUNK_TOKENS,
               "chunk_overlap_tokens": CHUNK_OVERLAP_TOKENS},
}

def count_tokens(text: str) -> int:
    try:
        return len(tiktoken.get_encoding("o200k_base").encode(text))
    except Exception:  # encoding file not downloadable (offline): ~4 chars per token
        return math.ceil(len(text) / 4)


def estimate_chunks(text: str) -> int:
    """Same sliding window as the static strategy (the API doesn't report chunk counts)."""
    n = count_tokens(text)
    if n <= MAX_CHUNK_TOKENS:
        return 1
    step = MAX_CHUNK_TOKENS - CHUNK_OVERLAP_TOKENS
    return 1 + math.ceil((n - MAX_CHUNK_TOKENS) / step)


@dataclass
class Plan:
    added: list[Article] = field(default_factory=list)
    updated: list[tuple[Article, str]] = field(default_factory=list)  # (article, old file_id)
    skipped: list[Article] = field(default_factory=list)


def plan_delta(articles: list[Article], remote: dict[str, dict]) -> Plan:
    """remote: article_id -> {"file_id", "content_hash"} currently in the store."""
    plan = Plan()
    for a in articles:
        existing = remote.get(str(a.id))
        if existing is None:
            plan.added.append(a)
        elif existing["content_hash"] != a.content_hash:
            plan.updated.append((a, existing["file_id"]))
        else:
            plan.skipped.append(a)
    return plan


class VectorStoreSync:
    def __init__(self, client: OpenAI, vector_store_id: str):
        self.client = client
        self.vs_id = vector_store_id

    @classmethod
    def get_or_create(cls, client: OpenAI, vector_store_id: str | None, name: str):
        if not vector_store_id:
            vs = client.vector_stores.create(name=name)
            log.info("Created vector store %s — set VECTOR_STORE_ID=%s", vs.id, vs.id)
            vector_store_id = vs.id
        return cls(client, vector_store_id)

    def remote_index(self) -> dict[str, dict]:
        index: dict[str, dict] = {}
        for f in self.client.vector_stores.files.list(vector_store_id=self.vs_id, limit=100):
            attrs = f.attributes or {}
            if "article_id" in attrs:
                index[str(attrs["article_id"])] = {"file_id": f.id,
                                                   "content_hash": attrs.get("content_hash", "")}
        return index

    def upload(self, a: Article) -> int:
        file = self.client.files.create(file=(a.filename, a.markdown.encode("utf-8")),
                                        purpose="assistants")
        self.client.vector_stores.files.create(
            vector_store_id=self.vs_id,
            file_id=file.id,
            attributes={"article_id": str(a.id), "content_hash": a.content_hash,
                        "url": a.url, "updated_at": a.updated_at},
            chunking_strategy=CHUNKING_STRATEGY,
        )
        result = self.client.vector_stores.files.poll(file.id, vector_store_id=self.vs_id)
        if result.status != "completed":
            raise RuntimeError(f"Embedding failed for {a.filename}: {result.last_error}")
        return estimate_chunks(a.markdown)

    def remove(self, file_id: str) -> None:
        self.client.vector_stores.files.delete(file_id, vector_store_id=self.vs_id)
        self.client.files.delete(file_id)

    def sync(self, articles: list[Article]) -> dict:
        plan = plan_delta(articles, self.remote_index())
        chunks = 0
        for a in plan.added:
            chunks += self.upload(a)
            log.info("added    %s", a.filename)
        for a, old_id in plan.updated:
            chunks += self.upload(a)      # upload first so the doc is never missing
            self.remove(old_id)
            log.info("updated  %s", a.filename)
        return {"added": len(plan.added), "updated": len(plan.updated),
                "skipped": len(plan.skipped),
                "files_embedded": len(plan.added) + len(plan.updated),
                "chunks_embedded": chunks}
