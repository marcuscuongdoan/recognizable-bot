# recognizable-bot

Scrapes the OptiSigns Help Center, turns each article into clean Markdown and keeps an
OpenAI Vector Store in sync, so the support assistant can answer from it with citations.

## Setup
```bash
cp .env.sample .env          # fill in OPENAI_API_KEY; leave VECTOR_STORE_ID empty the first time
pip install -r requirements.txt
```

## Run locally
```bash
python main.py --scrape-only --limit 40   # Markdown only -> articles/<id>-<slug>.md
python main.py                            # scrape everything + upload the delta
python ask.py "How do I add a YouTube video?"
pytest -q                                 # unit tests (converter + delta logic)
```
The first full run creates a vector store and logs its id. Put it in `VECTOR_STORE_ID`
so later runs update the same store.

Docker (runs once and exits 0):
```bash
docker build -t optibot-sync .
docker run -e API_KEY=sk-... -e VECTOR_STORE_ID=vs_... optibot-sync main.py
```

## How it works
- **Scrape:** the public Zendesk API (`/api/v2/help_center/en-us/articles.json`) instead of
  HTML pages, so there is no nav, header or ads to strip. Drafts are skipped.
- **Clean:** BeautifulSoup removes scripts, styles, forms and buttons. Video iframes become
  links and other iframes are dropped. `markdownify` keeps headings (ATX), lists, code blocks
  and relative links. Each file starts with `# Title` and `Article URL: …`, so every chunk
  can be traced back to its article.
- **Chunking:** static, 600 tokens with 150 overlap. Help articles are short and split into
  H2/H3 steps. Smaller chunks keep one sub-topic per chunk, and the overlap keeps steps that
  straddle a boundary. The API doesn't report chunk counts, so the log estimates them with
  the same window.
- **Delta:** each file in the vector store carries `article_id` and `content_hash`
  (SHA-256 of the Markdown) as attributes. On each run, new articles are uploaded, changed
  ones are re-uploaded and their old file is deleted, and unchanged ones are skipped. State
  lives in the store, so the job needs no database or volume.
- Each run logs `added / updated / skipped / files_embedded / chunks_embedded` and writes
  `last_run.json`.

## Daily job
`.github/workflows/daily.yml` builds the Docker image and runs it once a day (02:17 UTC). The
log and `last_run.json` are kept as run artifacts.
Daily job logs: <!-- TODO: link to the Actions run -->

## Assistant
Created in the OpenAI Playground with the required system prompt and `file_search` on this
vector store.

![Assistant answering "How do I add a YouTube video?"](docs/screenshot.png)
