"""
BSA 2023 (Bharatiya Sakshya Adhiniyam / Evidence Law) Daily Auto-Poster
- Starts automatically on January 1, 2027 (IST)
- Publishes EXACTLY 1 section infographic per day (BSA_sec-001.jpg -> BSA_sec-120.jpg)
- Mirrors simultaneously to Instagram (@linpane_legal_services) & LinkedIn (Ashish Linpane)
- Source Drive backup: https://drive.google.com/drive/folders/159JSn-9yYcOXP95tQal6AxDN8taEy8We?usp=sharing
"""
import json
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
ROOT_DIR = BASE_DIR.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import auto_poster as core  # Reuse proven Composio Instagram + LinkedIn helpers

BSA_POSTS_FILE = BASE_DIR / "bsa_120_posts.json"
BSA_OUTPUT_DIR = BASE_DIR / "output_120"
BSA_STATE_FILE = BASE_DIR / "bsa_posting_state.json"

DRIVE_SOURCE_URL = "https://drive.google.com/drive/folders/159JSn-9yYcOXP95tQal6AxDN8taEy8We?usp=sharing"
BSA_START_DATE = date(2027, 1, 1)  # Starts strictly on Jan 1, 2027 (IST)
DAILY_LIMIT = 1                     # Strictly 1 post per day
ACTIVE_START_MIN = 9 * 60           # 09:00 AM IST
ACTIVE_END_MIN = 22 * 60 + 30       # 10:30 PM IST


def _strip_html(text: str) -> str:
    return re.sub(r"<[^>]+>", "", str(text or "")).replace("&amp;", "&").strip()


def load_state() -> dict:
    if BSA_STATE_FILE.exists():
        st = json.loads(BSA_STATE_FILE.read_text(encoding="utf-8"))
        st.setdefault("current_index", 0)
        st.setdefault("posted", [])
        st.setdefault("linkedin_current_index", 0)
        st.setdefault("linkedin_posted", [])
        return st
    return {
        "series": "BSA 2023 (Evidence Law) — Sections 1 to 120",
        "source_drive_folder": DRIVE_SOURCE_URL,
        "start_date_ist": BSA_START_DATE.isoformat(),
        "posts_per_day": DAILY_LIMIT,
        "current_index": 0,
        "posted": [],
        "linkedin_current_index": 0,
        "linkedin_posted": [],
    }


def save_state(state: dict):
    BSA_STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")


def evaluate_bsa_gate(state: dict, total_posts: int, now_utc: datetime | None = None, force: bool = False) -> tuple[bool, str]:
    now_utc = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    now_ist = now_utc.astimezone(core.IST)
    today_ist = now_ist.date()

    idx = state.get("current_index", 0)
    if idx >= total_posts:
        return False, f"All {total_posts} BSA posts completed!"

    if force:
        return True, "Force mode enabled — bypassing start date and daily cap."

    if today_ist < BSA_START_DATE:
        days_until = (BSA_START_DATE - today_ist).days
        return False, f"Scheduled to start on {BSA_START_DATE.isoformat()} ({days_until} day(s) remaining). Today IST: {today_ist.isoformat()}."

    cur_min = now_ist.hour * 60 + now_ist.minute
    if not (ACTIVE_START_MIN <= cur_min <= ACTIVE_END_MIN):
        return False, f"Outside IST active window (09:00–22:30 IST). Current: {now_ist.strftime('%H:%M IST')}."

    posted_today = 0
    for entry in state.get("posted", []):
        dt = core._parse_entry_utc(entry)
        if dt and dt.astimezone(core.IST).date() == today_ist:
            posted_today += 1

    if posted_today >= DAILY_LIMIT:
        return False, f"Daily limit reached ({posted_today}/{DAILY_LIMIT} post today IST)."

    return True, f"Ready to publish BSA Section #{idx + 1} ({posted_today + 1}/{DAILY_LIMIT} today IST)."


