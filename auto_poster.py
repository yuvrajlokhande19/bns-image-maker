"""
BNS Automated Instagram Publisher — New Year 2027 Completion System
Publishes feed posts & 9:16 stories from v2/bns_posts.json using rendered images in v2/output/.
Designed to complete all 120 posts before January 1, 2027 (5 posts/day, ~3-hour spacing, IST).
"""
import os
import sys
import json
import time
import re
import math
import urllib.error
import urllib.request
import urllib.parse
from datetime import datetime, date, timezone, timedelta
from pathlib import Path

# Ensure UTF-8 output on Windows terminal
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

# Paths
BASE_DIR = Path(__file__).resolve().parent
POSTS_FILE = BASE_DIR / "v2" / "bns_posts.json"
OUTPUT_DIR = BASE_DIR / "v2" / "output"
STATE_FILE = BASE_DIR / "v2" / "posting_state.json"
LOCAL_ENV_FILE = BASE_DIR / ".env"

def load_local_env():
    """Load local .env if present."""
    if LOCAL_ENV_FILE.exists():
        with open(LOCAL_ENV_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    if k.strip() not in os.environ:
                        os.environ[k.strip()] = v.strip().strip('"').strip("'")

load_local_env()

# Instagram (Composio) Config
COMPOSIO_MCP_URL = "https://connect.composio.dev/mcp"
COMPOSIO_ACCOUNT = os.getenv("COMPOSIO_ACCOUNT", "linpane_legal_services")
GITHUB_REPO = os.getenv("GITHUB_REPO", "yuvrajlokhande19/bns-image-maker")

# LinkedIn (Composio) Config
ENABLE_LINKEDIN = os.getenv("ENABLE_LINKEDIN", "true").lower() in ("1", "true", "yes")
LINKEDIN_ACCOUNT = os.getenv("LINKEDIN_ACCOUNT", "linkedin_stull-thurt")
LINKEDIN_API_VERSION = os.getenv("LINKEDIN_API_VERSION", "202606")
LINKEDIN_AUTHOR_URN = os.getenv("LINKEDIN_AUTHOR_URN", "")  # auto-resolved via LINKEDIN_GET_MY_INFO if empty

# Schedule & Deadline Config (IST = UTC+5:30)
IST = timezone(timedelta(hours=5, minutes=30))
COMPLETION_DEADLINE_DATE = date(2026, 12, 31)   # Must finish before Jan 1, 2027
BNS_RETIRE_DATE = date(2026, 12, 31)            # Stop earlier BNS tasks starting Dec 31, 2026
BASE_DAILY_TARGET = int(os.getenv("DAILY_TARGET", "5"))
MAX_DAILY_CAP = 8                               # Safe ceiling under Meta's 25/24h API limit
DEFAULT_MIN_GAP_MINUTES = int(os.getenv("MIN_GAP_MINUTES", "160"))  # ~3h cadence on hourly :17 cron
CATCHUP_MIN_GAP_MINUTES = 90                    # Tighter spacing only if behind deadline pace
ACTIVE_WINDOW_START_MINUTES = 8 * 60 + 30       # 08:30 AM IST
ACTIVE_WINDOW_END_MINUTES = 23 * 60 + 30        # 11:30 PM IST

# Optional Twitter / X (disabled unless ENABLE_TWITTER=true)
ENABLE_TWITTER = os.getenv("ENABLE_TWITTER", "false").lower() in ("1", "true", "yes")
TWITTER_CONSUMER_KEY = os.getenv("TWITTER_CONSUMER_KEY")
TWITTER_CONSUMER_SECRET = os.getenv("TWITTER_CONSUMER_SECRET")
TWITTER_ACCESS_TOKEN = os.getenv("TWITTER_ACCESS_TOKEN")
TWITTER_ACCESS_TOKEN_SECRET = os.getenv("TWITTER_ACCESS_TOKEN_SECRET")

def get_composio_api_key():
    key = os.getenv("COMPOSIO_API_KEY")
    if not key:
        raise ValueError("Missing COMPOSIO_API_KEY! Please set it in .env or environment.")
    return key

class ComposioToolError(RuntimeError):
    """Raised when a Composio tool invocation fails with extracted nested details."""
    def __init__(self, message: str, is_auth_error: bool = False):
        super().__init__(message)
        self.is_auth_error = is_auth_error


AUTH_ERROR_MARKERS = (
    "oauthexception",
    '"code":190',
    '"code": 190',
    "error validating access token",
    "has not authorized application",
    "status 401",
    "http 401",
    "invalid oauth access token",
)

TRANSIENT_ERROR_MARKERS = (
    "timeout",
    "timed out",
    "temporarily unavailable",
    "media id is not available",
    "not ready",
    "please wait",
    "connection reset",
    "remote end closed",
    "http 500",
    "http 502",
    "http 503",
    "http 504",
    "status 500",
    "status 502",
    "status 503",
    "status 504",
)


def _is_auth_failure(msg: str) -> bool:
    low = msg.lower()
    return any(m in low for m in AUTH_ERROR_MARKERS)


def _is_transient_failure(exc: Exception) -> bool:
    if isinstance(exc, ComposioToolError) and exc.is_auth_error:
        return False
    if isinstance(exc, (urllib.error.URLError, TimeoutError, ConnectionError)):
        if isinstance(exc, urllib.error.HTTPError):
            return exc.code >= 500 or exc.code == 429
        return True
    low = str(exc).lower()
    if _is_auth_failure(low):
        return False
    return any(m in low for m in TRANSIENT_ERROR_MARKERS)


def _extract_composio_errors(parsed: dict) -> list[str]:
    """Collect unique nested response/tool errors so batch wrappers don't hide Meta's reason."""
    details = []

    def _add(val):
        if val:
            s = str(val)
            if s not in details:
                details.append(s)

    results = parsed.get("data", {}).get("results", []) or []
    for item in results:
        if not isinstance(item, dict):
            continue
        resp = item.get("response")
        if isinstance(resp, dict):
            if resp.get("error"):
                _add(resp.get("error"))
            elif not resp.get("successful", True) and resp.get("data"):
                _add(resp.get("data"))
        _add(item.get("error"))
    _add(parsed.get("error"))
    return details


def call_composio_mcp(tool_name: str, arguments: dict) -> dict:
    key = get_composio_api_key()
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "x-consumer-api-key": key
    }
    payload = {
        "jsonrpc": "2.0",
        "id": int(time.time()),
        "method": "tools/call",
        "params": {
            "name": tool_name,
            "arguments": arguments
        }
    }
    req = urllib.request.Request(COMPOSIO_MCP_URL, data=json.dumps(payload).encode("utf-8"), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            text = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:500]
        raise ComposioToolError(f"Composio HTTP {e.code}: {body}", is_auth_error=(e.code == 401 or _is_auth_failure(body)))
    match = re.search(r"data: (\{.*\})", text)
    if match:
        return json.loads(match.group(1))
    raise ValueError(f"Invalid SSE stream response: {text[:200]}")


