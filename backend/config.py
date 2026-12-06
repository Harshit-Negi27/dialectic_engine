import os
from pathlib import Path
from dotenv import load_dotenv
from openai import AsyncOpenAI
from tavily import TavilyClient

env_path = Path(__file__).parent / ".env"
load_dotenv(dotenv_path=env_path)

client = AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY"))
tavily_client = TavilyClient(api_key=os.getenv("TAVILY_API_KEY"))

# "v1" = original prompts, "v2" = improved prompts, "v3" = strict claims, "v4" = scope check, "v5" = evidence & verifier, "v6" = perspective & contested/factual pipeline (default)
PROMPT_VERSION = os.getenv("PROMPT_VERSION", "v6")

# Counterpoint & relevance settings
COUNTERPOINT_MODEL = os.getenv("COUNTERPOINT_MODEL", "gpt-4o-mini")
RELEVANCE_MODE = os.getenv("RELEVANCE_MODE", "log").strip().lower()  # "off" | "log" | "enforce"
try:
    RELEVANCE_THRESHOLD = float(os.getenv("RELEVANCE_THRESHOLD", "0.25"))
except ValueError:
    RELEVANCE_THRESHOLD = 0.25

# Judge settings
JUDGE_MODE = os.getenv("JUDGE_MODE", "log").strip().lower()  # "off" | "log" | "enforce"
JUDGE_MODEL = os.getenv("JUDGE_MODEL", "gpt-4o")

# Rate limit settings (per UTC day)
try:
    DAILY_LIMIT_PER_IP = int(os.getenv("DAILY_LIMIT_PER_IP", "5"))
except ValueError:
    DAILY_LIMIT_PER_IP = 5
try:
    DAILY_LIMIT_GLOBAL = int(os.getenv("DAILY_LIMIT_GLOBAL", "100"))
except ValueError:
    DAILY_LIMIT_GLOBAL = 100


# Hard drop by domain: social, repost sites, and aggregators
HARD_DROP_DOMAINS = [
    "bsky.app",
    "x.com",
    "twitter.com",
    "reddit.com",
    "linkedin.com",
    "facebook.com",
    "instagram.com",
    "tiktok.com",
    "youtube.com",
    "pinterest.com",
    "news.google.com",
    "msn.com",
    "flipboard.com",
    "newsbreak.com",
]

# Priority ordering (reorder, do NOT drop):
# Tier 1: authoritative / institutional (.gov, .edu, top research/stats and major news outlets)
# Tier 2: default
# Tier 3: vendor/marketing blogs
PRIORITY_TIER_1_DOMAINS = [
    ".gov",
    ".edu",
    "reuters.com",
    "apnews.com",
    "bloomberg.com",
    "wsj.com",
    "ft.com",
    "nature.com",
    "science.org",
    "bbc.com",
    "bbc.co.uk",
    "nytimes.com",
    "washingtonpost.com",
    "theguardian.com",
    "economist.com",
    "pewresearch.org",
    "statista.com",
    "who.int",
    "cdc.gov",
    "nih.gov",
    "arxiv.org",
    "nber.org",
]

PRIORITY_TIER_3_DOMAINS = [
    "medium.com",
    "substack.com",
    "hubspot.com",
    "salesforce.com",
    "zapier.com",
    "mailchimp.com",
    "semrush.com",
    "ahrefs.com",
    "wordpress.com",
    "blogspot.com",
]

# Backward compatibility alias
EXCLUDE_DOMAINS = HARD_DROP_DOMAINS

