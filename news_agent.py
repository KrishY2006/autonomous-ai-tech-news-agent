"""
Autonomous AI & Tech News Agent
--------------------------------
A Python agent that fetches, filters, and summarizes AI and tech news
from RSS feeds and delivers them via Slack.

Phase 2: RSS News Fetcher
- Collects articles from multiple technology RSS feeds
- Collects articles from Google News RSS (AI & Technology topics)
- Normalizes article data into a consistent format
- Filters articles to only include those published within the last 24 hours
- Handles feed failures gracefully

Phase 3: Local JSON Memory System
- Tracks processed article URLs and recent titles in agent_memory.json
- Prevents reprocessing of already-seen articles

Phase 4: Article Content Extraction
- Downloads a webpage given its URL
- Strips non-content HTML elements (scripts, nav, ads, etc.)
- Extracts and normalizes clean, readable article text
- Returns a truncated string suitable for LLM processing

Phase 5: OpenRouter AI Integration
- Sends extracted article content to OpenRouter LLM API
- Classifies articles as AI or Technology related
- Generates concise two-sentence summaries
- Compares against recent titles to avoid duplicate coverage
- Returns IGNORE for irrelevant or duplicate articles

Phase 6: Slack Webhook Integration
- Sends analyzed articles to a Slack channel via Incoming Webhook
- Formats messages with article metadata and AI-generated summary
- Handles missing webhook URL, network errors, and Slack API errors

Phase 7: Continuous Scheduler
- Runs the agent in an infinite loop without external task schedulers
- Executes at a configurable interval (CHECK_INTERVAL_HOURS)
- Handles Ctrl+C gracefully for clean shutdown
- Catches per-run exceptions to keep the agent alive
"""

import feedparser
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv

load_dotenv()

# -------------------------------------------------------------------------
# Configuration
# -------------------------------------------------------------------------

# Memory file path — resolved relative to this script so it works
# regardless of the current working directory.
MEMORY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "agent_memory.json")

# RSS feed sources: each entry maps a display name to its feed URL.
RSS_FEEDS = [
    {
        "name": "BBC Tech",
        "url": "https://feeds.bbci.co.uk/news/technology/rss.xml",
    },
    {
        "name": "CNN Tech",
        "url": "http://rss.cnn.com/rss/edition_technology.rss",
    },
    {
        "name": "TechCrunch",
        "url": "https://techcrunch.com/feed/",
    },
    {
        "name": "The Verge",
        "url": "https://www.theverge.com/rss/index.xml",
    },
    {
        "name": "Wired Science & Tech",
        "url": "https://www.wired.com/feed/rss",
    },
]

# Google News RSS feeds — topics curated for AI and Technology coverage.
GOOGLE_NEWS_FEEDS = [
    {
        "name": "Google News - AI",
        "url": "https://news.google.com/rss/search?q=artificial+intelligence+OR+AI+OR+machine+learning&hl=en-US&gl=US&ceid=US:en",
    },
    {
        "name": "Google News - Technology",
        "url": "https://news.google.com/rss/topics/CAAqJggKIiBDQkFTRWdvSUwyMHZNRGRqTVhZU0FnTndDb1F1QUFQBUE?hl=en-US&gl=US&ceid=US:en",
    },
]

# OpenRouter API settings
OPENROUTER_API_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_MODEL = "tencent/hy3:free"
OPENROUTER_MAX_TOKENS = 256

# Maximum number of new articles to process per run (Phase 8)
MAX_NEW_ARTICLES_PER_RUN = 5

# Scheduling: how long to wait between consecutive runs (in hours).
CHECK_INTERVAL_HOURS = 1

# -------------------------------------------------------------------------
# Memory System (Phase 3)
# -------------------------------------------------------------------------


def load_memory():
    """
    Load the memory dictionary from agent_memory.json.

    Returns a dict with "processed_urls" and "recent_titles" keys,
    both guaranteed to be lists. Falls back to an empty structure
    if the file is missing, unreadable, or contains invalid JSON.
    """
    default_memory = {
        "processed_urls": [],
        "recent_titles": [],
    }

    try:
        with open(MEMORY_FILE, "r", encoding="utf-8") as f:
            memory = json.load(f)

        if not isinstance(memory.get("processed_urls"), list):
            memory["processed_urls"] = default_memory["processed_urls"]
        if not isinstance(memory.get("recent_titles"), list):
            memory["recent_titles"] = default_memory["recent_titles"]

        return memory

    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return default_memory


