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
    """Layer 1.5: Translate, classify, verify origin, and extract search query."""
    prompt = f"""
Analyze this Chinese tech news item:
Title: {cn_title}
Summary: {cn_summary}

Determine if it is genuinely Chinese-origin news (not translated Western news).
Then translate it to clean editorial English, pick the best category, and extract
2-4 specific English keywords we can use to check if Western media have covered it yet.
"""
    try:
        interaction = client.interactions.create(
            model="gemini-3.5-flash-lite",
            input=prompt,
            response_format={
                "type": "text",
                "mime_type": "application/json",
                "schema": ParsedArticle.model_json_schema(),
            },
        )
        return ParsedArticle.model_validate_json(interaction.output_text)
    except Exception as e:
        print(f"  [LLM ERROR] {e}")
        return None


def check_western_coverage(english_query: str) -> int:
    """Layer 2: Cross-check Google News RSS (English) for hits in the last 48h."""
    query = english_query.strip()
    if not query:
        return 0
    encoded = urllib.parse.quote(f"{query} when:2d")
    rss_url = (
        f"https://news.google.com/rss/search?q={encoded}&hl=en-US&gl=US&ceid=US:en"
    )
    try:
        resp = requests.get(rss_url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        feed = feedparser.parse(resp.content)
        return len(feed.entries)
    except Exception as e:
        print(f"  [WARN] Western check failed for '{query}': {e}")
        # Fail open only if lookup errored; adjust if you prefer strict drop
        return 0


def run_radar():
    exclusives = []
    now_dt = datetime.now(timezone.utc)
    now_str = now_dt.strftime("%H:%M UTC")
    verified_iso = now_dt.isoformat()

    client = get_genai_client()

    for source in CHINESE_FEEDS:
        print(f"\nScanning {source['name']}...")
        feed = fetch_feed(source["url"])
        if not feed or not feed.entries:
            print(f"  -> 0 entries parsed from {source['name']}")
            continue

        entries = feed.entries[:MAX_ITEMS_PER_FEED]
        print(f"  -> Found {len(feed.entries)} entries. Checking first {len(entries)}...")

        for entry in entries:
            title = entry.get("title", "").strip()
            summary = entry.get("summary", "").strip()
            link = entry.get("link", "").strip()

            if not title:
                continue

            if is_translated_western_news(title, summary):
                print(f"  [SKIP - Blacklist] {title}")
                continue

            if client is None:
                exclusives.append({
                    "title": title,
                    "summary": summary[:220],
                    "category": "Other",
                    "search_query_en": "",
                    "source_name": source["name"],
                    "source_url": link,
                    "western_mentions": None,
                    "verified_at": now_str,
                    "verified_at_iso": verified_iso,
                })
                continue

            parsed = translate_and_extract_entities(client, title, summary)
            if not parsed:
                continue

            if not parsed.is_chinese_origin:
                print(f"  [SKIP - Western Origin] {parsed.title_en}")
                continue

            western_hits = check_western_coverage(parsed.search_query_en)
            if western_hits > 0 and not KEEP_UNVERIFIED_DEBUG:
                print(
                    f"  [SKIP - {western_hits} Western hits] "
                    f"'{parsed.search_query_en}' | {parsed.title_en}"
                )
                continue

            print(
                f"  [OK] {parsed.category} | Western hits: {western_hits} | "
                f"Query: '{parsed.search_query_en}' | {parsed.title_en}"
            )

            exclusives.append({
                "title": parsed.title_en,
                "summary": parsed.summary_en,
                "category": parsed.category,
                "search_query_en": parsed.search_query_en,
                "source_name": source["name"],
                "source_url": link,
                "western_mentions": western_hits,
                "verified_at": now_str,
                "verified_at_iso": verified_iso,
            })

    with open("exclusives.json", "w", encoding="utf-8") as f:
        json.dump(exclusives, f, ensure_ascii=False, indent=2)

    print(f"\nDone! Saved {len(exclusives)} items to exclusives.json at {now_str}.")


if __name__ == "__main__":
    run_radar()
    
