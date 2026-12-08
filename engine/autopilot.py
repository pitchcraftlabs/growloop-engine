"""GrowLoop Autopilot — runs daily on GitHub Actions.

1. Tracks growth (followers) + recent post performance.
2. Keeps the next 7 days filled: researches topics with Gemini (free), writes
   brand-voice content, renders carousels / posts / reels in the Pitchcraft Labs style,
   and adds them to queue/ for publish.py to post on time.
Safe by design: official API only, max 1 post a day, original content, no bots.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import brand  # noqa: E402
from common import (IST, AIError, IGError, gemini_json, graph, iso, log, now, parse, path,  # noqa: E402
                    read_json, write_json)

SETTINGS_DEFAULT = {
    "enabled": True,
    "posts_per_week": 5,
    "post_time_ist": "19:30",
    "days": ["Mon", "Tue", "Thu", "Fri", "Sat"],
    "voiceover": True,
}
DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
FORMAT_CYCLE = ["reel", "carousel", "reel", "carousel", "post"]

BRAND_BRIEF = """
BRAND: Pitchcraft Labs (@pitchcraftlabs) — an independent app & game studio from India.
Tagline: "We craft apps & games, block by block." / "Small studio. Serious craft."
Promise: privacy by default, light & fast on budget phones, free & fair (ads never block you).
VOICE: English. Friendly, confident, plainspoken. Short punchy lines. No hype, no clickbait, no fake numbers.
AUDIENCE: mobile gamers and everyday Android app users (mostly India, 16-30).
WEBSITE: pitchcraftlabs.github.io — beta signups: "link in bio".

APPS (only use these facts, never invent features):
- sparkchain — Spark Chain: puzzle game, coming soon (closed beta). One tap, endless chain reactions.
  Hundreds of hand-tuned levels, 8 worlds; mirrors, portals & star bombs; leaderboards with Google Play Games;
  plays offline, no account needed.
- hillrush — Hill Rush: racing/physics game, coming soon (beta). Real physics on every slope, original handcrafted
  levels, fresh sound effects & music, leaderboards.
- kriya — KRIYA: productivity voice assistant app, coming soon (beta). "Wake up KRIYA" hands-free, voice lock
  (only your voice), Gujarati/Hindi/English & more, clean and ad-free.
- maarutankaria — Maaru Tankaria: social/community app for Tankaria village, LIVE on Google Play. Village notices &
  announcements, masjid & janaza updates, Tankaria Bazar marketplace, community chat & directory.
Beta process: send your Gmail (link in bio) -> get the Google Play invite -> play free & give feedback.