def save_memory(memory):
    """
    Save the memory dictionary to agent_memory.json.

    Writes formatted JSON with 2-space indentation. Errors are
    caught and reported without crashing.
    """
    try:
        with open(MEMORY_FILE, "w", encoding="utf-8") as f:
            json.dump(memory, f, indent=2, ensure_ascii=False)
        print(f"[MEMORY] Memory saved successfully to {MEMORY_FILE}")
    except OSError as e:
        print(f"[WARNING] Could not save memory file: {e}")


def is_url_processed(url, memory):
    """Check whether a URL has already been processed."""
    return url in memory.get("processed_urls", [])


def add_processed_url(url, memory):
    """Add a URL to the processed_urls list if not already present."""
    if url not in memory.get("processed_urls", []):
        memory["processed_urls"].append(url)


def add_recent_title(title, memory):
    """
    Add a title to recent_titles, keeping only the latest 20.
    """
    recent = memory.get("recent_titles", [])
    recent.append(title)
    memory["recent_titles"] = recent[-20:]


# -------------------------------------------------------------------------
# Date Parsing & Filtering Helpers
# -------------------------------------------------------------------------


def parse_published_date(date_or_struct):
    """
    Parse a date into a timezone-aware datetime.

    Accepts:
      - A datetime object (returned as-is, made timezone-aware if needed)
      - A time.struct_time (from feedparser's published_parsed)
      - A date string in ISO 8601 or RFC 2822 format

    Returns a timezone-aware datetime, or None if parsing fails.
    """
    if date_or_struct is None:
        return None

    # Already a datetime
    if isinstance(date_or_struct, datetime):
        if date_or_struct.tzinfo is None:
            return date_or_struct.replace(tzinfo=timezone.utc)
        return date_or_struct

    # time.struct_time from feedparser's published_parsed
    if hasattr(date_or_struct, "tm_year"):
        try:
            return datetime(*date_or_struct[:6], tzinfo=timezone.utc)
        except Exception:
            return None

    if not isinstance(date_or_struct, str) or not date_or_struct.strip():
        return None

    date_string = date_or_struct.strip()

    # Try ISO 8601 first
    try:
        dt = datetime.fromisoformat(date_string)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (ValueError, TypeError):
        pass

    # Try RFC 2822 (the format Google News RSS uses, e.g. "Mon, 06 Jul 2026 07:00:00 GMT")
    try:
        return parsedate_to_datetime(date_string)
    except (ValueError, TypeError):
        pass

    return None


def is_within_last_24_hours(date_string):
    """
    Return True if the given date string represents a point in time
    within the last 24 hours from now (UTC).
    """
    parsed = parse_published_date(date_string)
    if parsed is None:
        return False

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=24)

    return parsed >= cutoff


# -------------------------------------------------------------------------
# Article Content Extraction (Phase 4)
# -------------------------------------------------------------------------


def extract_article_content(url):
    """
    Download a webpage and extract clean, readable article text.

    Fetches the HTML, strips non-essential elements (scripts, styles,
    navigation), and returns meaningful article text truncated to
    ~4000 characters for LLM processing.

    Returns the extracted text as a string, or None on failure.
    """

    # Download the webpage with a realistic User-Agent to avoid blocks
    try:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            )
        }
        response = requests.get(url, headers=headers, timeout=15)
        response.raise_for_status()

    except requests.RequestException as e:
        print(f"[ERROR] Failed to download article: {url}")
        print(f"  Reason: {e}")
        return None

    # Parse the HTML
    try:
        soup = BeautifulSoup(response.text, "html.parser")
    except Exception as e:
        print(f"[ERROR] Failed to parse HTML from: {url}")
        print(f"  Reason: {e}")
        return None

    # Strip non-content elements
    tags_to_remove = [
        "script", "style", "nav", "header",
        "footer", "aside", "noscript",
    ]
    for tag_name in tags_to_remove:
        for element in soup.find_all(tag_name):
            element.decompose()

    # Find the main article container (try semantic tags first, fall back to body)
    article_body = (
        soup.find("article")
        or soup.find("main")
        or soup.find("div", {"class": "article-body"})
        or soup.find("div", {"class": "post-content"})
        or soup.find("div", {"id": "content"})
        or soup.body
    )

    if article_body is None:
        print(f"[ERROR] Could not find any content on page: {url}")
        return None

    raw_text = article_body.get_text(separator="\n")

    # Normalize whitespace: strip each line, drop empty lines
    lines = [line.strip() for line in raw_text.split("\n")]
    lines = [line for line in lines if line]

    # Filter out short fragments (nav crumbs, timestamps, etc.)
    meaningful_lines = [line for line in lines if len(line) >= 30]

    article_text = "\n\n".join(meaningful_lines)

    # Truncate to fit typical LLM context limits
    max_length = 4000
    if len(article_text) > max_length:
        article_text = article_text[:max_length]

    if not article_text.strip():
        print(f"[WARNING] Extracted text is empty for: {url}")
        return None

    return article_text


