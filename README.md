# recognizable-bot

Scrapes the OptiSigns Help Center, turns each article into clean Markdown and keeps a
knowledge base in sync (**OpenAI Vector Store** or **Gemini File Search**, chosen with
`PROVIDER`), so the support assistant can answer from it with citations.

## Setup
```bash
cp .env.sample .env    # PROVIDER=openai|gemini + that provider's API key; leave the store id empty
python3.12 -m venv .venv && source .venv/bin/activate   # Python 3.10+ (google-genai needs it)
pip install -r requirements.txt
```

## Run locally
```bash
python main.py --scrape-only --limit 40   # Markdown only -> articles/<id>-<slug>.md
python main.py                            # scrape everything + upload the delta
python main.py --provider gemini          # override PROVIDER for one run
python ask.py "How do I add a YouTube video?"
pytest -q                                 # unit tests (converter + delta logic)
```
The first full run creates a store and logs its id. Put it in `VECTOR_STORE_ID` (OpenAI)
or `GEMINI_STORE` (Gemini) so later runs update the same store.

Docker (runs once and exits 0):
```bash
docker build -t optibot-sync .
docker run -e API_KEY=sk-... -e VECTOR_STORE_ID=vs_... optibot-sync main.py
docker run -e PROVIDER=gemini -e API_KEY=AIza... -e GEMINI_STORE=fileSearchStores/... optibot-sync main.py
```

## How it works
- **Scrape:** the public Zendesk API (`/api/v2/help_center/en-us/articles.json`) instead of
  HTML pages, so there is no nav, header or ads to strip. Drafts are skipped.
- **Clean:** BeautifulSoup removes scripts, styles, forms and buttons. Video iframes become
  links and other iframes are dropped. `markdownify` keeps headings (ATX), lists, code blocks
  and relative links. One-column NOTE/IMPORTANT tables become blockquotes. Each file starts
  with `# Title` and `Article URL: …` and repeats the URL at the end, so long articles have
  the URL in their first and last chunk.
- **Chunking:** 512 tokens with 128 overlap, the same for both providers (OpenAI `static`,
  Gemini `white_space_config`). Help articles are short and split into H2/H3 steps. Smaller
  chunks keep one sub-topic per chunk, and the overlap keeps steps that straddle a boundary.
  Neither API reports chunk counts, so the log estimates them with the same window.
- **Providers:** `uploader.py` holds the delta logic. `openai_store.py` uploads in parallel
  and attaches everything in one file batch; `gemini_store.py` uploads straight into a File
  Search store. Both implement the same 3 methods, so adding a provider is one file.
- **Delta:** each document carries `article_id` and `content_hash` (SHA-256 of the
  Markdown) as metadata. On each run, new articles are uploaded, changed
  ones are re-uploaded and their old file is deleted, and unchanged ones are skipped. State
  lives in the store, so the job needs no database or volume.
- Each run logs `added / updated / skipped / files_embedded / chunks_embedded` and writes
  `last_run.json`.

## Daily job
`.github/workflows/daily.yml` builds the Docker image and runs it once a day (02:17 UTC) with
keys from repository secrets (`PROVIDER` is a repository variable). The log and
`last_run.json` are kept as run artifacts.
Daily job logs: <!-- TODO: link to the Actions run -->

## Assistant
Created in the OpenAI Playground (or Google AI Studio) with the required system prompt and
file search on the synced store. `ask.py` asks the same question from the command line.

![Assistant answering "How do I add a YouTube video?"](docs/screenshot.png)