def execute_composio_tool(tool_slug: str, arguments: dict, account: str | None = None) -> dict:
    target_account = account or COMPOSIO_ACCOUNT
    res = call_composio_mcp("COMPOSIO_MULTI_EXECUTE_TOOL", {
        "tools": [
            {
                "tool_slug": tool_slug,
                "account": target_account,
                "arguments": arguments
            }
        ]
    })
    raw_text = res.get("result", {}).get("content", [{}])[0].get("text", "")
    if not raw_text:
        raise ComposioToolError(f"Empty Composio response for {tool_slug}: {res}")
    parsed = json.loads(raw_text)
    if not parsed.get("successful"):
        details = _extract_composio_errors(parsed)
        combined = " | ".join(details) if details else raw_text[:400]
        is_auth = _is_auth_failure(combined)
        hint = (
            f" -> OAuth token for '{target_account}' expired or was revoked. "
            "Reconnect it in Composio and re-run."
            if is_auth else ""
        )
        raise ComposioToolError(f"Composio execution failed ({tool_slug}): {combined}{hint}", is_auth_error=is_auth)

    results = parsed.get("data", {}).get("results", [])
    if results and "response" in results[0]:
        inner = results[0]["response"]
        if not inner.get("successful", True):
            err_msg = str(inner.get("error") or inner.get("data") or inner)
            is_auth = _is_auth_failure(err_msg)
            raise ComposioToolError(f"Tool error ({tool_slug}): {err_msg}", is_auth_error=is_auth)
        return inner.get("data", {})
    return parsed.get("data", {})


def call_composio_proxy(toolkit_slug: str, endpoint: str, method: str = "POST", body: dict | None = None, headers: list[dict] | None = None) -> dict:
    """Invoke a connected toolkit's REST API directly via Composio Proxy Execute."""
    args = {
        "toolkit_slug": toolkit_slug,
        "endpoint": endpoint,
        "method": method,
    }
    if body is not None:
        args["body"] = body
    if headers:
        args["parameters"] = headers
    res = call_composio_mcp("COMPOSIO_PROXY_EXECUTE", args)
    raw_text = res.get("result", {}).get("content", [{}])[0].get("text", "")
    if not raw_text:
        raise ComposioToolError(f"Empty Composio proxy response for {endpoint}: {res}")
    return json.loads(raw_text)


def run_with_retry(label: str, fn, max_attempts: int = 3):
    """Retry transient network/Graph API processing glitches, fail fast on OAuth/4xx errors."""
    last_exc = None
    for attempt in range(1, max_attempts + 1):
        try:
            return fn()
        except Exception as exc:
            last_exc = exc
            if attempt >= max_attempts or not _is_transient_failure(exc):
                raise
            wait_s = 5 * (3 ** (attempt - 1))
            print(f"  [!] Transient error during {label} (attempt {attempt}/{max_attempts}): {exc}")
            print(f"      Retrying in {wait_s}s...")
            time.sleep(wait_s)
    raise last_exc


def verify_instagram_connection() -> dict:
    """Confirm Composio Instagram OAuth token for target account is still authorized."""
    info = execute_composio_tool("INSTAGRAM_GET_USER_INFO", {"ig_user_id": "me"})
    username = info.get("username") or COMPOSIO_ACCOUNT
    ig_id = info.get("id", "unknown")
    print(f"  [Pre-flight] Connected Instagram: @{username} (ID: {ig_id})")
    return info


def verify_remote_image(url: str, label: str):
    """Ensure the public GitHub raw image URL responds HTTP 200 before calling Meta Graph API."""
    def _check():
        headers = {"User-Agent": "BNS-AutoPoster/1.0"}
        for method in ("HEAD", "GET"):
            req_headers = dict(headers)
            if method == "GET":
                req_headers["Range"] = "bytes=0-1023"
            req = urllib.request.Request(url, headers=req_headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=20) as resp:
                    if resp.status in (200, 206):
                        ctype = resp.headers.get("Content-Type", "")
                        print(f"  [Pre-flight] {label} OK (HTTP {resp.status}, {ctype})")
                        return
                    raise RuntimeError(f"{label} returned HTTP {resp.status} at {url}")
            except urllib.error.HTTPError as e:
                if method == "HEAD" and e.code == 405:
                    continue
                raise RuntimeError(f"{label} HTTP {e.code} at {url}")
    run_with_retry(f"verify {label}", _check, max_attempts=3)