# -------------------------------------------------------------------------
# OpenRouter AI Integration (Phase 5)
# -------------------------------------------------------------------------


def parse_llm_response(response_text):
    """
    Parse raw LLM response text into a structured dictionary.

    Expected LLM output formats:
    - "IGNORE" — article is irrelevant or a duplicate
    - "Category: AI\\nSummary:\\n..." — AI-related article
    - "Category: TECH\\nSummary:\\n..." — Technology-related article

    Returns:
        dict: {"action": "ignore"} or {"action": "analyze", "category": str, "summary": str}
        None: if the response cannot be parsed
    """
    if not response_text or not response_text.strip():
        return None

    cleaned = response_text.strip()

    # Handle "IGNORE" (plain, quoted, or code-fenced)
    if cleaned.upper() == "IGNORE":
        return {"action": "ignore"}
    if re.match(r'^["\']?IGNORE["\']?$', cleaned, re.IGNORECASE):
        return {"action": "ignore"}

    # Extract Category + Summary block
    pattern = r'Category:\s*(AI|TECH)\s+Summary:\s*(.+)'
    match = re.search(pattern, cleaned, re.IGNORECASE | re.DOTALL)

    if match:
        category = match.group(1).upper()
        summary = match.group(2).strip()
        summary = re.sub(r'["\'`]+$', '', summary).strip()

        if summary:
            return {
                "action": "analyze",
                "category": category,
                "summary": summary,
            }

    print(f"[WARNING] Could not parse LLM response: {cleaned[:100]}...")
    return None


