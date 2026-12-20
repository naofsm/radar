import json
import os
import urllib.parse
from datetime import datetime, timezone
from typing import Literal

import feedparser
import requests
from google import genai
from pydantic import BaseModel, Field

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
}

CHINESE_FEEDS = [
    {"name": "ITHome", "url": "https://www.ithome.com/rss/"},
    {"name": "36Kr", "url": "https://36kr.com/feed"},
]

# Layer 1: Drop articles that explicitly cite Western media in RSS metadata
WESTERN_SOURCE_BLACKLIST = [
    "techcrunch",
    "reuters",
    "bloomberg",
    "the verge",
    "engadget",
    "cnbc",
    "wall street journal",
    "wsj",
    "financial times",
    "silicon valley",
    "路透社",
    "彭博社",
    "据外媒",
    "外媒报道",
]

MAX_ITEMS_PER_FEED = 10
# Set to "true" in GitHub Actions env if you want to inspect items even when western_mentions > 0
KEEP_UNVERIFIED_DEBUG = os.getenv("KEEP_UNVERIFIED_DEBUG", "false").lower() == "true"


class ParsedArticle(BaseModel):
    is_chinese_origin: bool = Field(
        description=(
            "True ONLY if the news originates from a Chinese company, researcher, "
            "or regulator. False if it is translated Western news."
        )
    )
    title_en: str = Field(description="Punchy, editorial English headline.")
    summary_en: str = Field(description="Concise 2-sentence English summary.")
    search_query_en: str = Field(
        description=(
            "2 to 4 unique English keywords/entities to cross-check Google News "
            "(e.g., 'TCL V-Drama VMagic')."
        )
    )
    category: Literal[
        "AI",
        "EVs & Robotics",
        "Semiconductors",
        "Telecom",
        "Entertainment Tech",
        "Other",
    ]


def get_genai_client() -> genai.Client | None:
    """Initialize Gemini client from GEMINI_API_KEY (or GOOGLE_API_KEY)."""
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        print("[WARN] GEMINI_API_KEY not set; skipping LLM translation/extraction.")
        return None
    return genai.Client(api_key=api_key)


def fetch_feed(url: str):
    """Fetch RSS using requests with browser User-Agent to avoid 403 blocks."""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        print(f"  [HTTP {resp.status_code}] {url} ({len(resp.content)} bytes)")
        resp.raise_for_status()
        return feedparser.parse(resp.content)
    except Exception as e:
        print(f"  [ERROR] Could not fetch {url}: {e}")
        return None


def is_translated_western_news(title: str, summary: str) -> bool:
    """Layer 1: Drop articles that explicitly cite Western media."""
    text = f"{title} {summary}".lower()
    return any(term in text for term in WESTERN_SOURCE_BLACKLIST)


def translate_and_extract_entities(
    client: genai.Client, cn_title: str, cn_summary: str
) -> ParsedArticle | None:
    """Layer 1.5
    
