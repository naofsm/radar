import feedparser
import urllib.parse
import requests
from datetime import datetime, timezone
import json

# 1. Primary Chinese tech RSS feeds (prefer local journalism over translation hubs)
CHINESE_FEEDS = [
    {"name": "36Kr", "url": "https://36kr.com/feed"},
    {"name": "ITHome", "url": "https://www.ithome.com/rss/"},
]

# Layer 1: Blacklist phrases indicating translated Western news
WESTERN_SOURCE_BLACKLIST = [
    "techcrunch", "reuters", "bloomberg", "the verge", "engadget",
    "cnbc", "wall street journal", "wsj", "financial times", "路透社",
    "彭博社", "据外媒", "外媒报道", "silicon valley"
]

def is_translated_western_news(title: str, summary: str) -> bool:
    """Layer 1: Drop articles that explicitly cite Western media."""
    text = f"{title} {summary}".lower()
    return any(term in text for term in WESTERN_SOURCE_BLACKLIST)

def check_western_coverage(english_query: str) -> int:
    """Layer 2: Cross-check Google News RSS (English) for hits in the last 48h."""
    encoded = urllib.parse.quote(f"{english_query} when:2d")
    rss_url = f"https://news.google.com/rss/search?q={encoded}&hl=en-US&gl=US&ceid=US:en"
    feed = feedparser.parse(rss_url)
    return len(feed.entries)

def translate_and_extract_entities(cn_title: str, cn_summary: str) -> dict:
    """
    Placeholder: Call Gemini Flash / DeepSeek API here to:
    1. Translate title & write a concise English summary
    2. Extract 2-4 key entities for the English cross-check query
    """
    # Example structure returned by your LLM call:
    return {
        "title_en": cn_title,
        "summary_en": cn_summary,
        "search_query_en": "",  # e.g., "TCL V-Drama VMagic"
        "category": "AI"
    }

def run_radar():
    exclusives = []
    now_str = datetime.now(timezone.utc).strftime("%H:%M UTC")

    for source in CHINESE_FEEDS:
        feed = feedparser.parse(source["url"])
        for entry in feed.entries[:15]:
            title = entry.get("title", "")
            summary = entry.get("summary", "")

            if is_translated_western_news(title, summary):
                continue

            # Replace with your actual LLM translation/entity extraction
            parsed = translate_and_extract_entities(title, summary)
            if not parsed["search_query_en"]:
                continue

            # Layer 2 & 3: Keep only if 0 Western mentions in the last 48 hours
            western_hits = check_western_coverage(parsed["search_query_en"])
            if western_hits == 0:
                exclusives.append({
                    "title": parsed["title_en"],
                    "summary": parsed["summary_en"],
                    "category": parsed["category"],
                    "source_name": source["name"],
                    "source_url": entry.get("link", ""),
                    "western_mentions": western_hits,
                    "verified_at": now_str,
                })

    with open("exclusives.json", "w", encoding="utf-8") as f:
        json.dump(exclusives, f, ensure_ascii=False, indent=2)

    print(f"Saved {len(exclusives)} verified Chinese exclusives at {now_str}.")

if __name__ == "__main__":
    run_radar()