def analyze_article_with_llm(article, recent_titles=None):
    """
    Send an article to OpenRouter's LLM API for classification and summarization.

    The LLM determines if the article is AI/Tech, avoids duplicate coverage
    by comparing against recent_titles, and returns a two-sentence summary.

    Returns the parsed response dict, or None on failure.
    """

    api_key = os.getenv("OPENROUTER_API_KEY")

    if not api_key:
        print("[ERROR] OPENROUTER_API_KEY environment variable is not set.")
        print("  Please set it before running the agent:")
        print("  Windows PowerShell:  $env:OPENROUTER_API_KEY='your-key-here'")
        print("  Windows CMD:         set OPENROUTER_API_KEY=your-key-here")
        print("  Linux/Mac:           export OPENROUTER_API_KEY='your-key-here'")
        return None

    # Build recent titles context block for deduplication
    recent_titles_block = ""
    if recent_titles:
        numbered_titles = [
            f"  {i+1}. {title}"
            for i, title in enumerate(recent_titles[:20])
        ]
        recent_titles_block = (
            "\n\nRecent article titles we have already covered:\n"
            + "\n".join(numbered_titles)
            + "\n\nIf this article is very similar to any of the above, "
              "respond with IGNORE."
        )

    system_prompt = """You are an expert AI and Technology news analyst.
Your job is to classify news articles and write concise summaries.

RULES:
1. Read the article content carefully.
2. Determine if the article is primarily about:
   - Artificial Intelligence (AI), machine learning, LLMs, neural networks, etc.
   - Technology (hardware, software, gadgets, cybersecurity, space tech, etc.)
3. Compare against the list of recently covered titles. If the article
   covers essentially the same story as a recent title, respond with IGNORE.
4. If the article is relevant, provide exactly TWO summary sentences.

RESPONSE FORMAT — respond with EXACTLY one of these (nothing else):

If the article is irrelevant or a duplicate:
IGNORE

If the article is AI-related:
Category: AI
Summary:
<exactly two concise sentences summarizing the article>

If the article is Technology-related (but not AI):
Category: TECH
Summary:
<exactly two concise sentences summarizing the article>"""

    user_prompt = f"""Please analyze the following article:

SOURCE: {article.get('source', 'Unknown')}
TITLE: {article.get('title', 'No title')}
URL: {article.get('url', 'No URL')}
PUBLISHED: {article.get('published', 'Unknown date')}

ARTICLE CONTENT:
{article.get('content', 'No content available')}
{recent_titles_block}

Respond with EXACTLY one of:
IGNORE
or
Category: AI
Summary:
...
or
Category: TECH
Summary:
..."""

    payload = {
        "model": OPENROUTER_MODEL,
        "max_tokens": OPENROUTER_MAX_TOKENS,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/ai-tect-news-agent",
        "X-Title": "AI Tech News Agent",
    }

    # Send request to OpenRouter
    try:
        print(f"[LLM] Sending article to OpenRouter ({OPENROUTER_MODEL})...")
        print(f"  Title: {article.get('title', 'Unknown')}")

        response = requests.post(
            OPENROUTER_API_URL,
            json=payload,
            headers=headers,
            timeout=60,
        )
        response.raise_for_status()

    except requests.exceptions.ConnectionError:
        print("[ERROR] Could not connect to OpenRouter API.")
        print("  Please check your internet connection.")
        return None

    except requests.exceptions.Timeout:
        print("[ERROR] OpenRouter API request timed out (60s).")
        print("  The model may be overloaded. Try again later.")
        return None

    except requests.exceptions.HTTPError as e:
        status = response.status_code
        print(f"[ERROR] OpenRouter API returned HTTP {status}: {e}")

        try:
            error_body = response.json()
            error_msg = error_body.get("error", {}).get("message", "")
            if error_msg:
                print(f"  API Error Message: {error_msg}")
        except (json.JSONDecodeError, KeyError):
            pass

        if status == 401:
            print("  Your API key may be invalid or expired.")
        elif status == 429:
            print("  Rate limit exceeded. Wait a moment and try again.")
        elif status == 402:
            print("  Insufficient credits on your OpenRouter account.")

        return None

    except requests.exceptions.RequestException as e:
        print(f"[ERROR] OpenRouter API request failed: {e}")
        return None

    # Parse the JSON response
    try:
        response_data = response.json()
    except json.JSONDecodeError:
        print("[ERROR] Could not parse OpenRouter response as JSON.")
        print(f"  Raw response (first 200 chars): {response.text[:200]}")
        return None

    # Extract the LLM's text output from the response structure
    try:
        content = response_data["choices"][0]["message"]["content"]

        if not content or not isinstance(content, str):
            print("[ERROR] LLM returned empty or invalid content.")
            print(f"  Response data: {json.dumps(response_data, indent=2)[:300]}")
            return None

    except (KeyError, IndexError, TypeError):
        print("[ERROR] Unexpected response structure from OpenRouter.")
        print(f"  Response data: {json.dumps(response_data, indent=2)[:300]}")
        return None

    parsed_result = parse_llm_response(content)

    if parsed_result is None:
        print("[WARNING] Failed to parse LLM response into valid format.")
        print(f"  Raw content: {content[:200]}")

    return parsed_result


# -------------------------------------------------------------------------
# RSS Feed Fetcher
# -------------------------------------------------------------------------