def build_bsa_hashtags(post: dict, max_tags: int = 22) -> list[str]:
    sec = post["section_num"]
    iea = str(post.get("iea_label", ""))
    tags = [
        "#BharatiyaSakshyaAdhiniyam",
        "#BSA2023",
        f"#BSASection{sec}",
        "#IndianEvidenceAct",
        "#EvidenceLaw",
        "#IndianLaw",
        "#LinpaneLegalServices",
        "#LegalAwareness",
        "#AamJantaKeLiye",
        "#LawNotes",
        "#LawStudentsIndia",
        "#JudiciaryPrep",
        "#CriminalLaw",
        "#CivilLaw",
        "#KnowYourRights",
        "#LegalEducation",
        "#Advocate",
    ]
    m = re.search(r"(\d+[A-Z]?)", iea)
    if "OLD IEA" in iea.upper() and m:
        tags.append(f"#IEASection{m.group(1)}")
    if any(k in (post.get("official_title", "") + " " + post.get("subtitle", "")).lower() for k in ["electronic", "digital", "certificate"]):
        tags.extend(["#DigitalEvidence", "#CyberLawIndia"])
    tags.extend(["#NagpurLawyer", "#MaharashtraLegal", "#IPCtoBNS"])

    seen, out = set(), []
    for t in tags:
        clean = t.replace(" ", "")
        if clean.lower() not in seen:
            seen.add(clean.lower())
            out.append(clean)
    return out[:max_tags]


def format_bsa_instagram_caption(post: dict, total_posts: int = 120) -> str:
    sec = post["section_num"]
    h1 = _strip_html(post.get("headline_1", ""))
    h2 = _strip_html(post.get("headline_2", ""))
    official = post.get("official_title", "").strip()
    iea = post.get("iea_label", "").strip()
    note = _strip_html(post.get("footnote", "")).replace("Legal Note:", "").strip()

    lines = [
        f"⚖️ BSA 2023 (Evidence Law) • Section {sec}/{total_posts}",
        f"📌 {h1} {h2}".strip(),
    ]
    if iea:
        lines.append(f"🔄 {iea} | {official}")
    elif official:
        lines.append(f"📖 {official}")
    lines.extend(["━━━━━━━━━━━━━━━━━━━━", ""])

    for c in post.get("cards", []):
        lines.append(f"🔹 {c['badge']} — {c['title']}")
        lines.append(f"   {c['text']}")
        lines.append("")

    if note:
        lines.append(f"💡 {note}")
        lines.append("")

    lines.extend([
        "━━━━━━━━━━━━━━━━━━━━",
        "📌 Save this post for quick legal revision",
        "👥 Follow @linpane_legal_services for 1 daily Evidence Law guide",
        "🌐 linpanelegalservices.in",
        "",
        " ".join(build_bsa_hashtags(post, max_tags=22)),
    ])
    caption = "\n".join(lines)
    if len(caption) > 2150:
        caption = caption[:2140].rsplit(" ", 1)[0] + "…"
    return caption


def format_bsa_linkedin_commentary(post: dict, total_posts: int = 120) -> str:
    sec = post["section_num"]
    h1 = _strip_html(post.get("headline_1", ""))
    h2 = _strip_html(post.get("headline_2", ""))
    official = post.get("official_title", "").strip()
    iea = post.get("iea_label", "").strip()
    note = _strip_html(post.get("footnote", "")).replace("Legal Note:", "").strip()

    lines = [
        f"⚖️ Bharatiya Sakshya Adhiniyam (BSA), 2023 — Section {sec}/{total_posts}",
        f"{h1} {h2}".strip(),
        f"({iea} — {official})" if iea and official else official,
        "",
    ]
    for c in post.get("cards", []):
        lines.append(f"• {c['badge']} | {c['title']}: {c['text']}")
    lines.append("")
    if note:
        lines.append(f"Key Takeaway: {note}")
        lines.append("")
    tags = [t for t in build_bsa_hashtags(post, max_tags=14) if t.lower() not in ("#aamjantakeliye", "#nagpurlawyer")]
    lines.extend([
        "Follow Linpane Legal Services for daily simplified breakdowns of India's new criminal & evidence laws.",
        "linpanelegalservices.in",
        "",
        " ".join(tags),
    ])
    text = "\n".join(lines)
    return text[:2900] if len(text) > 2900 else text


