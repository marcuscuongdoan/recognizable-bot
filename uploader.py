"""Provider-independent delta sync: decide what to upload, then let a store do it.

Each store keeps {article_id, content_hash} as metadata on every document, so the
daily job needs no database or volume: the knowledge base itself is the state.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Protocol

from scraper import Article

log = logging.getLogger(__name__)

# Help Center articles are short and split into H2/H3 steps, so ~500-token chunks keep
# one sub-topic per chunk; the overlap keeps steps that straddle a boundary together.
# Same values for both providers so results are comparable.
MAX_CHUNK_TOKENS = 512
CHUNK_OVERLAP_TOKENS = 128


def count_tokens(text: str) -> int:
    try:
        import tiktoken
        return len(tiktoken.get_encoding("o200k_base").encode(text))
    except Exception:  # tiktoken missing or offline: ~4 chars per token
        return math.ceil(len(text) / 4)


def estimate_chunks(text: str) -> int:
    """Same sliding window as the chunker (neither API reports chunk counts)."""
    n = count_tokens(text)
    if n <= MAX_CHUNK_TOKENS:
        return 1
    step = MAX_CHUNK_TOKENS - CHUNK_OVERLAP_TOKENS
    return 1 + math.ceil((n - MAX_CHUNK_TOKENS) / step)


def metadata_for(a: Article) -> dict[str, str]:
    return {"article_id": str(a.id), "content_hash": a.content_hash,
            "url": a.url, "updated_at": a.updated_at}


class KnowledgeStore(Protocol):
    store_id: str

    def remote_index(self) -> dict[str, dict]:
        """article_id -> {"ref": <provider doc id>, "content_hash": str}"""

    def upload_many(self, articles: list[Article]) -> None: ...

    def remove(self, ref: str) -> None: ...


@dataclass
class Plan:
    added: list[Article] = field(default_factory=list)
    updated: list[tuple[Article, str]] = field(default_factory=list)  # (article, old ref)
    skipped: list[Article] = field(default_factory=list)


def plan_delta(articles: list[Article], remote: dict[str, dict]) -> Plan:
    plan = Plan()
    for a in articles:
        existing = remote.get(str(a.id))
        if existing is None:
            plan.added.append(a)
        elif existing["content_hash"] != a.content_hash:
            plan.updated.append((a, existing["ref"]))
        else:
            plan.skipped.append(a)
    return plan


def sync(store: KnowledgeStore, articles: list[Article]) -> dict:
    plan = plan_delta(articles, store.remote_index())
    log.info("delta: %d new, %d changed, %d unchanged",
             len(plan.added), len(plan.updated), len(plan.skipped))
    to_upload = plan.added + [a for a, _ in plan.updated]
    store.upload_many(to_upload)        # upload first so no article is ever missing
    for a, old_ref in plan.updated:
        store.remove(old_ref)
        log.info("updated  %s", a.filename)
    return {"added": len(plan.added), "updated": len(plan.updated),
            "skipped": len(plan.skipped), "files_embedded": len(to_upload),
            "chunks_embedded": sum(estimate_chunks(a.markdown) for a in to_upload)}
