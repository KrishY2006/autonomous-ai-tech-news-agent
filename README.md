# Autonomous AI & Tech News Agent

A Python-based autonomous agent that continuously fetches, filters, summarizes, and delivers curated AI and technology news from multiple RSS feeds directly to your Slack workspace.

---

## Project Overview

Keeping up with the fast-moving world of AI and technology news is overwhelming. Dozens of sources publish hundreds of articles every day, and most of them are either duplicates, irrelevant, or too verbose to read in full. This project solves that problem by acting as an autonomous news curator that runs on autopilot.

The agent pulls articles from five major tech RSS feeds, extracts their full content, and sends each one to an LLM powered by OpenRouter for intelligent classification and summarization. The AI determines whether each article is genuinely about AI or technology, filters out duplicates and irrelevant stories, and produces a clean two-sentence summary. Curated articles are then delivered to a designated Slack channel in a formatted notification — no manual reading required.

The entire workflow runs as a single command, making it easy to automate with Windows Task Scheduler. A local JSON memory system ensures the agent never processes the same article twice, and a per-run article limit keeps execution times and API costs predictable.

---

## Features

- Fetches AI and tech news from multiple RSS feeds (BBC Tech, CNN Tech, TechCrunch, The Verge, Wired)
- Extracts full article content from web pages using BeautifulSoup
- Uses OpenRouter LLM for intelligent filtering and summarization
- Classifies articles into **AI** or **TECH** categories
- Ignores duplicate or irrelevant articles automatically
- Sends formatted notifications to Slack via Incoming Webhooks
- Stores processed articles in local JSON memory to prevent reprocessing
- Can be automated using Windows Task Scheduler or any cron-compatible tool
- Graceful error handling at every stage (network, API, parsing)
- Detailed run summary with processing statistics

---

## Project Architecture

```
RSS Feeds (BBC, CNN, TechCrunch, The Verge, Wired)
    │
    ▼
Fetch Articles
    │
    ▼
Duplicate Check (agent_memory.json)
    │
    ▼
Article Content Extraction (BeautifulSoup)
    │
    ▼
OpenRouter LLM Analysis
    │
    ├── IGNORE  →  (skip, update memory)
    │
    └── AI / TECH
            │
            ▼
    Slack Notification
            │
            ▼
    Memory Update (agent_memory.json)
```

---

## Tech Stack

| Component | Technology |
|---|---|
| Language | Python 3.10+ |
| HTTP Requests | Requests |
| RSS Parsing | Feedparser |
| HTML Parsing | BeautifulSoup4 |
| LLM Integration | OpenRouter API |
| Notifications | Slack Incoming Webhooks |
| Environment Config | python-dotenv |
| Scheduling | Windows Task Scheduler |

---

## Folder Structure

```
ai-tect-news-agent/
├── news_agent.py          # Main agent script — contains all logic
├── agent_memory.json      # Local memory store (processed URLs and titles)
├── requirements.txt       # Python dependencies
├── .env                   # Environment variables (API keys) — not tracked
├── .env.example           # Template for environment variables
├── .gitignore             # Git ignore rules
├── RunNewsAgent.vbs       # VBScript wrapper for running via Task Scheduler
└── README.md              # Project documentation
```

| File | Description |
|---|---|
| `news_agent.py` | Core agent script containing RSS fetching, content extraction, LLM analysis, Slack integration, and memory management. |
| `agent_memory.json` | JSON file that stores URLs of all processed articles and a rolling list of recent titles for deduplication. |
| `requirements.txt` | Lists all Python packages needed: requests, feedparser, beautifulsoup4, python-dotenv. |
| `.env` | Stores your secret API keys. Excluded from version control via `.gitignore`. |
| `.env.example` | Template showing which environment variables to configure. |
| `.gitignore` | Prevents `.env` and other sensitive files from being committed. |
| `RunNewsAgent.vbs` | VBScript launcher that sets the correct working directory and runs the agent silently — used by Windows Task Scheduler. |
| `README.md` | This documentation file. |

---

## Installation

### Prerequisites