def get_state():
    """Load or initialize posting state."""
    if STATE_FILE.exists():
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            st = json.load(f)
            if "twitter_current_index" not in st:
                st["twitter_current_index"] = 0
            if "twitter_posted" not in st:
                st["twitter_posted"] = []
            if "linkedin_current_index" not in st:
                st["linkedin_current_index"] = st.get("current_index", 0)
            if "linkedin_posted" not in st:
                st["linkedin_posted"] = []
            return st
    return {
        "current_index": 0,
        "posted": [],
        "linkedin_current_index": 0,
        "linkedin_posted": [],
        "twitter_current_index": 0,
        "twitter_posted": []
    }

def save_state(state):
    """Save posting progress state."""
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


def _parse_entry_utc(entry: dict) -> datetime | None:
    """Parse a posted entry's timestamp into an aware UTC datetime."""
    if not isinstance(entry, dict):
        return None
    time_utc = entry.get("time_utc")
    if time_utc:
        try:
            dt = datetime.fromisoformat(str(time_utc).replace("Z", "+00:00"))
            return dt.astimezone(timezone.utc)
        except ValueError:
            pass
    raw = str(entry.get("time", "")).strip()
    if not raw:
        return None
    if raw.endswith("IST"):
        try:
            dt = datetime.strptime(raw.replace("IST", "").strip(), "%Y-%m-%d %H:%M:%S")
            return dt.replace(tzinfo=IST).astimezone(timezone.utc)
        except ValueError:
            return None
    try:
        # Legacy entries were recorded on GitHub Actions (ubuntu-latest, UTC)
        dt = datetime.strptime(raw, "%Y-%m-%d %H:%M:%S")
        return dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def evaluate_schedule_gate(state: dict, total_posts: int, now_utc: datetime | None = None, force: bool = False) -> tuple[bool, str, dict]:
    """
    Decide whether to publish now under the New Year 2027 completion schedule:
    - Target: 5 posts/day spaced ~3 hours apart (09:00–21:00 IST prime window)
    - Automatically increases daily target / tightens gap if GitHub Actions drops ticks
      so all 120 posts finish cleanly by Dec 31, 2026 (before Jan 1, 2027).
    """
    now_utc = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    now_ist = now_utc.astimezone(IST)
    today_ist = now_ist.date()

    current_index = state.get("current_index", 0)
    remaining_posts = max(0, total_posts - current_index)
    if remaining_posts == 0:
        return False, "All posts completed!", {"remaining_posts": 0}

    # Count posts published today (IST) and find most recent post time
    posted_today_ist = 0
    last_post_utc = None
    for entry in state.get("posted", []):
        dt_utc = _parse_entry_utc(entry)
        if dt_utc is None:
            continue
        if dt_utc.astimezone(IST).date() == today_ist:
            posted_today_ist += 1
        if last_post_utc is None or dt_utc > last_post_utc:
            last_post_utc = dt_utc

    days_left = max(1, (COMPLETION_DEADLINE_DATE - today_ist).days + 1)
    needed_per_day = math.ceil(remaining_posts / days_left)
    daily_target = min(MAX_DAILY_CAP, max(BASE_DAILY_TARGET, needed_per_day))
    # Never target more than what's needed today + remaining posts
    posts_left_today = max(0, min(daily_target - posted_today_ist, remaining_posts))

    minutes_since_last = None
    if last_post_utc is not None:
        minutes_since_last = (now_utc - last_post_utc).total_seconds() / 60.0

    # Dynamic spacing: normally ~3h (160m min); only tighten if needed to hit the deadline
    cur_mins_ist = now_ist.hour * 60 + now_ist.minute
    mins_left_in_window = max(0, ACTIVE_WINDOW_END_MINUTES - cur_mins_ist)
    future_capacity = BASE_DAILY_TARGET * max(0, days_left - 1)
    min_posts_needed_today = max(0, remaining_posts - future_capacity)
    if min_posts_needed_today > 1:
        ideal_gap = mins_left_in_window / min_posts_needed_today
        if ideal_gap < DEFAULT_MIN_GAP_MINUTES:
            required_gap = max(CATCHUP_MIN_GAP_MINUTES, int(ideal_gap))
        else:
            required_gap = DEFAULT_MIN_GAP_MINUTES
    else:
        required_gap = CATCHUP_MIN_GAP_MINUTES if needed_per_day > BASE_DAILY_TARGET else DEFAULT_MIN_GAP_MINUTES

    info = {
        "now_ist": now_ist.strftime("%Y-%m-%d %H:%M IST"),
        "days_left_to_deadline": days_left,
        "remaining_posts": remaining_posts,
        "posted_today_ist": posted_today_ist,
        "daily_target": daily_target,
        "posts_left_today": posts_left_today,
        "needed_per_day": needed_per_day,
        "minutes_since_last": round(minutes_since_last, 1) if minutes_since_last is not None else None,
        "required_gap_minutes": required_gap,
        "mode": "catch-up" if required_gap < DEFAULT_MIN_GAP_MINUTES or needed_per_day > BASE_DAILY_TARGET else "steady-3h",
    }

    if force:
        return True, "Force mode enabled — bypassing schedule gate.", info

    if today_ist >= BNS_RETIRE_DATE:
        return False, f"BNS series retired starting {BNS_RETIRE_DATE.isoformat()}. New BSA 2023 series runs 1/day from 2027-01-01.", info

    if not (ACTIVE_WINDOW_START_MINUTES <= cur_mins_ist <= ACTIVE_WINDOW_END_MINUTES):
        return False, f"Outside IST active posting window (08:30–23:30 IST). Current: {now_ist.strftime('%H:%M IST')}.", info

    if posted_today_ist >= daily_target:
        return False, f"Daily target reached ({posted_today_ist}/{daily_target} posts today IST).", info

    if minutes_since_last is not None and minutes_since_last < required_gap:
        wait_m = int(math.ceil(required_gap - minutes_since_last))
        return False, f"Spacing guard: last post was {minutes_since_last:.0f}m ago (need {required_gap}m, wait ~{wait_m}m).", info

    return True, f"Ready to post ({posted_today_ist + 1}/{daily_target} today IST, mode={info['mode']}).", info