def _normalize_article(entry, source_name):
    """
    Normalize a feedparser entry into the canonical article dict.

    Returns a dict with keys: source, title, url, published.
    For Google News entries, the article URL is extracted from the
    <source> tag or falls back to the entry link (Google redirect URL).
    """
    url = entry.get("link", entry.get("id", ""))

    # Google News RSS wraps the real publisher URL inside a <source> tag.
    # feedparser exposes this as entry.source.url when present.
    source_url = None
    if hasattr(entry, "source") and hasattr(entry.source, "url"):
        source_url = entry.source.url

    # Prefer the real publisher URL over the Google redirect link.
    if source_url and "news.google.com" in url:
        url = source_url

    # Prefer the already-parsed struct_time from feedparser over the raw string,
    # since it's guaranteed to be parseable. Fall back to the raw string.
    published = entry.get("published_parsed") or entry.get("updated_parsed")
    if published is None:
        published = entry.get("published", entry.get("updated", ""))

    return {
        "source": source_name,
        "title": entry.get("title", "No title available"),
        "url": url,
        "published": published,
    }


def fetch_rss_articles(feed_list, source_type_label):
    """
    Fetch and parse articles from a list of RSS feed configs.

    Args:
        feed_list: list of dicts, each with "name" and "url" keys.
        source_type_label: human-readable label for logging (e.g. "RSS" or "Google News").

    Returns a tuple: (articles, raw_count, filtered_count, skipped_no_date)
        - articles: list of normalized article dicts (within last 24h)
        - raw_count: total entries fetched before filtering
        - filtered_count: entries remaining after 24h filter
        - skipped_no_date: entries skipped because they lacked a parseable date
    """
    all_articles = []
    raw_count = 0
    skipped_no_date = 0
    debug_printed = 0

    for feed_config in feed_list:
        source_name = feed_config["name"]
        feed_url = feed_config["url"]

        try:
            parsed_feed = feedparser.parse(feed_url)

            if not parsed_feed.entries:
                print(
                    f"[WARNING] No entries found for {source_type_label} source: "
                    f"{source_name} (URL: {feed_url})"
                )
                continue

            for entry in parsed_feed.entries:
                raw_count += 1
                article = _normalize_article(entry, source_name)

                # Debug: print published date for first few Google News entries
                if source_type_label == "Google News" and debug_printed < 3:
                    parsed_dt = parse_published_date(article["published"])
                    within = is_within_last_24_hours(article["published"]) if parsed_dt else False
                    print(
                        f"  [DEBUG] published={repr(article['published'])} "
                        f"-> parsed={parsed_dt} within_24h={within}"
                    )
                    debug_printed += 1

                # Skip articles without a valid published date
                if not article["published"] or not is_within_last_24_hours(article["published"]):
                    skipped_no_date += 1
                    continue

                all_articles.append(article)

            print(
                f"[OK] Fetched {len(parsed_feed.entries)} entries "
                f"from {source_type_label}: {source_name}"
            )

        except Exception as e:
            print(
                f"[ERROR] Failed to fetch {source_type_label} feed from "
                f"{source_name}: {e}"
            )

    filtered_count = len(all_articles)
    return all_articles, raw_count, filtered_count, skipped_no_date


# -------------------------------------------------------------------------
# Slack Webhook Integration (Phase 6)
# -------------------------------------------------------------------------


def send_to_slack(article, analysis):
    """
    Send an analyzed article to a Slack channel via Incoming Webhook.

    Args:
        article (dict): Must contain "title", "source", "url".
        analysis (dict): Must contain "category", "summary".

    Returns True on success, False on failure.
    """
    webhook_url = os.getenv("SLACK_WEBHOOK_URL")

    if not webhook_url:
        print("[ERROR] SLACK_WEBHOOK_URL environment variable is not set.")
        print("  Please set it in your .env file:")
        print("  SLACK_WEBHOOK_URL=https://hooks.slack.com/services/...")
        return False

    category = analysis.get("category", "Unknown")
    title = article.get("title", "No title")
    source = article.get("source", "Unknown source")
    summary = analysis.get("summary", "No summary available.")
    url = article.get("url", "No URL")

    slack_message = (
        "🤖 *AI & Tech News*\n\n"
        f"*Category:*\n{category}\n\n"
        f"*Title:*\n{title}\n\n"
        f"*Source:*\n{source}\n\n"
        f"*Summary:*\n{summary}\n\n"
        f"*Read More:*\n{url}"
    )

    payload = {
        "text": slack_message,
    }

    try:
        print(f"[SLACK] Sending message to Slack...")
        print(f"  Title: {title}")

        response = requests.post(
            webhook_url,
            json=payload,
            timeout=15,
        )
        response.raise_for_status()

    except requests.exceptions.ConnectionError:
        print("[ERROR] Could not connect to Slack webhook URL.")
        print("  Please check your internet connection.")
        return False

    except requests.exceptions.Timeout:
        print("[ERROR] Slack webhook request timed out (15s).")
        return False

    except requests.exceptions.HTTPError as e:
        status = response.status_code
        print(f"[ERROR] Slack returned HTTP {status}: {e}")
        print(f"  Response: {response.text[:200]}")

        if status == 400:
            print("  The message payload may be malformed.")
        elif status == 403:
            print("  The webhook URL may be invalid or revoked.")
        elif status == 404:
            print("  Webhook URL not found. Check the URL is correct.")

        return False

    except requests.exceptions.RequestException as e:
        print(f"[ERROR] Slack webhook request failed: {e}")
        return False

    if response.text.strip() == "ok":
        print("[SLACK] Message sent successfully.")
        return True
    else:
        print(f"[WARNING] Unexpected Slack response: {response.text[:200]}")
        return True


