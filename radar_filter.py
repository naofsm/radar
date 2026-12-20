import feedparser
import requests
import json
import urllib.parse
from datetime import datetime, timezone

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
}

CHINESE_FEEDS = [
    {"name": "ITHome", "url": "https://www.ithome.com/rss/"},
    {"name": "36Kr", "url": "https://36kr.com/feed"},
]

WESTERN_SOURCE_BLACKLIST = [
    "techcrunch", "reuters", "bloomberg", "the verge", "engadget",
    "cnbc", "wall street journal", "wsj", "financial times",
    "路透社", "彭博社", "据外媒", "外媒报道"
]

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
    text = f"{title} {summary}".lower()
    return any(term in text for term in WESTERN_SOURCE_BLACKLIST)

def run_radar():
    exclusives = []
    now_str = datetime.now(timezone.utc).strftime("%H:%M UTC")

    for source in CHINESE_FEEDS:
        print(f"\nScanning {source['name']}...")
        feed = fetch_feed(source["url"])
        if not feed or not feed.entries:
            print(f"  -> 0 entries parsed from {source['name']}")
            continue

        print(f"  -> Found {len(feed.entries)} entries. Checking first 10...")
        for entry in feed.entries[:10]:
            title = entry.get("title", "").strip()
            summary = entry.get("summary", "").strip()

            if is_translated_western_news(title, summary):
                print(f"  [SKIP - Blacklist] {title}")
                continue

            # Save directly for testing (replace with LLM translation later)
            exclusives.append({
                "title": title,
                "summary": summary[:220],
                "source_name": source["name"],
                "source_url": entry.get("link", ""),
                "verified_at": now_str,
            })

    with open("exclusives.json", "w", encoding="utf-8") as f:
        json.dump(exclusives, f, ensure_ascii=False, indent=2)

    print(f"\nDone! Saved {len(exclusives)} items to exclusives.json.")

if __name__ == "__main__":
    run_radar()