# Boilerplate sentence fragments from dataset generation (echoes the title verbatim)
_BOILERPLATE_MARKERS = (
    "sets out statutory provisions governing",
    "establishes statutory obligations, accountability standards",
    "defines essential legal boundaries and liability rules",
    "enforces public integrity and accountability standards",
)


def _is_boilerplate(text: str) -> bool:
    low = (text or "").lower()
    return any(m in low for m in _BOILERPLATE_MARKERS)


def get_proper_hashtags(post_data: dict) -> list[str]:
    """Generate comprehensive, high-reach, chapter-accurate legal hashtags for BNS posts."""
    tags = [
        "#BharatiyaNyayaSanhita",
        "#BNS2023",
        "#IndianLaw",
        "#LinpaneLegalServices",
        "#CriminalLaw",
        "#LegalAwareness",
        "#LawNotes",
        "#LawStudentsIndia",
        "#JudiciaryPrep",
        "#UPSC",
        "#KnowTheLaw",
        "#LegalEducation",
        "#LawyersOfInstagram",
        "#Advocate",
    ]

    # 1. Numeric section-specific hashtags (skip non-numeric summary labels like 'BNS'/'Summary')
    for card in post_data.get("cards", []):
        s = str(card.get("s", "")).strip()
        if s and re.fullmatch(r"\d+[A-Za-z]?", s):
            tags.append(f"#BNSSection{s}")

    # 2. Chapter-first topic hashtags (avoids false keyword matches from section titles)
    chapter_text = (post_data.get("chapter_name", "") + " " + post_data.get("chapter_num", "")).lower()

    if any(k in chapter_text for k in ["woman", "women", "child", "marriage"]):
        tags.extend([
            "#WomenSafety", "#WomenRights", "#ProtectionOfWomen",
            "#ChildProtection", "#StopCrimeAgainstWomen", "#IPCvsBNS",
        ])
    elif "lawful authority" in chapter_text or "public servant" in chapter_text:
        tags.extend([
            "#PublicServant", "#LawfulAuthority", "#CriminalProcedure",
            "#IndianJudiciary", "#IPCvsBNS",
        ])
    elif "false evidence" in chapter_text or "public justice" in chapter_text:
        tags.extend([
            "#PublicJustice", "#FalseEvidence", "#Perjury",
            "#ContemptOfCourt", "#IndianJudiciary", "#IPCvsBNS",
        ])
    elif "public health" in chapter_text or "decency" in chapter_text or "safety" in chapter_text:
        tags.extend([
            "#PublicSafety", "#PublicHealth", "#PublicNuisance",
            "#CivicAwareness", "#IPCvsBNS",
        ])
    elif "religion" in chapter_text:
        tags.extend([
            "#ReligiousHarmony", "#FundamentalRights", "#ConstitutionalLaw",
            "#IndianConstitution", "#IPCvsBNS",
        ])
    elif "documents" in chapter_text or "property marks" in chapter_text:
        tags.extend([
            "#Forgery", "#DocumentFraud", "#PropertyMarks",
            "#WhiteCollarCrime", "#IPCvsBNS",
        ])
    elif "property" in chapter_text:
        tags.extend([
            "#OffencesAgainstProperty", "#PropertyLaw", "#TheftAndFraud",
            "#FinancialCrimes", "#IPCvsBNS",
        ])
    elif "intimidation" in chapter_text or "defamation" in chapter_text or "insult" in chapter_text:
        tags.extend([
            "#DefamationLaw", "#CriminalIntimidation", "#LegalRights",
            "#FreedomOfSpeech", "#IPCvsBNS",
        ])
    elif "repeal" in chapter_text or "savings" in chapter_text:
        tags.extend([
            "#IPCtoBNS", "#NewCriminalLaws", "#LegalReform",
            "#CriminalJustice", "#IPCvsBNS",
        ])
    elif "human body" in chapter_text or "life" in chapter_text:
        tags.extend([
            "#OffencesAgainstBody", "#CriminalJusticeSystem", "#RightToLife",
            "#IndianJudiciary", "#IPCvsBNS",
        ])
    elif "state" in chapter_text or "armed" in chapter_text or "election" in chapter_text:
        tags.extend([
            "#ConstitutionalLaw", "#OffencesAgainstState", "#IndianConstitution",
            "#IPCvsBNS",
        ])
    else:
        tags.extend([
            "#CriminalJustice", "#LegalReform", "#NewCriminalLaws", "#IPCvsBNS",
        ])

    # 3. Regional / Practice authority tags
    tags.extend([
        "#NagpurLawyer",
        "#WardhaLawyer",
        "#MaharashtraLegal",
    ])

    # Deduplicate while preserving order (max 28, safely within Instagram's 30-tag cap)
    seen = set()
    unique_tags = []
    for t in tags:
        t_clean = t.replace(" ", "").replace("-", "")
        if t_clean.lower() not in seen:
            seen.add(t_clean.lower())
            unique_tags.append(t_clean)

    return unique_tags[:28]


def _trim_sentence(text: str, max_len: int) -> str:
    text = (text or "").strip()
    if len(text) <= max_len:
        return text
    cut = text[:max_len].rsplit(" ", 1)[0].rstrip(",;:-")
    return cut + "…"


