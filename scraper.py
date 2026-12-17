"""Fetch Help Center articles from the Zendesk API and convert them to clean Markdown."""
from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass

import requests
from bs4 import BeautifulSoup
from markdownify import markdownify

log = logging.getLogger(__name__)

BASE_URL = "https://support.optisigns.com"
VIDEO_HOSTS = ("youtube.com", "youtu.be", "vimeo.com", "wistia", "loom.com")
NOISE_TAGS = ["script", "style", "noscript", "nav", "header", "footer", "form", "button", "svg"]


@dataclass
class Article:
    id: int
    title: str
    url: str
    slug: str
    updated_at: str
    markdown: str

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.markdown.encode("utf-8")).hexdigest()

    @property
    def filename(self) -> str:
        return f"{self.slug}.md"


def fetch_raw_articles(locale: str = "en-us", limit: int | None = None,
                       session: requests.Session | None = None) -> list[dict]:
    """Page through /api/v2/help_center/{locale}/articles.json (public, no auth)."""
    http = session or requests.Session()
    url = f"{BASE_URL}/api/v2/help_center/{locale}/articles.json?per_page=100&sort_by=position"
    articles: list[dict] = []
    while url:
        resp = http.get(url, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        for a in data.get("articles", []):
            if a.get("draft") or not a.get("body"):
                continue
            articles.append(a)
            if limit and len(articles) >= limit:
                return articles
        url = data.get("next_page")
    return articles


def slugify(html_url: str) -> str:
    # ".../articles/58353855836307-How-to-Use-Trash" -> "58353855836307-how-to-use-trash"
    tail = html_url.rstrip("/").rsplit("/", 1)[-1]
    return re.sub(r"[^a-z0-9-]+", "-", tail.lower()).strip("-")


def _replace_embeds(soup: BeautifulSoup) -> None:
    """Iframes can't live in Markdown: turn video embeds into links, drop the rest."""
    for iframe in soup.find_all("iframe"):
        src = (iframe.get("src") or "").strip()
        if src.startswith("//"):
            src = "https:" + src
        if any(h in src for h in VIDEO_HOSTS):
            p = soup.new_tag("p")
            a = soup.new_tag("a", href=src)
            a.string = "Embedded video"
            p.append(a)
            iframe.replace_with(p)
        else:
            iframe.decompose()


def _callouts_to_blockquotes(soup: BeautifulSoup) -> None:
    """Zendesk renders NOTE/IMPORTANT boxes as one-column tables; make them blockquotes."""
    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        if rows and all(len(r.find_all(["td", "th"])) == 1 for r in rows):
            quote = soup.new_tag("blockquote")
            for r in rows:
                cell = r.find(["td", "th"])
                p = soup.new_tag("p")
                p.extend(list(cell.contents))
                quote.append(p)
            table.replace_with(quote)


def html_to_markdown(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all(NOISE_TAGS):
        tag.decompose()
    _replace_embeds(soup)
    _callouts_to_blockquotes(soup)
    md = markdownify(str(soup), heading_style="ATX", bullets="-", code_language="")
    md = md.replace("\xa0", " ").replace("\u200b", "")
    md = re.sub(r"[ \t]+\n", "\n", md)          # trailing spaces
    md = re.sub(r"\n{3,}", "\n\n", md)          # runs of blank lines
    return md.strip()


def to_article(raw: dict) -> Article:
    body_md = html_to_markdown(raw["body"])
    title = raw["title"].strip()
    url = raw["html_url"]
    # URL at the top AND bottom so the first and last chunk of long articles both carry it
    markdown = f"# {title}\n\nArticle URL: {url}\n\n{body_md}\n\nArticle URL: {url}\n"
    return Article(id=raw["id"], title=title, url=url, slug=slugify(url),
                   updated_at=raw.get("updated_at", ""), markdown=markdown)


def scrape(limit: int | None = None, locale: str = "en-us") -> list[Article]:
    raws = fetch_raw_articles(locale=locale, limit=limit)
    log.info("Fetched %d articles from Zendesk", len(raws))
    return [to_article(r) for r in raws]
