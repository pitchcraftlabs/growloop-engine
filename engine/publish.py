"""GrowLoop Engine - runs on GitHub Actions every ~10 minutes (free, 24/7).

Reads queue/*.json, publishes due posts with the official Instagram Graph API
(Unified login token), updates each post's status and deletes published media.
Standard library only - no pip install needed.
"""

import datetime as dt
import glob
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API_VERSION = os.environ.get("IG_API_VERSION", "v24.0")
GRAPH = os.environ.get("GRAPH_BASE", f"https://graph.facebook.com/{API_VERSION}")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import clean_token, describe_token  # noqa: E402

TOKEN = clean_token(os.environ.get("IG_ACCESS_TOKEN"))
IG_USER_ID = "".join((os.environ.get("IG_USER_ID") or "").split())
REPO = os.environ.get("GITHUB_REPOSITORY", "")  # owner/name, set by GitHub
ROOT = os.environ.get("ENGINE_ROOT", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

MAX_POSTS_PER_DAY = int(os.environ.get("MAX_POSTS_PER_DAY", "25"))  # IG limit is 100/24h
MAX_ATTEMPTS = 3
MEDIA_WAIT_SECONDS = int(os.environ.get("MEDIA_WAIT_SECONDS", "240"))
VIDEO_EXT = (".mp4", ".mov", ".m4v")


class IGError(Exception):
    pass


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def iso(t: dt.datetime) -> str:
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse(s: str | None) -> dt.datetime | None:
    if not s:
        return None
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(dt.timezone.utc)


def log(*a):
    print(f"[{iso(now())}]", *a, flush=True)


# ---------------- media URLs ----------------

def media_base() -> str:
    if os.environ.get("MEDIA_BASE_URL"):
        return os.environ["MEDIA_BASE_URL"].rstrip("/") + "/"
    owner, name = REPO.split("/", 1)
    if name.lower() == f"{owner.lower()}.github.io":
        return f"https://{owner.lower()}.github.io/media/"
    return f"https://{owner.lower()}.github.io/{name}/media/"


def media_url(filename: str) -> str:
    return media_base() + urllib.parse.quote(filename)


def url_ready(url: str) -> bool:
    try:
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


def wait_for_media(files: list[str]) -> bool:
    """GitHub Pages needs ~1 minute to publish a freshly uploaded file."""
    deadline = time.time() + MEDIA_WAIT_SECONDS
    pending = list(files)
    while pending and time.time() < deadline:
        pending = [f for f in pending if not url_ready(media_url(f))]
        if pending:
            time.sleep(15)
    return not pending


# ---------------- Graph API ----------------

def graph(method: str, path: str, **params) -> dict:
    params["access_token"] = TOKEN
    data = urllib.parse.urlencode(params).encode()
    url = f"{GRAPH}/{path}"
    if method == "GET":
        req = urllib.request.Request(f"{url}?{data.decode()}")
    else:
        req = urllib.request.Request(url, data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read().decode())
    except (TimeoutError, ConnectionError) as e:
        raise IGError(f"Instagram timeout: {e}") from None
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        try:
            err = json.loads(body).get("error", {})
            msg = err.get("error_user_msg") or err.get("message") or body
            raise IGError(f"{msg} (code {err.get('code')})") from None
        except ValueError:
            raise IGError(f"HTTP {e.code}: {body[:300]}") from None
    except (urllib.error.URLError, OSError) as e:
        raise IGError(f"Instagram not reachable: {e}") from None


def wait_container(cid: str, timeout_s: int = 600) -> None:
    waited = 0
    while waited < timeout_s:
        st = graph("GET", cid, fields="status_code,status")
        code = st.get("status_code")
        if code in ("FINISHED", "PUBLISHED"):
            return
        if code in ("ERROR", "EXPIRED"):
            raise IGError(f"Media processing {code}: {st.get('status')}")
        time.sleep(10)
        waited += 10
    raise IGError("Media processing timed out")


def publish(post: dict) -> tuple[str, str | None]:
    files = post["media_files"]
    caption = post.get("caption", "")
    t = post["media_type"]
    if t == "IMAGE":
        cid = graph("POST", f"{IG_USER_ID}/media", image_url=media_url(files[0]), caption=caption)["id"]
        wait_container(cid, 120)
    elif t == "REELS":
        cid = graph(
            "POST", f"{IG_USER_ID}/media", media_type="REELS", video_url=media_url(files[0]),
            caption=caption, share_to_feed="true" if post.get("share_to_feed", True) else "false",
        )["id"]
        wait_container(cid)
    elif t == "CAROUSEL":
        children = []
        for f in files:
            if f.lower().endswith(VIDEO_EXT):
                c = graph("POST", f"{IG_USER_ID}/media", media_type="VIDEO", video_url=media_url(f),
                          is_carousel_item="true")["id"]
                wait_container(c)
            else:
                c = graph("POST", f"{IG_USER_ID}/media", image_url=media_url(f), is_carousel_item="true")["id"]
            children.append(c)
        cid = graph("POST", f"{IG_USER_ID}/media", media_type="CAROUSEL",
                    children=",".join(children), caption=caption)["id"]
        wait_container(cid, 180)
    else:
        raise IGError(f"Unknown media type {t}")
    media_id = graph("POST", f"{IG_USER_ID}/media_publish", creation_id=cid)["id"]
    try:
        link = graph("GET", media_id, fields="permalink").get("permalink")
    except IGError:
        link = None
    return media_id, link


# ---------------- queue ----------------

def load_queue() -> list[tuple[str, dict]]:
    out = []
    for path in sorted(glob.glob(os.path.join(ROOT, "queue", "*.json"))):
        try:
            with open(path, encoding="utf-8") as f:
                out.append((path, json.load(f)))
        except (OSError, ValueError) as e:
            log("Skipping unreadable", path, e)
    return out


def save(path: str, post: dict) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(post, f, ensure_ascii=False, indent=2)


def delete_media(files: list[str]) -> None:
    for f in files:
        p = os.path.join(ROOT, "media", os.path.basename(f))
        if os.path.exists(p):
            os.remove(p)


def heartbeat(stats: dict) -> None:
    """Commit at most once a day so GitHub never disables the schedule for inactivity."""
    path = os.path.join(ROOT, "state", "heartbeat.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path, encoding="utf-8") as f:
            last = json.load(f).get("date")
    except (OSError, ValueError):
        last = None
    today = now().strftime("%Y-%m-%d")
    if last != today:
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"date": today, "at": iso(now()), **stats}, f, indent=2)


