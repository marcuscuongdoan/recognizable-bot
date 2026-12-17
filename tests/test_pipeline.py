import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scraper import html_to_markdown, slugify, to_article  # noqa: E402
from uploader import estimate_chunks, plan_delta, sync  # noqa: E402

HTML = """
<h2>Add a YouTube video</h2>
<script>track()</script>
<p>Go to <a href="/hc/en-us/articles/123-Apps">Apps</a>&nbsp;and pick <strong>YouTube</strong>.</p>
<pre><code>https://youtu.be/abc</code></pre>
<iframe src="//www.youtube.com/embed/xyz"></iframe>
<iframe src="https://ads.example.com/banner"></iframe>
<ul><li>One</li><li>Two</li></ul>
"""


def test_markdown_keeps_structure_and_drops_noise():
    md = html_to_markdown(HTML)
    assert "## Add a YouTube video" in md
    assert "[Apps](/hc/en-us/articles/123-Apps)" in md      # relative link preserved
    assert "```" in md and "https://youtu.be/abc" in md     # code block preserved
    assert "[Embedded video](https://www.youtube.com/embed/xyz)" in md
    assert "track()" not in md and "ads.example.com" not in md
    assert "- One" in md and "\xa0" not in md


def test_slug_and_article_header():
    raw = {"id": 1, "title": " Trash ", "body": "<p>x</p>", "updated_at": "t",
           "html_url": "https://support.optisigns.com/hc/en-us/articles/1-How-to-Use-Trash"}
    a = to_article(raw)
    assert slugify(raw["html_url"]) == "1-how-to-use-trash"
    assert a.markdown.startswith("# Trash\n\nArticle URL: https://")


def _article(i, body):
    return to_article({"id": i, "title": "t", "body": body, "updated_at": "",
                       "html_url": f"https://x/hc/en-us/articles/{i}-t"})


def test_plan_delta():
    a, b, c = _article(1, "<p>a</p>"), _article(2, "<p>b</p>"), _article(3, "<p>c</p>")
    remote = {"2": {"ref": "f2", "content_hash": b.content_hash},
              "3": {"ref": "f3", "content_hash": "old"}}
    plan = plan_delta([a, b, c], remote)
    assert [x.id for x in plan.added] == [1]
    assert [x.id for x in plan.skipped] == [2]
    assert [(x.id, fid) for x, fid in plan.updated] == [(3, "f3")]


def test_estimate_chunks():
    assert estimate_chunks("short") == 1
    assert estimate_chunks("word " * 2000) > 1


def test_one_column_table_becomes_blockquote():
    md = html_to_markdown("<table><tr><td><strong>NOTE</strong></td></tr>"
                          "<tr><td>Files in Trash count toward storage.</td></tr></table>"
                          "<table><tr><td>a</td><td>b</td></tr></table>")
    assert "> **NOTE**" in md and "> Files in Trash" in md
    assert "| a | b |" in md                                  # real tables stay tables


class FakeStore:
    store_id = "fake"

    def __init__(self, remote):
        self.remote, self.uploaded, self.removed = remote, [], []

    def remote_index(self):
        return self.remote

    def upload_many(self, articles):
        self.uploaded += [a.id for a in articles]

    def remove(self, ref):
        self.removed.append(ref)


def test_sync_uploads_only_delta_and_replaces_changed():
    a, b, c = _article(1, "<p>a</p>"), _article(2, "<p>b</p>"), _article(3, "<p>c2</p>")
    store = FakeStore({"2": {"ref": "f2", "content_hash": b.content_hash},
                       "3": {"ref": "f3", "content_hash": "old"}})
    result = sync(store, [a, b, c])
    assert store.uploaded == [1, 3] and store.removed == ["f3"]
    assert (result["added"], result["updated"], result["skipped"]) == (1, 1, 1)


def test_gemini_remote_index_reads_custom_metadata():
    from types import SimpleNamespace as NS
    from gemini_store import GeminiStore

    doc = NS(name="fileSearchStores/s/documents/d1", state="STATE_ACTIVE",
             custom_metadata=[NS(key="article_id", string_value="7"),
                              NS(key="content_hash", string_value="h")])
    store = GeminiStore.__new__(GeminiStore)
    store.store_id = "fileSearchStores/s"
    store.client = NS(file_search_stores=NS(documents=NS(list=lambda **kw: [doc])))
    assert store.remote_index() == {"7": {"ref": doc.name, "content_hash": "h"}}