# -------------------------------------------------------------------------
# Main Workflow (Phase 7)
# -------------------------------------------------------------------------


def run_once():
    """
    Single execution of the end-to-end workflow: fetch RSS articles,
    deduplicate via memory, extract content, analyze with LLM,
    send to Slack, update memory.
    """
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    if hasattr(sys.stderr, 'reconfigure'):
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')

    start_time = time.time()

    # Statistics counters
    rss_articles_found = 0
    google_news_articles_found = 0
    total_articles_after_filter = 0
    rss_raw_count = 0
    rss_filtered_count = 0
    rss_skipped_no_date = 0
    google_news_raw_count = 0
    google_news_filtered_count = 0
    google_news_skipped_no_date = 0
    new_articles_processed = 0
    duplicates_skipped = 0
    extraction_failures = 0
    llm_failures = 0
    ignored_by_ai = 0
    slack_posts_sent = 0
    memory_entries_added = 0

    print("=" * 60)
    print("Autonomous AI & Tech News Agent")
    print("=" * 60)
    print()

    # Load existing memory
    memory = load_memory()
    print(f"[MEMORY] Loaded memory from: {MEMORY_FILE}")
    print(f"  Previously processed URLs : {len(memory.get('processed_urls', []))}")
    print(f"  Recent titles tracked     : {len(memory.get('recent_titles', []))}")
    print()

    # Fetch articles from existing RSS feeds (last 24 hours only)
    print("[RSS] Fetching articles from existing feeds...")
    rss_articles, rss_raw_count, rss_filtered_count, rss_skipped_no_date = fetch_rss_articles(
        RSS_FEEDS, "RSS"
    )
    rss_articles_found = len(rss_articles)
    print()

    # Fetch articles from Google News RSS feeds (last 24 hours only)
    print("[GOOGLE NEWS] Fetching articles from Google News feeds...")
    google_articles, google_news_raw_count, google_news_filtered_count, google_news_skipped_no_date = fetch_rss_articles(
        GOOGLE_NEWS_FEEDS, "Google News"
    )
    google_news_articles_found = len(google_articles)
    print()

    # Combine all articles and deduplicate by URL
    seen_urls = set()
    articles = []
    for article in rss_articles + google_articles:
        url = article.get("url")
        if url and url not in seen_urls:
            seen_urls.add(url)
            articles.append(article)

    total_articles_after_filter = len(articles)

    # Print source breakdown
    print("-" * 60)
    print("ARTICLE SOURCE BREAKDOWN (24-hour window)")
    print("-" * 60)
    print(f"  Existing RSS feeds:")
    print(f"    Raw entries fetched  : {rss_raw_count}")
    print(f"    Articles within 24h  : {rss_filtered_count}")
    print(f"    Skipped (no date/old): {rss_skipped_no_date}")
    print(f"  Google News RSS:")
    print(f"    Raw entries fetched  : {google_news_raw_count}")
    print(f"    Articles within 24h  : {google_news_filtered_count}")
    print(f"    Skipped (no date/old): {google_news_skipped_no_date}")
    print(f"  After deduplication:")
    print(f"    Total unique articles: {total_articles_after_filter}")
    print("-" * 60)
    print()

    # Process each article
    for index, article in enumerate(articles, start=1):
        url = article.get("url")
        title = article.get("title", "No title available")

        # Skip duplicate URLs already in memory
        if is_url_processed(url, memory):
            duplicates_skipped += 1
            continue

        # Enforce per-run limit on new articles
        if new_articles_processed >= MAX_NEW_ARTICLES_PER_RUN:
            print("Maximum new article limit reached.")
            break

        new_articles_processed += 1

        # Extract full article text
        article_text = extract_article_content(url)

        if not article_text:
            extraction_failures += 1
            print("[WARNING] Extraction failed, skipping article.")
            continue

        full_article = {
            "source": article.get("source", "Unknown"),
            "title": title,
            "url": url,
            "published": article.get("published", ""),
            "content": article_text,
        }

        # Analyze with LLM
        parsed_result = analyze_article_with_llm(
            full_article,
            recent_titles=memory.get("recent_titles", []),
        )

        if parsed_result is None:
            llm_failures += 1
            print("[WARNING] LLM analysis failed. Skipping this article for retry in next run.")
            continue

        # Handle LLM response
        if parsed_result.get("action") == "ignore":
            ignored_by_ai += 1
            add_processed_url(url, memory)
            add_recent_title(title, memory)
            save_memory(memory)
            memory_entries_added += 1

        elif parsed_result.get("action") == "analyze":
            category = parsed_result.get("category", "").upper()
            if category in ("AI", "TECH"):
                slack_success = send_to_slack(article, parsed_result)
                if slack_success:
                    slack_posts_sent += 1

                add_processed_url(url, memory)
                add_recent_title(title, memory)
                save_memory(memory)
                memory_entries_added += 1
            else:
                print(f"[WARNING] Unknown category parsed: {category}. Skipping memory write.")
        else:
            print(f"[WARNING] Unknown action parsed: {parsed_result.get('action')}. Skipping memory write.")

    execution_time = time.time() - start_time

    print()
    print("=" * 60)
    print("RUN SUMMARY")
    print("=" * 60)
    print()
    print(f"Existing RSS Articles Found:   {rss_articles_found}")
    print(f"Google News Articles Found:     {google_news_articles_found}")
    print(f"Total After Filtering:          {total_articles_after_filter}")
    print(f"New Articles Processed:         {new_articles_processed}")
    print(f"Duplicates Skipped:             {duplicates_skipped}")
    print(f"Extraction Failures:            {extraction_failures}")
    print(f"LLM Failures:                   {llm_failures}")
    print(f"Ignored by AI:                  {ignored_by_ai}")
    print(f"Slack Posts Sent:               {slack_posts_sent}")
    print(f"Memory Entries Added:           {memory_entries_added}")
    print(f"Execution Time:                 {execution_time:.2f} seconds")
    print()
    print("=" * 60)


