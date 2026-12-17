"""OpenAI Vector Store backend."""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed

from openai import OpenAI

from scraper import Article
from uploader import CHUNK_OVERLAP_TOKENS, MAX_CHUNK_TOKENS, metadata_for

log = logging.getLogger(__name__)

CHUNKING_STRATEGY = {
    "type": "static",
    "static": {"max_chunk_size_tokens": MAX_CHUNK_TOKENS,
               "chunk_overlap_tokens": CHUNK_OVERLAP_TOKENS},
}


class OpenAIStore:
    def __init__(self, api_key: str, store_id: str | None, name: str = "optibot-docs",
                 workers: int = 8):
        self.client = OpenAI(api_key=api_key)
        self.workers = workers
        if not store_id:
            store_id = self.client.vector_stores.create(name=name).id
            log.info("Created vector store %s — set VECTOR_STORE_ID=%s", store_id, store_id)
        self.store_id = store_id

    def remote_index(self) -> dict[str, dict]:
        index: dict[str, dict] = {}
        for f in self.client.vector_stores.files.list(vector_store_id=self.store_id, limit=100):
            attrs = f.attributes or {}
            if "article_id" in attrs and f.status == "completed":
                index[str(attrs["article_id"])] = {"ref": f.id,
                                                   "content_hash": attrs.get("content_hash", "")}
        return index

    def _upload_raw(self, a: Article) -> str:
        return self.client.files.create(file=(a.filename, a.markdown.encode("utf-8")),
                                        purpose="assistants").id

    def upload_many(self, articles: list[Article]) -> None:
        """Upload files in parallel, then attach them all in ONE file batch (one poll)."""
        if not articles:
            return
        file_ids: dict[int, str] = {}
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            futures = {pool.submit(self._upload_raw, a): a for a in articles}
            for i, fut in enumerate(as_completed(futures), 1):
                file_ids[futures[fut].id] = fut.result()
                if i % 25 == 0 or i == len(articles):
                    log.info("uploaded %d/%d files", i, len(articles))
        batch = self.client.vector_stores.file_batches.create(
            vector_store_id=self.store_id,
            files=[{"file_id": file_ids[a.id], "attributes": metadata_for(a),
                    "chunking_strategy": CHUNKING_STRATEGY} for a in articles],
        )
        log.info("embedding batch %s (%d files)...", batch.id, len(articles))
        batch = self.client.vector_stores.file_batches.poll(
            batch.id, vector_store_id=self.store_id, poll_interval_ms=5000)
        c = batch.file_counts
        log.info("batch %s: completed=%d failed=%d", batch.status, c.completed, c.failed)
        if c.failed:
            raise RuntimeError(f"{c.failed} files failed to embed (batch {batch.id})")

    def remove(self, ref: str) -> None:
        self.client.vector_stores.files.delete(ref, vector_store_id=self.store_id)
        self.client.files.delete(ref)
