"""CLI sanity check: ask OptiBot a question against the synced knowledge base.

    python ask.py "How do I add a YouTube video?"              # PROVIDER from .env
    python ask.py --provider gemini "How do I add a YouTube video?"
"""
import argparse
import os

from dotenv import load_dotenv

SYSTEM_PROMPT = """You are OptiBot, the customer-support bot for OptiSigns.com.
• Tone: helpful, factual, concise.
• Only answer using the uploaded docs.
• Max 5 bullet points; else link to the doc.
• Cite up to 3 "Article URL:" lines per reply."""


def ask_openai(question: str) -> str:
    from openai import OpenAI
    client = OpenAI(api_key=os.getenv("OPENAI_API_KEY") or os.getenv("API_KEY"))
    resp = client.responses.create(
        model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
        instructions=SYSTEM_PROMPT,
        input=question,
        tools=[{"type": "file_search", "vector_store_ids": [os.environ["VECTOR_STORE_ID"]]}],
    )
    return resp.output_text


def ask_gemini(question: str) -> str:
    from google import genai
    from google.genai import types
    client = genai.Client(api_key=os.getenv("GEMINI_API_KEY") or os.getenv("API_KEY"))
    resp = client.models.generate_content(
        model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite"),
        contents=question,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            tools=[types.Tool(file_search=types.FileSearch(
                file_search_store_names=[os.environ["GEMINI_STORE"]]))],
        ),
    )
    text = resp.text or ""
    # Also list the retrieved documents, so citations can be checked against real files
    gm = resp.candidates[0].grounding_metadata if resp.candidates else None
    titles = sorted({c.retrieved_context.title for c in (gm.grounding_chunks or [])
                     if c.retrieved_context and c.retrieved_context.title}) if gm else []
    if titles:
        text += "\n\nRetrieved: " + ", ".join(titles)
    return text


if __name__ == "__main__":
    load_dotenv()
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", choices=["openai", "gemini"],
                        default=os.getenv("PROVIDER", "openai").lower())
    parser.add_argument("question", nargs="*")
    args = parser.parse_args()
    q = " ".join(args.question) or "How do I add a YouTube video?"
    print(ask_openai(q) if args.provider == "openai" else ask_gemini(q))