CONTENT PILLARS (mix them):
1. Gamer tips & tricks (puzzle, racing, mobile gaming habits) — save-worthy, practical.
2. Phone/app tips for everyday users (privacy, battery, storage, productivity, voice assistants).
3. Behind the scenes of an indie studio (how games are designed, level design, testing, launch) — honest, human.
4. App/game spotlights (max 1 in 4 posts) — always tied to value, never a hard sell.
5. Community / engagement (this-or-that, polls, "which should we build next") — invites real comments.
RULES: No made-up statistics or studies. No "follow for follow", no giveaways, no engagement bait like
"comment YES". Every piece must teach, entertain or start a real conversation. Original wording, no copying.
"""

FORMAT_SPEC = {
    "carousel": """{"format":"carousel","pillar":"...","topic":"short topic id",
 "tag":"2-3 word pill e.g. SAVE THIS","title":"cover headline WITHOUT the highlight (max 7 words)",
 "highlight":"2-4 word ending shown in colour, ends with a full stop","highlight_color":"amber|pink|green|violet",
 "subtitle":"one short line (max 9 words)",
 "slides":[{"label":"e.g. TRICK 1","title":"max 5 words","body":"max 22 words, 1-2 sentences",
            "tip_label":"TRY IT|EXAMPLE|PRO MOVE","tip":"max 16 words"}],   // 4 or 5 slides
 "cta":{"tag":"2 words","title":"max 4 words","highlight":"max 3 words","highlight_color":"pink|amber|green",
        "app":"sparkchain|hillrush|kriya|maarutankaria|none",
        "items":["Save this post for later","Send it to a <who> friend","Follow @pitchcraftlabs for more"]},
 "caption":"...","hashtags":["#...", "... 3 to 5"]}""",
    "reel": """{"format":"reel","pillar":"...","topic":"short topic id",
 "scenes":[{"tag":"optional 1-3 word pill (first scene only)","text":"max 7 words","highlight":"max 4 words in colour",
            "color":"amber|pink|green|violet","app":"optional app key only in last scene if relevant",
            "voice":"what the voiceover says, natural spoken English, max 18 words"}],   // 4 to 6 scenes, ~20-30 s total
 "caption":"...","hashtags":["#...", "... 3 to 5"]}
 First scene = a scroll-stopping hook in under 2 seconds. Last scene = soft CTA (save/share/follow or beta).""",
    "post": """EITHER a spotlight:
 {"format":"spotlight","pillar":"spotlight","topic":"...","app":"sparkchain|hillrush|kriya|maarutankaria",
  "title":"max 4 words","highlight":"max 5 words","features":["4 items, max 7 words each, ONLY from the facts"],
  "caption":"...","hashtags":[...]}
 OR an engagement question:
 {"format":"question","pillar":"community","topic":"...","tag":"YOU DECIDE","title":"max 5 words",
  "highlight":"max 3 words, ends with ?","options":[{"label":"max 2 words","sub":"1-2 words","app":"optional app key"},
  {"label":"...","sub":"...","app":"..."}],"footer_line":"max 7 words","caption":"...","hashtags":[...]}""",
}

CAPTION_RULES = """CAPTION: 3-7 short lines in brand voice. Line 1 = hook. Add value or context, then ONE natural CTA
(save / send to a friend / tell us in comments / beta link in bio). No emoji spam (max 3). Hashtags separate, 3-5,
relevant and specific (e.g. #puzzlegames #indiegamedev #androidapps #mobilegaming #gamedev)."""


# ---------------- settings & growth ----------------

def settings() -> dict:
    s = dict(SETTINGS_DEFAULT)
    s.update(read_json(path("state", "autopilot.json"), {}))
    return s


def track_growth() -> list[dict]:
    """Daily follower snapshot + recent post engagement (basic permissions only)."""
    uid = os.environ.get("IG_USER_ID", "")
    growth = read_json(path("state", "growth.json"), [])
    try:
        me = graph("GET", uid, fields="username,followers_count,media_count")
        today = now().astimezone(IST).strftime("%Y-%m-%d")
        growth = [g for g in growth if g.get("date") != today]
        growth.append({"date": today, "followers": me.get("followers_count"), "posts": me.get("media_count")})
        write_json(path("state", "growth.json"), growth[-400:])
        log(f"@{me.get('username')}: {me.get('followers_count')} followers")
    except IGError as e:
        log("Growth snapshot failed:", e)

    perf = []
    try:
        media = graph("GET", f"{uid}/media", limit=30,
                      fields="id,caption,media_product_type,media_type,timestamp,like_count,comments_count,permalink")
        for m in media.get("data", []):
            item = {
                "id": m["id"], "type": m.get("media_product_type") or m.get("media_type"),
                "date": m.get("timestamp", "")[:10], "likes": m.get("like_count", 0),
                "comments": m.get("comments_count", 0), "permalink": m.get("permalink"),
                "caption": (m.get("caption") or "").split("\n")[0][:120],
            }
            try:  # needs instagram_manage_insights; skipped quietly if not granted
                ins = graph("GET", f"{m['id']}/insights", metric="reach,saved,shares")
                for row in ins.get("data", []):
                    item[row["name"]] = (row.get("values") or [{}])[0].get("value", row.get("total_value", {}).get("value"))
            except IGError:
                pass
            item["score"] = (item["likes"] or 0) + 3 * (item["comments"] or 0) + 4 * (item.get("saved") or 0) \
                + 5 * (item.get("shares") or 0)
            perf.append(item)
        write_json(path("state", "performance.json"), perf)
    except IGError as e:
        log("Performance fetch failed:", e)
    return perf


# ---------------- planning ----------------

def slot_times(s: dict, days_ahead: int = 7) -> list[dt.datetime]:
    hh, mm = (int(x) for x in s["post_time_ist"].split(":"))
    days = [d for d in s["days"] if d in DAY_NAMES][: max(1, min(7, int(s["posts_per_week"])))]
    out = []
    start = now().astimezone(IST)
    for k in range(days_ahead):
        day = (start + dt.timedelta(days=k)).replace(hour=hh, minute=mm, second=0, microsecond=0)
        if DAY_NAMES[day.weekday()] in days and day > start + dt.timedelta(hours=2):
            out.append(day.astimezone(dt.timezone.utc))
    return out


def queued_times() -> list[dt.datetime]:
    import glob
    import json
    times = []
    for f in glob.glob(path("queue", "*.json")):
        try:
            with open(f, encoding="utf-8") as fh:
                p = json.load(fh)
            if p.get("status") in ("QUEUED", "PUBLISHED") and (t := parse(p.get("scheduled_at"))):
                times.append(t)
        except (OSError, ValueError):
            pass
    return times


def history() -> list[dict]:
    return read_json(path("state", "history.json"), [])


def plan(formats: list[str], perf: list[dict]) -> list[dict]:
    hist = history()[-40:]
    recent_topics = "\n".join(f"- {h.get('date')}: [{h.get('format')}] {h.get('topic')}" for h in hist) or "- none yet"
    best = sorted(perf, key=lambda x: x.get("score", 0), reverse=True)
    perf_txt = "\n".join(
        f"- {p['date']} {p['type']}: score {p['score']} (likes {p['likes']}, comments {p['comments']}"
        f"{', saves ' + str(p['saved']) if p.get('saved') is not None else ''}) — \"{p['caption']}\""
        for p in best[:6]) or "- no data yet (new account)"
    weak = "\n".join(f"- {p['type']}: \"{p['caption']}\" (score {p['score']})" for p in best[-3:]) if len(best) > 6 else ""

    specs = "\n\n".join(f"FORMAT {f.upper()}:\n{FORMAT_SPEC['post' if f == 'post' else f]}"
                        for f in dict.fromkeys(formats))
    prompt = f"""Plan and fully write the next {len(formats)} Instagram pieces for Pitchcraft Labs, in this exact order of
formats: {', '.join(formats)}.

What worked best recently (do more of what drives saves, shares and comments):
{perf_txt}
{('Weakest recent posts (avoid repeating their angle):' + chr(10) + weak) if weak else ''}

Already posted / planned topics (DO NOT repeat these topics or angles):
{recent_topics}

Today is {now().astimezone(IST).strftime('%A %d %B %Y')} (India). Use timely angles only if clearly relevant.

Return a JSON object: {{"items":[ ...exactly {len(formats)} items in the order above... ]}} following these specs:

{specs}

{CAPTION_RULES}
Keep every text field within its word limit — they are rendered on fixed-size designs."""
    system = "You are the social media lead for an indie app & game studio. You write original, useful, " \
             "brand-safe content that grows a real audience organically.\n" + BRAND_BRIEF
    data = gemini_json(system, prompt)
    items = data.get("items", data if isinstance(data, list) else [])
    if not isinstance(items, list) or not items:
        raise AIError("Gemini returned no items")
    return items[: len(formats)]


# ---------------- rendering ----------------

def _clean(s, n=300) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s[:n]


def _caption(item: dict) -> str:
    cap = str(item.get("caption", "")).strip()
    tags = [t if t.startswith("#") else "#" + t for t in (item.get("hashtags") or [])][:5]
    tags = [re.sub(r"[^#\w]", "", t) for t in tags if len(t) > 1]
    return (cap + ("\n\n" + " ".join(tags) if tags else ""))[:2150]


def render(item: dict, media_dir: str) -> tuple[str, list[str]]:
    """Returns (media_type for the API, filenames)."""
    fmt = (item.get("format") or "").lower()
    stem = uuid.uuid4().hex[:12]
    os.makedirs(media_dir, exist_ok=True)

    if fmt == "carousel":
        slides = item.get("slides") or []
        if len(slides) < 2:
            raise ValueError("carousel needs slides")
        cta = item.get("cta") or {}
        if cta.get("app") not in brand.APPS:
            cta["app"] = None
        item["cta"] = cta
        files = brand.carousel(item, os.path.join(media_dir, stem))
        return "CAROUSEL", [os.path.basename(f) for f in files]

    if fmt == "reel":
        import media
        scenes = [s for s in (item.get("scenes") or []) if s.get("text") or s.get("highlight")][:6]
        if len(scenes) < 3:
            raise ValueError("reel needs scenes")
        for s in scenes:
            if s.get("app") not in brand.APPS:
                s.pop("app", None)
        out = os.path.join(media_dir, f"{stem}.mp4")
        media.make_reel(scenes, out, voice=settings().get("voiceover", True))
        return "REELS", [os.path.basename(out)]

    if fmt == "spotlight":
        if item.get("app") not in brand.APPS:
            raise ValueError("unknown app")
        out = brand.spotlight(item, os.path.join(media_dir, f"{stem}.jpg"))
        return "IMAGE", [os.path.basename(out)]

    if fmt == "question":
        for o in item.get("options") or []:
            if o.get("app") not in brand.APPS:
                o.pop("app", None)
        out = brand.question(item, os.path.join(media_dir, f"{stem}.jpg"))
        return "IMAGE", [os.path.basename(out)]

    # fallback: simple tip post
    out = brand.tip_post(item, os.path.join(media_dir, f"{stem}.jpg"))
    return "IMAGE", [os.path.basename(out)]


def main() -> int:
    s = settings()
    try:
        perf = track_growth() if os.environ.get("IG_ACCESS_TOKEN") else []
    except Exception as e:  # noqa: BLE001
        log("Growth tracking skipped:", e)
        perf = []
    if not s.get("enabled", True):
        log("Autopilot is OFF (state/autopilot.json) — only growth tracked")
        return 0

    taken = queued_times()
    missing = [t for t in slot_times(s) if not any(abs((t - q).total_seconds()) < 3 * 3600 for q in taken)]
    if not missing:
        log("Next 7 days already planned")
        return 0

    hist = history()
    start_idx = len(hist)
    formats = [FORMAT_CYCLE[(start_idx + i) % len(FORMAT_CYCLE)] for i in range(len(missing))]
    log(f"Planning {len(missing)} new pieces: {formats}")
    made, errors = 0, []
    for when, fmt in zip(missing, formats):
        try:
            item = plan([fmt], perf)[0]
        except Exception as e:  # noqa: BLE001  (AI error, timeout, bad JSON...)
            log(f"Planning failed for {fmt}: {e}")
            errors.append(f"plan {fmt}: {e}")
            if "key problem" in str(e) or "missing" in str(e):
                break
            continue
        try:
            media_type, files = render(item, path("media"))
        except Exception as e:  # noqa: BLE001
            log(f"Render failed for {fmt}: {e}")
            errors.append(f"render {fmt}: {e}")
            continue
        pid = "a" + now().strftime("%Y%m%d%H%M%S") + uuid.uuid4().hex[:4]
        write_json(path("queue", f"{pid}.json"), {
            "id": pid, "media_type": media_type, "media_files": files, "caption": _caption(item),
            "share_to_feed": True, "scheduled_at": iso(when), "status": "QUEUED", "attempts": 0,
            "created_at": iso(now()), "source": "autopilot", "format": item.get("format"),
            "topic": _clean(item.get("topic"), 80), "pillar": _clean(item.get("pillar"), 40),
        })
        hist.append({"date": when.astimezone(IST).strftime("%Y-%m-%d"), "format": item.get("format"),
                     "topic": _clean(item.get("topic") or item.get("title"), 80)})
        made += 1
        write_json(path("state", "history.json"), hist[-200:])
        log(f"Queued {media_type} for {when.astimezone(IST):%a %d %b %H:%M} IST — {item.get('topic')}")
    write_json(path("state", "last_run.json"), {"at": iso(now()), "created": made, "errors": errors[:5]})
    log(f"Done: {made} new pieces, {len(errors)} errors")
    return 0 if made or not errors else 1  # red run in Actions if nothing could be created


if __name__ == "__main__":
    sys.exit(main())