# -------------------------------------------------------------------------
# Scheduler (continuous loop)
# -------------------------------------------------------------------------

def main():
    """
    Entry point that runs the agent continuously.

    Executes run_once() in a loop, sleeping CHECK_INTERVAL_HOURS between
    runs. Handles Ctrl+C gracefully and catches per-run exceptions so
    the agent never terminates unexpectedly.
    """
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    if hasattr(sys.stderr, 'reconfigure'):
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')

    run_number = 0

    print("=" * 60)
    print("Autonomous AI & Tech News Agent — Scheduler Started")
    print(f"Check interval: every {CHECK_INTERVAL_HOURS} hour(s)")
    print("Press Ctrl+C to stop.")
    print("=" * 60)
    print()

    try:
        while True:
            run_number += 1

            print()
            print("=" * 60)
            print(f"RUN #{run_number}")
            print("=" * 60)
            print()

            try:
                run_once()
            except Exception as e:
                print(f"[ERROR] Run #{run_number} failed with exception: {e}")
                print("  The agent will continue after the scheduled wait.")

            print()
            print(f"Waiting {CHECK_INTERVAL_HOURS} hour(s) before the next execution...")
            print()

            time.sleep(CHECK_INTERVAL_HOURS * 3600)

    except KeyboardInterrupt:
        print()
        print("News Agent stopped by user.")
        print()


if __name__ == "__main__":
    main()