def main() -> int:
    if not TOKEN or not IG_USER_ID:
        log("ERROR: IG_ACCESS_TOKEN / IG_USER_ID secrets missing")
        return 1
    log("Token check:", describe_token(os.environ.get("IG_ACCESS_TOKEN")))
    queue = load_queue()
    t_now = now()
    published_24h = sum(
        1 for _, p in queue
        if p.get("status") == "PUBLISHED" and (parse(p.get("published_at")) or t_now) > t_now - dt.timedelta(hours=24)
    )
    due = sorted(
        [(path, p) for path, p in queue
         if p.get("status") == "QUEUED" and (parse(p.get("scheduled_at")) or t_now) <= t_now],
        key=lambda x: x[1].get("scheduled_at", ""),
    )
    log(f"{len(queue)} posts in queue, {len(due)} due, {published_24h} published in last 24h")

    done = 0
    for path, post in due[:5]:
        if published_24h >= MAX_POSTS_PER_DAY:
            log("Daily safety cap reached - holding the rest")
            break
        if not wait_for_media(post.get("media_files", [])):
            log(f"Post {post.get('id')}: media not live on GitHub Pages yet, will retry next run")
            continue
        post["attempts"] = int(post.get("attempts", 0)) + 1
        try:
            media_id, link = publish(post)
            post.update(status="PUBLISHED", ig_media_id=media_id, permalink=link,
                        published_at=iso(now()), error=None)
            delete_media(post.get("media_files", []))
            published_24h += 1
            done += 1
            log(f"Post {post.get('id')} published -> {link or media_id}")
        except Exception as e:  # noqa: BLE001
            post["error"] = str(e)[:800]
            if "code 190" in str(e) or "access token" in str(e).lower():
                post["attempts"] -= 1  # account/token problem, not this post's fault
                post["error"] = "Instagram token problem: " + str(e)[:300]
                save(path, post)
                log("STOPPING: Instagram rejected the access token —", e)
                log("Fix: GitHub repo -> Settings -> Secrets -> Actions -> IG_ACCESS_TOKEN (paste only the token)")
                return 1
            if post["attempts"] < MAX_ATTEMPTS:
                post["scheduled_at"] = iso(now() + dt.timedelta(minutes=10 * post["attempts"]))
                log(f"Post {post.get('id')} failed (attempt {post['attempts']}), retrying later: {e}")
            else:
                post["status"] = "FAILED"
                log(f"Post {post.get('id')} FAILED: {e}")
        save(path, post)

    heartbeat({"queued": sum(1 for _, p in queue if p.get("status") == "QUEUED"), "published_this_run": done})
    return 0


if __name__ == "__main__":
    sys.exit(main())
