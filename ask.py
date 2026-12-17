"""CLI sanity check: ask OptiBot a question against the vector store (Responses API + file_search)."""
import os
import sys

from dotenv import load_dotenv
from openai import OpenAI

SYSTEM_PROMPT = """You are OptiBot, the customer-support bot for OptiSigns.com.
• Tone: helpful, factual, concise.
• Only answer using the uploaded docs.
• Max 5 bullet points; else link to the doc.
• Cite up to 3 "Article URL:" lines per reply."""

if __name__ == "__main__":
    load_dotenv()
    question = " ".join(sys.argv[1:]) or "How do I add a YouTube video?"
    client = OpenAI(api_key=os.getenv("OPENAI_API_KEY") or os.getenv("API_KEY"))
    resp = client.responses.create(
        model=os.getenv("MODEL", "gpt-4.1-mini"),
        instructions=SYSTEM_PROMPT,
        input=question,
        tools=[{"type": "file_search", "vector_store_ids": [os.environ["VECTOR_STORE_ID"]]}],
    )
    print(resp.output_text)