def format_caption(post_data: dict, total_posts: int = 120) -> str:
    """Generate a crisp, cleanly formatted Instagram caption strictly within 2,200 characters."""
    series_mark = post_data.get("series_mark", "01")
    sections_range = post_data.get("sections_range", "")
    chapter_num = post_data.get("chapter_num", "")
    chapter_name = post_data.get("chapter_name", "")

    header = [
        f"⚖️ BNS 2023 Legal Series  |  Part {series_mark}/{total_posts}",
        f"📖 Sections {sections_range} • {chapter_num}: {chapter_name}",
        "━━━━━━━━━━━━━━━━━━━━",
        "",
    ]

    footer_text = [
        "━━━━━━━━━━━━━━━━━━━━",
        "📌 Save this post for quick legal revision",
        "👥 Follow @linpane_legal_services for daily BNS breakdowns",
        "💬 Comment a section number you want explained next",
        "",
    ]

    hashtags = get_proper_hashtags(post_data)

    def build_body(include_easy: bool = True, max_easy_len: int = 220, include_boilerplate_tk: bool = False) -> list[str]:
        body = []
        for card in post_data.get("cards", []):
            s_num = str(card.get("s", "")).strip()
            title = (card.get("title") or "").strip()
            takeaway = (card.get("takeaway") or "").strip()
            easy = (card.get("easy") or "").strip()

            is_numeric = bool(re.fullmatch(r"\d+[A-Za-z]?", s_num))
            heading = f"🔹 Section {s_num} — {title}" if is_numeric else f"🔹 {title}"
            body.append(heading)

            # Avoid printing repetitive boilerplate that only echoes the section title
            if takeaway and (include_boilerplate_tk or not _is_boilerplate(takeaway)):
                body.append(f"   ▸ {takeaway}")
            if include_easy and easy and not _is_boilerplate(easy):
                body.append(f"   { _trim_sentence(easy, max_easy_len) }")
            body.append("")
        return body

    # Stage 1: Clean heading + real takeaways + real explanations
    body = build_body(include_easy=True, max_easy_len=220)
    caption = "\n".join(header + body + footer_text + [" ".join(hashtags)])

    # Stage 2: Compact long explanations cleanly on word boundary
    if len(caption) > 2050:
        body = build_body(include_easy=True, max_easy_len=130)
        caption = "\n".join(header + body + footer_text + [" ".join(hashtags)])

    # Stage 3: Omit explanations, retain headings & takeaways
    if len(caption) > 2050:
        body = build_body(include_easy=False)
        caption = "\n".join(header + body + footer_text + [" ".join(hashtags)])

    # Stage 4: Trim hashtags to top 18
    if len(caption) > 2050:
        caption = "\n".join(header + body + footer_text + [" ".join(hashtags[:18])])

    # Hard safety guard (Instagram limit = 2,200 chars)
    if len(caption) > 2150:
        caption = caption[:2140].rsplit(" ", 1)[0] + "\n…"

    return caption

def format_tweet_text(post_data: dict) -> str:
    """Generate concise, high-impact tweet strictly under Twitter's 280-char limit."""
    series_mark = post_data.get("series_mark", "01")
    sections_range = post_data.get("sections_range", "")
    chapter_name = post_data.get("chapter_name", "")
    if len(chapter_name) > 25:
        chapter_name = chapter_name[:22] + "..."
    
    header = f"⚖️ BNS Series — Post #{series_mark}\n📖 Sections {sections_range} | {chapter_name}\n\n"
    footer = "\n\n#BNS2023 #IndianLaw #LinpaneLegalServices"
    
    cards = post_data.get("cards", [])
    card_lines = []
    for card in cards:
        s = card.get("s", "")
        t = card.get("title", "")
        if len(t) > 28:
            t = t[:25] + "..."
        card_lines.append(f"🔹 Sec {s}: {t}")
        
    full = header + "\n".join(card_lines) + footer
    if len(full) > 270:
        card_lines = []
        for card in cards:
            s = card.get("s", "")
            t = card.get("title", "")
            if len(t) > 20:
                t = t[:18] + ".."
            card_lines.append(f"🔹 Sec {s}: {t}")
        full = header + "\n".join(card_lines) + footer
    return full

def publish_bns_post(image_url: str, caption: str) -> dict:
    """Publish Feed Post via Composio Instagram tools."""
    print(f"  [Feed 1/2] Creating Instagram Media Container via Composio...")
    print(f"             Image URL: {image_url}")
    container_res = run_with_retry(
        "Feed container creation",
        lambda: execute_composio_tool("INSTAGRAM_POST_IG_USER_MEDIA", {
            "ig_user_id": "me",
            "image_url": image_url,
            "caption": caption
        }),
    )
    creation_id = container_res.get("id")
    if not creation_id:
        raise ValueError(f"No creation_id returned: {container_res}")
    print(f"             Container created successfully (ID: {creation_id})")

    print("  [Feed 2/2] Publishing Feed Post to Instagram...")
    publish_res = run_with_retry(
        "Feed container publish",
        lambda: execute_composio_tool("INSTAGRAM_POST_IG_USER_MEDIA_PUBLISH", {
            "ig_user_id": "me",
            "creation_id": str(creation_id),
            "max_wait_seconds": 60
        }),
    )
    published_id = publish_res.get("id")
    print(f"             SUCCESS! Published Feed Post ID: {published_id}")
    return publish_res

