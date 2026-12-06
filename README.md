# Dialectic Engine
> **An AI-powered counter-argument engine for the modern web.**
> *Extracts debatable claims from articles, YouTube videos, and Shorts, retrieves live web evidence, and surfaces sourced pushback in real time.*

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.95%2B-green)](https://fastapi.tiangolo.com/)
[![OpenAI](https://img.shields.io/badge/AI-OpenAI%20GPT--4o-orange)](https://openai.com/)
[![Chrome Extension](https://img.shields.io/badge/Chrome-Manifest%20V3-yellow)](dialectic_engine_extension/)
[![License](https://img.shields.io/badge/License-MIT-lightgrey)](LICENSE)

---

## Demo

<video src="https://github.com/user-attachments/assets/6deac345-ce4d-4ae3-a54b-8863cce51f46" controls="controls" style="max-width: 100%;">
</video>

---

## Overview
Dialectic Engine is a **Chrome Extension + FastAPI backend** built to challenge echo chambers. Unlike generic summarizers, it isolates **debatable claims**, classifies them as **factual** or **contested**, searches the live web for opposing evidence, and runs an **independent Judge gate** to filter out weak, off-topic, or outdated rebuttals before anything reaches the UI.

If an article holds up or no credible counter-evidence is found, it shows nothing rather than generating filler.

> [!NOTE]
> Cards are AI-generated from live web search results and include direct source links. Always verify primary sources. See [Evaluation](#evaluation) and [Known Limitations](#known-limitations).

---

## Key Features

- **Multimodal Web & Video Analysis** — Works across articles, blogs, YouTube videos, and **YouTube Shorts** (manual and auto-generated captions).
- **Real-Time NDJSON Streaming** — Summary and per-claim counterpoints stream incrementally to the popup as each async task completes (~10–18s total).
- **Anti-Blocking Client-Side Extraction** — Extracts YouTube transcripts in-browser via same-origin Innertube API (`<text>` + `<timedtext format="3">` `<p>` XML) with DOM panel fallbacks, bypassing datacenter IP blocks.
- **Factual vs. Contested Pipeline (`v6`)** — Distinguishes checkable factual assertions from debatable/evaluative claims, skipping definitions, hyperbole, and truisms.
- **Multi-Stage Source Filtering** — Hard-drops social/aggregator noise and self-referential page URLs, deduplicates links, and priority-ranks `.gov`/`.edu`/major outlets first.
- **Independent Judge Gate** — A separate `gpt-4o` (`temperature=0`) evaluation checks **direction** (`against` vs. `for`/`mixed`), **topic/scope match**, and **18-month evidence freshness** before displaying a card.
- **Composite Versioned Caching** — 7-day SQLite cache keyed by prompt version, model, relevance mode, and judge config to eliminate redundant API costs.

---

## Architecture

```mermaid
flowchart TD
    User["Chrome Extension (MV3)"] -->|"Page / Video"| Router{"Content Type?"}

    Router -->|"Article"| Scraper["DOM Text & Date Scraper"]
    Router -->|"YouTube / Shorts"| Extractor["Client-Side Transcript Pipeline"]

    Extractor -->|"Tier 1"| Innertube["Same-Origin Innertube API"]
    Extractor -->|"Tier 2"| DOMPanel["Video-ID Guarded DOM Panel"]
    Extractor -->|"Tier 3"| Piped["Piped / Backend Fallback"]

    Scraper --> Backend["FastAPI Streaming Backend"]
    Innertube --> Backend
    DOMPanel --> Backend
    Piped --> Backend

    Backend -->|"SHA-256 Composite Key"| Cache[("SQLite Cache")]
    Cache -->|"Hit"| User
    Cache -->|"Miss"| Parallel

    subgraph Parallel["Parallel Async Initialization"]
        Summary["Summarizer (gpt-4o-mini)"]
        Claims["Claim Extractor v6 (gpt-4o-mini)"]
    end

    Claims -->|"Per Claim (Async)"| Search["Tavily Search + Domain/Priority Filter"]
    Search --> Counter["Counterpoint / Perspective Agent (gpt-4o)"]
    Counter --> Judge["Judge Gate (gpt-4o, temp 0)"]
    Judge -->|"Pass (direction=against, scope=yes)"| Stream["NDJSON Stream to UI"]
    Stream --> User
```

---

## Tech Stack

### Frontend
* **Chrome Extension** (Manifest V3)
* **Vanilla JavaScript** (`popup.js`, `content.js`)
* **Streaming Fetch / NDJSON**

### Backend
* **Python 3.10+**, **FastAPI**, **Uvicorn**
* **OpenAI API**: `gpt-4o` (counterpoint, perspective, and judge agents), `gpt-4o-mini` (summarizer, claim extractor, and timeout fallback), `text-embedding-3-small` (relevance telemetry)
* **Tavily Search API** (`search_depth="advanced"`, `max_results=5`)
* **SQLite** (7-day TTL composite caching)

### Deployment
* **Dockerized backend** deployed on Render (free tier: cold starts after idle take ~50s; extension auto-detects `127.0.0.1:8000` locally and falls back to Render)

---

## Evaluation

To measure precision and avoid cherry-picking, the pipeline was evaluated on a fixed **10-article benchmark** spanning opinion pieces, breaking news, research write-ups, and polling reports. Each surfaced card was scored on a 3-point rubric:
- **Good**: On-topic, accurately sourced, raises a substantive counterpoint a thoughtful reader would consider.
- **Weak**: On-topic, but adds minor nuance or partially concedes the claim.
- **Bad**: Off-topic, outdated timeframe, or misrepresents the source.

| Configuration | Cards Shown | Good | Weak | Bad |
| :--- | :---: | :---: | :---: | :---: |
| `v1`  | 14 | 3 | 6 | 5 |
| `v6` + Judge Gate ( shipped) | 11 | 7 | 3 | 1 |

### Key Empirical Findings
- **Judge Anchoring vs. Coverage Tradeoff:** A blind judge eliminated weak approvals but dropped recall to 1 card across 10 articles. Shipping the full-source `direction` check (`against` | `for` | `mixed`) recovered useful coverage while filtering out subtle agreements (`for` / `mixed`).
- **Retrieval Is the Primary Bottleneck:** Most hidden claims were dropped because live search returned sources that *agreed* with the claim rather than opposing evidence.
- **Embedding Similarity Calibration:** Cosine similarity (`text-embedding-3-small`) scored off-topic and on-topic sources in overlapping bands (`0.44–0.69`), so `RELEVANCE_MODE` is kept in `log` mode for telemetry while the LLM Judge handles semantic scope filtering.
- **Domain Fit:** Performs strongest on opinion pieces, policy debates, and expert talks (e.g., TED talks making empirical claims), and conservatively returns zero cards on pure poll summaries or descriptive news.

---

## Engineering Challenges Solved

### Bypassing YouTube Cloud IP Blocks (`403 Forbidden`)
- **Problem:** YouTube blocks datacenter IPs (Render/AWS) on `/youtubei/v1/player`, breaking server-side `youtube-transcript-api` in production.
- **Solution:** Moved transcript extraction into `content.js` using a multi-tier client pipeline: same-origin Innertube Android API (supports `<text>` and `<timedtext format="3">` `<p>` XML for Shorts/auto-captions), video-ID-guarded DOM panel fallback (prevents stale transcripts during YouTube Shorts SPA scrolling), timestamp/chapter stripping, and multi-source upload date extraction.

### Concurrency & Streaming Latency
- **Problem:** Sequential summarization, extraction, and search took 20s+ before showing any UI feedback.
- **Solution:** Launched summarization and claim extraction concurrently via `asyncio.create_task`, ran per-claim Tavily + LLM + Judge pipelines with `asyncio.as_completed`, and streamed NDJSON chunks with anti-buffering headers (`X-Accel-Buffering: no`), bringing time-to-first-summary to ~2s and total analysis to ~10–18s.

### Filtering Strawmen & Stale Evidence
- **Problem:** Single-pass counterpoint agents occasionally cited outdated stats (e.g., 2024 projections against 2026 trends) or subtly agreed with the claim.
- **Solution:** Added an independent `gpt-4o` Judge (`temperature=0.0`) with an explicit **18-month evidence freshness rule** and strict `direction="against"` + `same_topic_and_scope="yes"` gating, backed by a 10-article evaluation harness.

---

## Known Limitations

- **Retrieval Coverage:** When live web search returns only supporting articles, valid claims may receive no counterpoint.
- **AI Error Rate:** As shown in the [Evaluation](#evaluation), roughly a third of surfaced cards can still be off-topic or flawed; users should inspect the linked primary sources.
- **YouTube Captions Dependency:** Requires manual or auto-generated captions; videos with disabled captions return `"No transcript found."`
- **Scope:** Designed to surface credible counter-perspectives and conflicting data, not to serve as an authoritative truth verdict.

---

## Installation (Local Development)

### 1. Clone the Repository
```bash
git clone https://github.com/Harshit-Negi27/dialectic_engine.git
cd dialectic_engine
```

### 2. Backend Setup
```bash
# Create virtual environment
python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate

# Install dependencies
pip install -r backend/requirements.txt
```

**Create a `.env` file in `/backend`:**
```ini
OPENAI_API_KEY=sk-...
TAVILY_API_KEY=tvly-...

# Recommended pipeline settings
PROMPT_VERSION=v6
COUNTERPOINT_MODEL=gpt-4o
RELEVANCE_MODE=log
RELEVANCE_THRESHOLD=0.25
JUDGE_MODE=enforce
JUDGE_MODEL=gpt-4o
```

### 3. Run the Server
```bash
uvicorn backend.main:app --reload
```

### Server URLs
- **Local Development:** `http://127.0.0.1:8000`
- **Production (Render):** `https://dialectic-engine-pqdo.onrender.com` *(free tier; cold start takes ~50s)*

### 4. Load the Chrome Extension
1. Open `chrome://extensions`
2. Enable **Developer Mode**
3. Click **Load unpacked**
4. Select the `dialectic_engine_extension/` folder

*(Runs on your own API keys in `.env` — ~$0.03 per uncached article.)*

---

## Future Roadmap
- [ ] Upgrade claim extraction to target core thesis arguments over secondary stats
- [ ] Multi-query adversarial search generation to improve opposing-source recall
- [ ] User feedback ("Report weak card") loop tied to the evaluation set
- [ ] Whisper audio transcription fallback for uncaptioned Reels/TikToks/Shorts
- [ ] Interactive follow-up Chat Mode grounded in retrieved sources

---

## Contributing
PRs and Issues are welcome. If you find this project useful, consider starring the repository.

## Built by
**Harshit Negi**