def main(dry_run: bool = False, respect_schedule: bool = False, force: bool = False):
    now_utc = datetime.now(timezone.utc)
    now_ist = now_utc.astimezone(core.IST)

    print("=" * 64)
    print("  BSA 2023 Daily Auto-Poster (Instagram + LinkedIn • 1x Daily)")
    print(f"  Current Time:  {now_ist.strftime('%Y-%m-%d %H:%M:%S IST')}")
    print(f"  Start Date:    {BSA_START_DATE.isoformat()} (1 post / day)")
    print(f"  Drive Source:  {DRIVE_SOURCE_URL}")
    print("=" * 64)

    posts = json.loads(BSA_POSTS_FILE.read_text(encoding="utf-8"))["posts"]
    state = load_state()
    total = len(posts)
    idx = state["current_index"]

    print(f"[Status] Progress: {idx}/{total} published | {max(0, total - idx)} remaining")
    should_post, reason = evaluate_bsa_gate(state, total, now_utc=now_utc, force=force)
    print(f"[Gate] {reason}")

    if respect_schedule and not should_post:
        print("[Gate] Skipping this tick.")
        return

    if idx >= total:
        print("[!] All 120 BSA posts published!")
        return

    post = posts[idx]
    file_name = f"{post['file']}.jpg"
    img_path = BSA_OUTPUT_DIR / file_name
    img_url = f"https://raw.githubusercontent.com/{core.GITHUB_REPO}/main/bsa/output_120/{file_name}"
    if not img_path.exists():
        raise FileNotFoundError(f"Missing BSA image: {img_path}")

    ig_caption = format_bsa_instagram_caption(post, total_posts=total)
    li_text = format_bsa_linkedin_commentary(post, total_posts=total)

    print(f"\n[+] Next: {file_name} (BSA Sec. {post['section_num']} • {post['theme']})")
    if dry_run:
        print(f"[DRY RUN] Local file: {img_path.name} ({img_path.stat().st_size // 1024} KB)")
        print(f"[DRY RUN] IG length:  {len(ig_caption)} / 2200 chars")
        print(f"[DRY RUN] LI length:  {len(li_text)} / 3000 chars")
        print("\n--- INSTAGRAM CAPTION PREVIEW ---\n" + ig_caption)
        print("\n--- LINKEDIN PREVIEW ---\n" + li_text)
        try:
            core.verify_instagram_connection()
            if core.ENABLE_LINKEDIN:
                core.verify_linkedin_connection()
        except Exception as e:
            print(f"[DRY RUN] Connection warning: {e}")
        return

    # 1. Publish to Instagram Feed
    core.verify_instagram_connection()
    core.verify_remote_image(img_url, f"BSA Feed {file_name}")
    pub_res = core.publish_bns_post(img_url, ig_caption)
    pub_id = pub_res.get("id", "unknown")

    done_utc = datetime.now(timezone.utc)
    done_ist = done_utc.astimezone(core.IST)
    state["current_index"] = idx + 1
    state["posted"].append({
        "index": idx,
        "section": post["section_num"],
        "file": file_name,
        "theme": post["theme"],
        "published_id": pub_id,
        "time": done_ist.strftime("%Y-%m-%d %H:%M:%S IST"),
        "time_utc": done_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
    })
    save_state(state)
    print(f"[+] Instagram BSA Progress Saved! ({state['current_index']}/{total})")

    # 2. Mirror to LinkedIn (fault-isolated so IG progress is always safe)
    if core.ENABLE_LINKEDIN:
        try:
            li_author = core.verify_linkedin_connection()
            li_title = f"BSA 2023 Evidence Law — Section {post['section_num']}/{total}"
            li_res = core.publish_linkedin_post(li_author, img_path, li_text, li_title)
            state["linkedin_current_index"] = idx + 1
            state["linkedin_posted"].append({
                "index": idx,
                "section": post["section_num"],
                "file": file_name,
                "post_urn": li_res.get("id"),
                "image_urn": li_res.get("image_urn"),
                "url": li_res.get("url"),
                "time": done_ist.strftime("%Y-%m-%d %H:%M:%S IST"),
                "time_utc": done_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            })
            save_state(state)
            print(f"[+] LinkedIn BSA Progress Saved! ({state['linkedin_current_index']}/{total})")
        except Exception as e:
            print(f"[-] Warning: LinkedIn mirroring failed (Instagram succeeded): {e}")


if __name__ == "__main__":
    main(
        dry_run="--dry-run" in sys.argv,
        respect_schedule="--respect-schedule" in sys.argv,
        force="--force" in sys.argv,
    )