def format_linkedin_commentary(post_data: dict, total_posts: int = 120) -> str:
    """Generate a crisp, professional LinkedIn post commentary strictly within 3,000 characters."""
    series_mark = post_data.get("series_mark", "01")
    sections_range = post_data.get("sections_range", "")
    chapter_num = post_data.get("chapter_num", "")
    chapter_name = post_data.get("chapter_name", "")

    lines = [
        f"⚖️ BNS 2023 Legal Series | Part {series_mark}/{total_posts}",
        f"📖 Sections {sections_range} • {chapter_num}: {chapter_name}",
        "",
        "Simplified breakdown of the Bharatiya Nyaya Sanhita (BNS), 2023 for advocates, law students, and citizens:",
        "",
    ]

    for card in post_data.get("cards", []):
        s_num = str(card.get("s", "")).strip()
        title = (card.get("title") or "").strip()
        takeaway = (card.get("takeaway") or "").strip()
        easy = (card.get("easy") or "").strip()
        is_numeric = bool(re.fullmatch(r"\d+[A-Za-z]?", s_num))
        lines.append(f"🔹 Section {s_num} — {title}" if is_numeric else f"🔹 {title}")
        if takeaway and not _is_boilerplate(takeaway):
            lines.append(f"   ▸ {takeaway}")
        if easy and not _is_boilerplate(easy):
            lines.append(f"   {_trim_sentence(easy, 220)}")
        lines.append("")

    # Keep LinkedIn hashtags crisp & professional (up to 15 relevant tags)
    ig_tags = get_proper_hashtags(post_data)
    li_tags = [t for t in ig_tags if t.lower() not in ("#lawyersofinstagram", "#nagpurlawyer", "#wardhalawyer")][:15]
    lines.extend([
        "Follow Linpane Legal Services for daily BNS 2023 updates.",
        "",
        " ".join(li_tags),
    ])

    text = "\n".join(lines)
    if len(text) > 2900:
        text = text[:2890].rsplit(" ", 1)[0] + "…"
    return text


def verify_linkedin_connection() -> str:
    """Confirm Composio LinkedIn OAuth token is active and return author URN."""
    if LINKEDIN_AUTHOR_URN:
        print(f"  [Pre-flight] LinkedIn Author URN (configured): {LINKEDIN_AUTHOR_URN}")
        return LINKEDIN_AUTHOR_URN
    info = execute_composio_tool("LINKEDIN_GET_MY_INFO", {}, account=LINKEDIN_ACCOUNT)
    person_id = info.get("id")
    if not person_id:
        raise ComposioToolError(f"Could not resolve LinkedIn person ID: {info}")
    first = info.get("localizedFirstName", "")
    last = info.get("localizedLastName", "")
    vanity = info.get("vanityName", "")
    author_urn = f"urn:li:person:{person_id}"
    print(f"  [Pre-flight] Connected LinkedIn: {first} {last} ({vanity or author_urn})")
    return author_urn


