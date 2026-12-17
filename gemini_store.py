"""Google Gemini File Search Store backend."""
from __future__ import annotations

import io
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from google import genai

from scraper import Article
from uploader import CHUNK_OVERLAP_TOKENS, MAX_CHUNK_TOKENS, metadata_for

log = logging.getLogger(__name__)

CHUNKING_CONFIG = {"white_space_config": {"max_tokens_per_chunk": MAX_CHUNK_TOKENS,
                                          "max_overlap_tokens": CHUNK_OVERLAP_TOKENS}}


class GeminiStore:
    def __init__(self, api_key: str, store_id: str | None, name: str = "optibot-docs",
                 workers: int = 4, timeout_s: int = 600):
        self.client = genai.Client(api_key=api_key)
        self.workers = workers          # free tier has low rate limits; keep this small
        self.timeout_s = timeout_s
        if not store_id:
            store_id = self.client.file_search_stores.create(config={"display_name": name}).name
            log.info("Created file search store %s — set GEMINI_STORE=%s", store_id, store_id)
        self.store_id = store_id

    def remote_index(self) -> dict[str, dict]:
        index: dict[str, dict] = {}
        docs = self.client.file_search_stores.documents.list(
            parent=self.store_id, config={"page_size": 20})
        for doc in docs:
            meta = {m.key: m.string_value for m in (doc.custom_metadata or [])}
            state = str(doc.state or "")
            if "article_id" in meta and "FAILED" not in state:
                index[meta["article_id"]] = {"ref": doc.name,
                                             "content_hash": meta.get("content_hash", "")}
        return index

    def _upload_one(self, a: Article) -> None:
        op = self.client.file_search_stores.upload_to_file_search_store(
            file_search_store_name=self.store_id,
            file=io.BytesIO(a.markdown.encode("utf-8")),
            config={
                "display_name": a.filename,
                "mime_type": "text/plain",
                "custom_metadata": [{"key": k, "string_value": v}
                                    for k, v in metadata_for(a).items()],
                "chunking_config": CHUNKING_CONFIG,
            },
        )
        deadline = time.monotonic() + self.timeout_s
        while not op.done:
            if time.monotonic() > deadline:
                raise TimeoutError(f"Indexing timed out for {a.filename}")
            time.sleep(3)
            op = self.client.operations.get(op)
        if op.error:
            raise RuntimeError(f"Indexing failed for {a.filename}: {op.error}")

    def upload_many(self, articles: list[Article]) -> None:
        if not articles:
            return
        failed = []
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            futures = {pool.submit(self._upload_one, a): a for a in articles}
            for i, fut in enumerate(as_completed(futures), 1):
                try:
                    fut.result()
                except Exception as e:  # keep going; the next run retries what failed
                    failed.append(futures[fut].filename)
                    log.error("%s", e)
                if i % 25 == 0 or i == len(articles):
                    log.info("indexed %d/%d files", i, len(articles))
        if failed:
            raise RuntimeError(f"{len(failed)} files failed to index: {failed[:5]}...")

    def remove(self, ref: str) -> None:
        self.client.file_search_stores.documents.delete(name=ref, config={"force": True})
