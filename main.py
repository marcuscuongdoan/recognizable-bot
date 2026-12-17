"""Daily job: scrape support articles -> Markdown -> upload the delta to OpenAI or Gemini."""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

from scraper import scrape

log = logging.getLogger("main")


def make_store(provider: str):
    """Build the store for a provider. API_KEY works as a generic fallback key."""
    if provider == "openai":
        from openai_store import OpenAIStore
        key = os.getenv("OPENAI_API_KEY") or os.getenv("API_KEY")
        return key and OpenAIStore(key, os.getenv("VECTOR_STORE_ID"))
    if provider == "gemini":
        from gemini_store import GeminiStore
        key = os.getenv("GEMINI_API_KEY") or os.getenv("API_KEY")
        return key and GeminiStore(key, os.getenv("GEMINI_STORE"))
    raise ValueError(f"Unknown provider {provider!r} (use openai or gemini)")


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", choices=["openai", "gemini"],
                        default=os.getenv("PROVIDER", "openai").lower())
    parser.add_argument("--limit", type=int, default=int(os.getenv("ARTICLE_LIMIT", "0")) or None,
                        help="max articles to scrape (default: all)")
    parser.add_argument("--out", default=os.getenv("ARTICLES_DIR", "articles"))
    parser.add_argument("--scrape-only", action="store_true", help="write Markdown, skip upload")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    started = datetime.now(timezone.utc)
    articles = scrape(limit=args.limit)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for a in articles:
        (out / a.filename).write_text(a.markdown, encoding="utf-8")
    log.info("Wrote %d Markdown files to %s/", len(articles), out)

    summary = {"started_at": started.isoformat(), "scraped": len(articles)}
    if not args.scrape_only:
        from uploader import sync

        store = make_store(args.provider)
        if not store:
            log.error("No API key for %s: set %s_API_KEY (or API_KEY)",
                      args.provider, args.provider.upper())
            return 1
        summary.update(provider=args.provider, store_id=store.store_id, **sync(store, articles))

    summary["finished_at"] = datetime.now(timezone.utc).isoformat()
    log.info("RUN SUMMARY %s", json.dumps(summary))
    Path("last_run.json").write_text(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