def publish_linkedin_post(author_urn: str, image_path: Path, commentary: str, title: str) -> dict:
    """Upload infographic JPEG to LinkedIn DMS and publish a native image post via Composio."""
    print("  [LinkedIn 1/3] Initializing native image upload...")
    init_res = run_with_retry(
        "LinkedIn init upload",
        lambda: execute_composio_tool(
            "LINKEDIN_INITIALIZE_IMAGE_UPLOAD",
            {"owner": author_urn},
            account=LINKEDIN_ACCOUNT,
        ),
    )
    val = init_res.get("value", init_res)
    upload_url = val.get("upload_url") or val.get("uploadUrl")
    image_urn = val.get("image") or val.get("image_urn")
    if not upload_url or not image_urn:
        raise ComposioToolError(f"LinkedIn image upload init missing fields: {init_res}")

    print(f"  [LinkedIn 2/3] Uploading {image_path.name} ({image_path.stat().st_size // 1024} KB)...")
    img_bytes = image_path.read_bytes()

    def _put_image():
        req = urllib.request.Request(
            upload_url,
            data=img_bytes,
            headers={"Content-Type": "image/jpeg"},
            method="PUT",
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            if resp.status not in (200, 201, 204):
                raise RuntimeError(f"LinkedIn image PUT returned HTTP {resp.status}")

    run_with_retry("LinkedIn image PUT", _put_image, max_attempts=3)
    print(f"                 Image uploaded ({image_urn})")

    print("  [LinkedIn 3/3] Publishing native image post via REST Posts API...")
    proxy_res = run_with_retry(
        "LinkedIn create post",
        lambda: call_composio_proxy(
            toolkit_slug="linkedin",
            endpoint="https://api.linkedin.com/rest/posts",
            method="POST",
            headers=[
                {"name": "LinkedIn-Version", "value": LINKEDIN_API_VERSION, "type": "header"},
                {"name": "X-Restli-Protocol-Version", "value": "2.0.0", "type": "header"},
                {"name": "Content-Type", "value": "application/json", "type": "header"},
            ],
            body={
                "author": author_urn,
                "commentary": commentary,
                "visibility": "PUBLIC",
                "distribution": {
                    "feedDistribution": "MAIN_FEED",
                    "targetEntities": [],
                    "thirdPartyDistributionChannels": [],
                },
                "content": {
                    "media": {
                        "id": image_urn,
                        "title": title,
                    }
                },
                "lifecycleState": "PUBLISHED",
                "isReshareDisabledByAuthor": False,
            },
        ),
    )

    pdata = proxy_res.get("data", {})
    status = pdata.get("status")
    headers = {k.lower(): v for k, v in (pdata.get("headers") or {}).items()}
    if not proxy_res.get("successful") or status not in (200, 201):
        raise ComposioToolError(
            f"LinkedIn post failed (HTTP {status}): {str(pdata.get('data') or proxy_res)[:500]}",
            is_auth_error=(status == 401),
        )
    post_urn = headers.get("x-restli-id") or ""
    post_url = f"https://www.linkedin.com/feed/update/{post_urn}/" if post_urn else ""
    print(f"                 SUCCESS! Published LinkedIn Post: {post_urn}")
    if post_url:
        print(f"                 Live URL: {post_url}")
    return {"id": post_urn, "image_urn": image_urn, "url": post_url}


def publish_bns_story(image_url: str) -> dict:
    """Publish 9:16 vertical Story via Composio Instagram tools."""
    print(f"  [Story 1/2] Creating Instagram Story Container...")
    container_res = run_with_retry(
        "Story container creation",
        lambda: execute_composio_tool("INSTAGRAM_POST_IG_USER_MEDIA", {
            "ig_user_id": "me",
            "media_type": "STORIES",
            "image_url": image_url
        }),
    )
    creation_id = container_res.get("id")
    if not creation_id:
        raise ValueError(f"No creation_id returned for story: {container_res}")
    print(f"              Story container created (ID: {creation_id})")

    print("  [Story 2/2] Publishing Story to Instagram...")
    publish_res = run_with_retry(
        "Story container publish",
        lambda: execute_composio_tool("INSTAGRAM_POST_IG_USER_MEDIA_PUBLISH", {
            "ig_user_id": "me",
            "creation_id": str(creation_id),
            "max_wait_seconds": 60
        }),
    )
    story_id = publish_res.get("id")
    print(f"              SUCCESS! Published Story ID: {story_id}")
    return publish_res

def publish_twitter_post(image_path: Path, text: str) -> dict:
    """Publish Tweet with Infographic Image to X (Twitter)."""
    if not (TWITTER_CONSUMER_KEY and TWITTER_CONSUMER_SECRET and TWITTER_ACCESS_TOKEN and TWITTER_ACCESS_TOKEN_SECRET):
        print("  [X] Twitter credentials not configured. Skipping X post.")
        return None

    try:
        import tweepy
    except ImportError:
        print("  [X] tweepy library not installed. Skipping X post.")
        return None

    print(f"  [X 1/2] Uploading image {image_path.name} to X (Twitter)...")
    try:
        auth = tweepy.OAuth1UserHandler(
            TWITTER_CONSUMER_KEY, TWITTER_CONSUMER_SECRET,
            TWITTER_ACCESS_TOKEN, TWITTER_ACCESS_TOKEN_SECRET
        )
        api = tweepy.API(auth)
        media = api.media_upload(str(image_path))
        print(f"          Image uploaded successfully! Media ID: {media.media_id}")

        print("  [X 2/2] Publishing Tweet...")
        client = tweepy.Client(
            consumer_key=TWITTER_CONSUMER_KEY,
            consumer_secret=TWITTER_CONSUMER_SECRET,
            access_token=TWITTER_ACCESS_TOKEN,
            access_token_secret=TWITTER_ACCESS_TOKEN_SECRET
        )
        res = client.create_tweet(text=text, media_ids=[media.media_id])
        tweet_id = res.data["id"]
        print(f"          SUCCESS! Published Tweet ID: {tweet_id}")
        print(f"          Live URL: https://x.com/linpanelegal/status/{tweet_id}")
        return {"id": str(tweet_id)}
    except Exception as e:
        err_str = str(e)
        if "402" in err_str or "credits" in err_str.lower() or "payment required" in err_str.lower():
            print("  [X] Skipping X (Twitter): X developer account returned 402 CreditsDepleted (free tier cannot post).")
            return None
        raise

def main(dry_run: bool = False, respect_schedule: bool = False, force: bool = False):
    now_utc = datetime.now(timezone.utc)
    now_ist = now_utc.astimezone(IST)

    print("=" * 64)
    print("  BNS Automated Instagram Publisher (New Year 2027 Completion)")
    print(f"  Current Time:     {now_ist.strftime('%Y-%m-%d %H:%M:%S IST')}")
    print(f"  Deadline Target:  {COMPLETION_DEADLINE_DATE.isoformat()} (Before Jan 1, 2027)")
    print(f"  Instagram Target: @{COMPOSIO_ACCOUNT}")
    print(f"  Host Repository:  {GITHUB_REPO}")
    print("=" * 64)

    state = get_state()
    ig_idx = state["current_index"]
    tw_idx = state["twitter_current_index"]

    with open(POSTS_FILE, "r", encoding="utf-8") as f:
        all_posts = json.load(f)["posts"]

    total_posts = len(all_posts)
    remaining = max(0, total_posts - ig_idx)
    print(f"\n[Status] Progress: {ig_idx}/{total_posts} published | {remaining} remaining")

    # Deadline-aware gatekeeper (5/day, ~3h spacing, automatic catch-up)
    should_post, reason, info = evaluate_schedule_gate(state, total_posts, now_utc=now_utc, force=force)
    if info.get("daily_target") is not None:
        print(
            f"[Schedule] Today IST: {info['posted_today_ist']}/{info['daily_target']} | "
            f"Days left: {info['days_left_to_deadline']} | "
            f"Needed/day: {info['needed_per_day']} | "
            f"Gap: {info['minutes_since_last']}m / {info['required_gap_minutes']}m ({info['mode']})"
        )
    print(f"[Gate] {reason}")

    if respect_schedule and not should_post:
        print("[Gate] Skipping this tick — will publish automatically on the next eligible slot.")
        return

    # -------------------------------------------------------------
    # PART 1: Instagram Publication (Feed + Story)
    # -------------------------------------------------------------
    if ig_idx < total_posts:
        post = all_posts[ig_idx]
        post_file = f"BNS_{post['file']}.jpg"
        img_path = OUTPUT_DIR / post_file

        print(f"\n[+] Preparing Instagram Post #{post['series_mark']}/{total_posts} (Sections {post['sections_range']})...")
        caption = format_caption(post, total_posts=total_posts)
        image_url = f"https://raw.githubusercontent.com/{GITHUB_REPO}/main/v2/output/{post_file}"
        story_file = f"BNS_story-{post['series_mark']}.jpg"
        story_path = OUTPUT_DIR / story_file
        story_url = f"https://raw.githubusercontent.com/{GITHUB_REPO}/main/v2/output/{story_file}"

        if not img_path.exists():
            raise FileNotFoundError(f"Missing local feed post image: {img_path}")

        if dry_run:
            print(f"[DRY RUN] Local Feed exists:  {img_path.name} ({img_path.stat().st_size // 1024} KB)")
            print(f"[DRY RUN] Local Story exists: {story_path.name} ({'OK' if story_path.exists() else 'MISSING'})")
            print(f"[DRY RUN] IG Caption length:  {len(caption)} / 2200 chars")
            print("\n--- INSTAGRAM CAPTION PREVIEW ---")
            print(caption)
            print("---------------------------------")
            if ENABLE_LINKEDIN:
                li_text = format_linkedin_commentary(post, total_posts=total_posts)
                print(f"\n[DRY RUN] LinkedIn length:    {len(li_text)} / 3000 chars")
                print("--- LINKEDIN PREVIEW ---")
                print(li_text)
                print("------------------------")
            try:
                verify_instagram_connection()
                verify_remote_image(image_url, "Feed Image")
                if story_path.exists():
                    verify_remote_image(story_url, "Story Image")
                if ENABLE_LINKEDIN:
                    verify_linkedin_connection()
            except Exception as e:
                print(f"[DRY RUN] Pre-flight check warning: {e}")

        if not dry_run:
            try:
                verify_instagram_connection()
                verify_remote_image(image_url, "Feed Image")

                print("\n[1/2] Publishing Feed Post to Instagram via Composio...")
                pub_res = publish_bns_post(image_url, caption)
                pub_id = pub_res.get("id", "unknown")

                print("\n[2/2] Publishing 9:16 Story to Instagram via Composio...")
                try:
                    if not story_path.exists():
                        raise FileNotFoundError(f"Missing local story image: {story_path}")
                    verify_remote_image(story_url, "Story Image")
                    story_res = publish_bns_story(story_url)
                    story_id = story_res.get("id", "unknown")
                except Exception as e:
                    print(f"Warning: Story publishing failed: {e}")
                    story_id = None

                done_utc = datetime.now(timezone.utc)
                done_ist = done_utc.astimezone(IST)
                state["current_index"] = ig_idx + 1
                state["posted"].append({
                    "index": ig_idx,
                    "file": post_file,
                    "series_mark": post["series_mark"],
                    "sections": post["sections_range"],
                    "published_id": pub_id,
                    "story_id": story_id,
                    "time": done_ist.strftime("%Y-%m-%d %H:%M:%S IST"),
                    "time_utc": done_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                })
                save_state(state)
                new_remaining = total_posts - state["current_index"]
                print(f"[+] Instagram Progress Saved! ({state['current_index']}/{total_posts} done, {new_remaining} left)")

                # Mirror the exact same post to LinkedIn (native image post)
                if ENABLE_LINKEDIN:
                    print(f"\n[+] Mirroring Post #{post['series_mark']}/{total_posts} to LinkedIn...")
                    try:
                        li_author = verify_linkedin_connection()
                        li_text = format_linkedin_commentary(post, total_posts=total_posts)
                        li_title = f"BNS 2023 Legal Series — Part {post['series_mark']}/{total_posts} (Sections {post['sections_range']})"
                        li_res = publish_linkedin_post(li_author, img_path, li_text, li_title)
                        state["linkedin_current_index"] = ig_idx + 1
                        state["linkedin_posted"].append({
                            "index": ig_idx,
                            "file": post_file,
                            "series_mark": post["series_mark"],
                            "sections": post["sections_range"],
                            "post_urn": li_res.get("id"),
                            "image_urn": li_res.get("image_urn"),
                            "url": li_res.get("url"),
                            "time": done_ist.strftime("%Y-%m-%d %H:%M:%S IST"),
                            "time_utc": done_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        })
                        save_state(state)
                        print(f"[+] LinkedIn Progress Saved! ({state['linkedin_current_index']}/{total_posts} synced)")
                    except Exception as li_err:
                        print(f"[-] Warning: LinkedIn mirroring failed (Instagram succeeded): {li_err}")
            except Exception as e:
                print(f"[-] Instagram publication failed: {e}")
                print("    Note: Check Composio credentials or network status.")
                raise
    else:
        print("[!] All 120 Instagram posts completed! Series finished.")

    # -------------------------------------------------------------
    # PART 2: Optional X (Twitter) — disabled by default
    # -------------------------------------------------------------
    if not ENABLE_TWITTER:
        return

    x_posts_to_publish = []
    if tw_idx < state["current_index"]:
        x_posts_to_publish = [tw_idx]
        if tw_idx + 1 < state["current_index"] and tw_idx + 1 < total_posts:
            x_posts_to_publish.append(tw_idx + 1)
    elif tw_idx < total_posts:
        x_posts_to_publish = [tw_idx]

    for target_tw_idx in x_posts_to_publish:
        tw_post = all_posts[target_tw_idx]
        tw_img_file = f"BNS_{tw_post['file']}.jpg"
        tw_img_path = OUTPUT_DIR / tw_img_file
        tw_text = format_tweet_text(tw_post)

        print(f"\n[+] Preparing X (Twitter) Post #{tw_post['series_mark']} (Sections {tw_post['sections_range']})...")
        if dry_run:
            print("[DRY RUN] Tweet text preview:\n", tw_text)
            continue

        try:
            tw_result = publish_twitter_post(tw_img_path, tw_text)
            if tw_result and "id" in tw_result:
                state["twitter_current_index"] = target_tw_idx + 1
                state["twitter_posted"].append({
                    "index": target_tw_idx,
                    "file": tw_img_file,
                    "series_mark": tw_post["series_mark"],
                    "sections": tw_post["sections_range"],
                    "tweet_id": tw_result["id"],
                    "time": datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST"),
                })
                save_state(state)
                print(f"[+] X Progress Saved! Next X post: Post #{target_tw_idx + 2}")
            else:
                break
        except Exception as e:
            print(f"[-] X (Twitter) publication notice: {e}")
            break


if __name__ == "__main__":
    is_dry = "--dry-run" in sys.argv
    is_scheduled = "--respect-schedule" in sys.argv
    is_force = "--force" in sys.argv or os.getenv("FORCE_POST", "").lower() in ("1", "true", "yes")
    main(dry_run=is_dry, respect_schedule=is_scheduled, force=is_force)