- Python 3.10 or higher
- An [OpenRouter](https://openrouter.ai/) API key
- A [Slack Incoming Webhook](https://api.slack.com/messaging/webhooks) URL

### Steps

1. **Clone the repository**

   ```bash
   git clone https://github.com/your-username/ai-tect-news-agent.git
   cd ai-tect-news-agent
   ```

2. **Create a virtual environment**

   ```bash
   python -m venv venv
   ```

   Activate it:

   ```bash
   # Windows
   venv\Scripts\activate

   # Linux / macOS
   source venv/bin/activate
   ```

3. **Install dependencies**

   ```bash
   pip install -r requirements.txt
   ```

4. **Configure environment variables**

   Copy the example file and add your keys:

   ```bash
   copy .env.example .env
   ```

   Open `.env` and fill in your values:

   ```
   OPENROUTER_API_KEY=your-openrouter-api-key
   SLACK_WEBHOOK_URL=https://hooks.slack.com/services/YOUR/WEBHOOK/URL
   ```

5. **Run the agent**

   ```bash
   python news_agent.py
   ```

---

## Environment Variables

| Variable | Description | Required |
|---|---|---|
| `OPENROUTER_API_KEY` | Your API key from [OpenRouter](https://openrouter.ai/keys). Used to authenticate LLM requests for article classification and summarization. | Yes |
| `SLACK_WEBHOOK_URL` | The Incoming Webhook URL for your Slack channel. Messages are posted here whenever a relevant article is found. | Yes |

> **Note:** Never commit your `.env` file or expose your API keys. The `.gitignore` is configured to exclude `.env` from version control.

---

## How It Works

1. **RSS Fetching** — The agent connects to five configured RSS feeds (BBC Tech, CNN Tech, TechCrunch, The Verge, Wired) and collects all available article entries. Each entry is normalized into a consistent format containing the source name, title, URL, and published date.

2. **Duplicate Check** — Before processing, each article URL is checked against `agent_memory.json`. If the URL has already been processed in a previous run, it is skipped immediately.

3. **Content Extraction** — For new articles, the agent downloads the full web page and uses BeautifulSoup to strip non-content elements (scripts, navigation, ads, footers). The cleaned text is truncated to approximately 4,000 characters to fit within LLM context limits.

4. **AI Analysis** — The extracted content is sent to OpenRouter's LLM with a system prompt that instructs the model to classify the article as **AI**, **TECH**, or **IGNORE**. The model also generates a concise two-sentence summary for relevant articles and compares against recent titles to avoid covering the same story twice.

5. **Slack Notification** — Articles classified as AI or TECH are formatted into a structured Slack message containing the category, title, source, summary, and a link to the original article. This message is posted to the configured Slack channel via Incoming Webhook.

6. **Memory Update** — After each article is processed (whether sent to Slack or ignored), its URL and title are added to the local memory file. This ensures the agent never reprocesses the same article in future runs.

7. **Run Summary** — At the end of each execution, the agent prints a summary showing total articles found, new articles processed, duplicates skipped, extraction failures, LLM failures, articles ignored by AI, Slack posts sent, and total execution time.

---

## Future Improvements

- **Database storage** — Replace the JSON memory file with SQLite or PostgreSQL for better scalability and query capabilities
- **Multiple Slack channels** — Route AI and TECH articles to separate channels based on category
- **Email notifications** — Add email digest support via SMTP for teams that prefer email over Slack
- **Discord integration** — Send notifications to Discord channels using webhooks
- **Better duplicate detection** — Use semantic similarity (embeddings) instead of exact URL matching to catch reworded versions of the same story
- **Web dashboard** — Build a lightweight web interface to view processed articles, search history, and monitor agent runs
- **Docker deployment** — Containerize the agent for easy deployment on any platform with scheduled execution via cron
- **Configurable feeds** — Allow users to add or remove RSS feeds through a configuration file without editing code
- **Article scoring** — Assign relevance scores to articles and only notify on the highest-quality stories
- **Multi-language support** — Add support for fetching and summarizing articles in languages other than English

---

## Screenshots

### Terminal Output

<!-- Replace with actual screenshot -->
```
============================================================
Autonomous AI & Tech News Agent
============================================================

[MEMORY] Loaded memory from: C:\...\agent_memory.json
  Previously processed URLs : 86
  Recent titles tracked     : 20

[RSS] Fetching articles from feeds...
[OK] Fetched 10 articles from BBC Tech
[OK] Fetched 10 articles from CNN Tech
[OK] Fetched 10 articles from TechCrunch
[OK] Fetched 10 articles from The Verge
[OK] Fetched 10 articles from Wired Science & Tech

------------------------------------------------------------
Total articles fetched: 50
------------------------------------------------------------

[LLM] Sending article to OpenRouter (openrouter/free)...
  Title: Anthropic starts localizing Claude pricing for India
[SLACK] Sending message to Slack...
  Title: Anthropic starts localizing Claude pricing for India
[SLACK] Message sent successfully.

============================================================
RUN SUMMARY
============================================================

RSS Articles Found:     50
New Articles Processed:  5
Duplicates Skipped:      45
Extraction Failures:     0
LLM Failures:            0
Ignored by AI:           2
Slack Posts Sent:        3
Memory Entries Added:    5
Execution Time:          34.21 seconds

============================================================
```

### Slack Notification

<!-- Replace with actual screenshot -->
```
🤖 AI & Tech News

Category:
AI

Title:
Anthropic starts localizing Claude pricing for India, its biggest market after the US

Source:
TechCrunch

Summary:
Anthropic is rolling out localized pricing for Claude in India to make its AI assistant more accessible in its second-largest market by user base. The move signals intensifying competition among AI companies to capture growth in emerging markets.

Read More:
https://techcrunch.com/2026/07/13/anthropic-starts-localizing-claude-pricing-for-its-biggest-market-after-the-us/
```

---

## License

This project is licensed under the [MIT License](https://opensource.org/licenses/MIT).

```
MIT License

Copyright (c) 2026

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
