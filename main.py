"""Daily job: scrape support articles -> Markdown -> upload delta to the vector store."""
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


def save_markdown(articles, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for a in articles:
        (out_dir / a.filename).write_text(a.markdown, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=int(os.getenv("ARTICLE_LIMIT", "0")) or None,
                        help="max articles to scrape (default: all)")
    parser.add_argument("--out", default=os.getenv("ARTICLES_DIR", "articles"))
    parser.add_argument("--scrape-only", action="store_true", help="write Markdown, skip upload")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    started = datetime.now(timezone.utc)
    articles = scrape(limit=args.limit)
    save_markdown(articles, Path(args.out))
    log.info("Wrote %d Markdown files to %s/", len(articles), args.out)

    summary = {"started_at": started.isoformat(), "scraped": len(articles)}
    if not args.scrape_only:
        from openai import OpenAI
        from uploader import VectorStoreSync

        api_key = os.getenv("OPENAI_API_KEY") or os.getenv("API_KEY")
        if not api_key:
            log.error("Set OPENAI_API_KEY (or API_KEY)")
            return 1
        sync = VectorStoreSync.get_or_create(OpenAI(api_key=api_key),
                                             os.getenv("VECTOR_STORE_ID"), "optibot-docs")
        summary.update(sync.sync(articles), vector_store_id=sync.vs_id)

    summary["finished_at"] = datetime.now(timezone.utc).isoformat()
    log.info("RUN SUMMARY %s", json.dumps(summary))
    Path("last_run.json").write_text(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
