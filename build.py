"""Builds a simple, large-print news + video feed page from sources.json.

Standard library only. Output: site/index.html
Optional environment variables:
  YT_API_KEY                      YouTube Data API key (used if YouTube RSS fails)
  REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET   enables Reddit sources
"""
import base64
import html
import json
import os
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).parent
BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
REDDIT_UA = "python:family-news-feed:v1.0 (personal reader)"
warnings = []


def fetch(url, ua=BROWSER_UA, headers=None, data=None, timeout=20):
    h = {"User-Agent": ua, "Accept-Language": "en-US,en;q=0.9"}
    h.update(headers or {})
    req = urllib.request.Request(url, headers=h, data=data)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")


def local(tag):
    return tag.rsplit("}", 1)[-1]


def child(el, name):
    for c in el:
        if local(c.tag) == name:
            return c
    return None


def text(el, name):
    c = child(el, name)
    return (c.text or "").strip() if c is not None and c.text else ""


def parse_date(s):
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s)
    except Exception:
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except Exception:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc)


def clean(s, n=220):
    s = html.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + "…"


def find_image(el):
    for c in el.iter():
        t = local(c.tag)
        if t in ("thumbnail", "content") and c.get("url") and (c.get("medium", "image") == "image" or t == "thumbnail"):
            return c.get("url")
        if t == "enclosure" and (c.get("type") or "").startswith("image") and c.get("url"):
            return c.get("url")
    m = re.search(r'<img[^>]+src="([^"]+)"', text(el, "description") + text(el, "encoded"))
    return html.unescape(m.group(1)) if m else ""


def parse_feed(xml_text):
    root = ET.fromstring(xml_text.encode("utf-8"))
    out = []
    for el in root.iter():
        t = local(el.tag)
        if t == "item":  # RSS
            src = child(el, "source")
            out.append({
                "title": text(el, "title"),
                "link": text(el, "link"),
                "date": parse_date(text(el, "pubDate") or text(el, "date")),
                "summary": text(el, "description"),
                "image": find_image(el),
                "publisher": (src.text or "").strip() if src is not None and src.text else "",
            })
        elif t == "entry":  # Atom
            link = ""
            for c in el:
                if local(c.tag) == "link" and c.get("rel", "alternate") == "alternate":
                    link = c.get("href", "")
            out.append({
                "title": text(el, "title"),
                "link": link,
                "date": parse_date(text(el, "published") or text(el, "updated")),
                "summary": text(el, "summary") or text(el, "content"),
                "image": find_image(el),
                "publisher": "",
                "video_id": text(el, "videoId"),
            })
    return out


# ---------- YouTube ----------

def resolve_channel_id(channel):
    if channel.startswith("UC") and len(channel) == 24:
        return channel
    url = channel if channel.startswith("http") else f"https://www.youtube.com/{channel.lstrip('/')}"
    page = fetch(url)
    m = re.search(r'"externalId":"(UC[\w-]{22})"', page) or re.search(r'channel_id=(UC[\w-]{22})', page)
    if not m:
        raise ValueError(f"could not find channel id for {channel}")
    return m.group(1)


def youtube_videos(ch):
    cid = resolve_channel_id(ch["channel"])
    # 1) Official RSS feed
    try:
        items = parse_feed(fetch(f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}"))
        if items:
            return items
    except Exception:
        pass
    # 2) YouTube Data API (if a key is configured)
    key = os.environ.get("YT_API_KEY")
    if key:
        pl = "UU" + cid[2:]
        data = json.loads(fetch("https://www.googleapis.com/youtube/v3/playlistItems?" + urllib.parse.urlencode(
            {"part": "snippet", "playlistId": pl, "maxResults": 10, "key": key})))
        return [{
            "title": it["snippet"]["title"],
            "video_id": it["snippet"]["resourceId"]["videoId"],
            "link": "https://www.youtube.com/watch?v=" + it["snippet"]["resourceId"]["videoId"],
            "date": parse_date(it["snippet"]["publishedAt"]),
            "summary": it["snippet"].get("description", ""),
            "image": "", "publisher": "",
        } for it in data.get("items", [])]
    # 3) Read the channel's Videos page
    page = fetch(f"https://www.youtube.com/channel/{cid}/videos")
    m = re.search(r"var ytInitialData\s*=\s*(\{.*?\});</script>", page, re.S)
    if not m:
        raise ValueError("videos page unreadable")
    items, seen = [], set()

    def walk(o):
        if isinstance(o, dict):
            lv = o.get("lockupViewModel")
            if lv and lv.get("contentType") == "LOCKUP_CONTENT_TYPE_VIDEO" and lv.get("contentId") not in seen:
                vid = lv["contentId"]
                seen.add(vid)
                md = lv.get("metadata", {}).get("lockupMetadataViewModel", {})
                ago = ""
                for row in md.get("metadata", {}).get("contentMetadataViewModel", {}).get("metadataRows", []):
                    for part in row.get("metadataParts", []):
                        label = part.get("accessibilityLabel") or part.get("text", {}).get("content", "")
                        if "ago" in label:
                            ago = label
                items.append({
                    "title": md.get("title", {}).get("content", ""), "video_id": vid,
                    "link": "https://www.youtube.com/watch?v=" + vid, "date": None, "ago": ago,
                    "summary": "", "image": "", "publisher": "",
                })
            vr = o.get("videoRenderer")
            if vr and vr.get("videoId") not in seen:
                seen.add(vr["videoId"])
                title = "".join(r.get("text", "") for r in vr.get("title", {}).get("runs", []))
                items.append({
                    "title": title, "video_id": vr["videoId"],
                    "link": "https://www.youtube.com/watch?v=" + vr["videoId"],
                    "date": None, "ago": vr.get("publishedTimeText", {}).get("simpleText", ""),
                    "summary": "", "image": "", "publisher": "",
                })
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(json.loads(m.group(1)))
    return items[:10]


def youtube_shorts(ch):
    """Reads a channel's Shorts tab. YouTube doesn't list upload dates there; items come newest first."""
    cid = resolve_channel_id(ch["channel"])
    page = fetch(f"https://www.youtube.com/channel/{cid}/shorts")
    m = re.search(r"var ytInitialData\s*=\s*(\{.*?\});</script>", page, re.S)
    if not m:
        return []
    items, seen = [], set()

    def walk(o):
        if isinstance(o, dict):
            s = o.get("shortsLockupViewModel")
            if s:
                ep = s.get("onTap", {}).get("innertubeCommand", {}).get("reelWatchEndpoint", {})
                vid = ep.get("videoId")
                if vid and vid not in seen:
                    seen.add(vid)
                    title = s.get("overlayMetadata", {}).get("primaryText", {}).get("content", "")
                    if not title:
                        title = re.sub(r",\s*[\d.,]+\s*\w*\s*views?.*$", "", s.get("accessibilityText", ""))
                    items.append({"title": title, "video_id": vid})
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(json.loads(m.group(1)))
    return items


def video_date(video_id):
    """Exact upload time from the video's own page (the channel pages only say '1 day ago')."""
    try:
        page = fetch(f"https://www.youtube.com/shorts/{video_id}")
        m = re.search(r'"(?:publishDate|uploadDate)":"([^"]+)"', page)
        return parse_date(m.group(1)) if m else None
    except Exception:
        return None


def ago_to_date(ago, now):
    """Turns YouTube's '3 days ago' into an approximate timestamp for sorting."""
    m = re.search(r"(\d+)\s+(second|minute|hour|day|week|month|year)", ago or "")
    if not m:
        return None
    secs = {"second": 1, "minute": 60, "hour": 3600, "day": 86400, "week": 604800,
            "month": 2592000, "year": 31536000}[m.group(2)]
    return datetime.fromtimestamp(now.timestamp() - int(m.group(1)) * secs, timezone.utc)


# ---------- Reddit ----------

_reddit_token = None
_archive_lock = threading.Lock()


def reddit_archive(sub, min_score):
    """Reddit blocks anonymous requests, so read the public Arctic Shift archive instead.
    Its scores fill in after about a day, so this shows each subreddit's best posts of the last two days."""
    url = "https://arctic-shift.photon-reddit.com/api/posts/search?" + urllib.parse.urlencode({
        "subreddit": sub, "after": "2d", "limit": 100, "sort": "desc",
        "fields": "id,title,score,created_utc,over_18"})
    with _archive_lock:  # the archive rate-limits, so one request at a time
        for attempt in range(3):
            try:
                data = json.loads(fetch(url, timeout=40))
                break
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(3 * (attempt + 1))
        time.sleep(1)
    posts = [p for p in data.get("data") or [] if not p.get("over_18") and (p.get("score") or 0) >= min_score]
    posts.sort(key=lambda p: p.get("score") or 0, reverse=True)
    out = []
    for p in posts[:15]:
        thumb = ""
        out.append({
            "title": html.unescape(p["title"]), "link": f"https://www.reddit.com/r/{sub}/comments/{p['id']}/",
            "date": datetime.fromtimestamp(float(p["created_utc"]), timezone.utc),
            "summary": "", "image": thumb if thumb.startswith("http") else "",
            "publisher": "", "extra": f'{p.get("score", 0):,} upvotes',
        })
    return out


def reddit_posts(sub, min_score=100):
    global _reddit_token
    cid, secret = os.environ.get("REDDIT_CLIENT_ID"), os.environ.get("REDDIT_CLIENT_SECRET")
    if not (cid and secret):
        return reddit_archive(sub, min_score)
    if cid and secret:
        if _reddit_token is None:
            auth = base64.b64encode(f"{cid}:{secret}".encode()).decode()
            tok = json.loads(fetch("https://www.reddit.com/api/v1/access_token", ua=REDDIT_UA,
                                   headers={"Authorization": "Basic " + auth},
                                   data=b"grant_type=client_credentials"))
            _reddit_token = tok["access_token"]
        data = json.loads(fetch(f"https://oauth.reddit.com/r/{sub}/top?t=day&limit=15", ua=REDDIT_UA,
                                headers={"Authorization": "bearer " + _reddit_token}))
    else:
        data = json.loads(fetch(f"https://www.reddit.com/r/{sub}/top.json?t=day&limit=15", ua=REDDIT_UA))
    out = []
    for c in data["data"]["children"]:
        p = c["data"]
        if p.get("over_18") or p.get("stickied"):
            continue
        link = p.get("url_overridden_by_dest") or ("https://www.reddit.com" + p["permalink"])
        thumb = p.get("thumbnail", "")
        out.append({
            "title": html.unescape(p["title"]), "link": link,
            "date": datetime.fromtimestamp(p["created_utc"], timezone.utc),
            "summary": "", "image": thumb if thumb.startswith("http") else "",
            "publisher": p.get("domain", "") if not p.get("is_self") else "",
            "extra": f'{p.get("score", 0):,} upvotes',
        })
    return out


# ---------- Build ----------

def load_source(section_id, src, cfg):
    try:
        if "reddit" in src:
            items = reddit_posts(src["reddit"], src.get("min_score", 100))
        else:
            items = parse_feed(fetch(src["url"]))
    except Exception as e:
        warnings.append(f"{src['name']}: {e}")
        return []
    rec_pubs = {p.lower() for p in cfg.get("recommended_publishers", [])}
    out = []
    for it in items[: cfg["max_items_per_source"] * (3 if src.get("google_news") else 1)]:
        title = it["title"]
        if not title and it.get("summary"):  # Bluesky posts have no headline; use the post text
            title, it["summary"] = clean(it["summary"], 240), ""
            if len(title) < 60:  # skip chatter like "Good night" or a bare link
                continue
        pub = it.get("publisher", "")
        if src.get("google_news") and pub and title.endswith(" - " + pub):
            title = title[: -len(" - " + pub)]
        summary = "" if src.get("google_news") else clean(it["summary"])
        out.append({
            "section": section_id, "title": clean(title, 300), "link": it["link"],
            "date": it["date"], "summary": summary, "image": it.get("image", ""),
            "source": src["name"], "publisher": pub if pub and pub != src["name"] else "",
            "recommended": bool(src.get("recommended")) or (pub.lower() in rec_pubs) or (src["name"].lower() in rec_pubs),
            "extra": it.get("extra", ""),
        })
    return out


def load_youtube(ch, now):
    try:
        vids = youtube_videos(ch)
    except Exception as e:
        warnings.append(f"YouTube {ch['name']}: {e}")
        return []
    vids = [v for v in vids if "/shorts/" not in v.get("link", "")][:5]  # Shorts get their own section
    with ThreadPoolExecutor(max_workers=5) as pool:
        exact = list(pool.map(lambda v: v["date"] or video_date(v["video_id"]), vids))
    out = []
    for v, d in zip(vids, exact):
        out.append({
            "section": "videos", "title": clean(v["title"], 300), "link": v["link"],
            "date": d or ago_to_date(v.get("ago"), now), "summary": "",
            "image": f"https://i.ytimg.com/vi/{v['video_id']}/hqdefault.jpg",
            "video_id": v["video_id"], "source": ch["name"], "publisher": "",
            "recommended": ch.get("recommended", True), "extra": "",
        })
    return out


def load_shorts(ch, limit):
    if not ch.get("shorts", True):
        return []
    try:
        shorts = youtube_shorts(ch)
    except Exception as e:
        warnings.append(f"YouTube Shorts {ch['name']}: {e}")
        return []
    shorts = shorts[:limit]
    with ThreadPoolExecutor(max_workers=6) as pool:
        dates = list(pool.map(lambda s: video_date(s["video_id"]), shorts))
    return [{
        "section": "shorts", "title": clean(re.sub(r"\s*#\w+", "", s["title"]) or s["title"], 200),
        "link": "https://www.youtube.com/shorts/" + s["video_id"], "date": d, "summary": "",
        "image": f"https://i.ytimg.com/vi/{s['video_id']}/oar2.jpg",
        "fallback_image": f"https://i.ytimg.com/vi/{s['video_id']}/hqdefault.jpg",
        "video_id": s["video_id"], "short": True, "source": ch["name"], "publisher": "",
        "recommended": ch.get("recommended", True), "extra": "",
    } for s, d in zip(shorts, dates)]


def norm_title(t):
    return re.sub(r"[^a-z0-9 ]", "", t.lower())[:70]


def build():
    cfg = json.loads((ROOT / "sources.json").read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc)
    jobs = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        shorts_limit = cfg.get("max_shorts_per_channel", 6)
        short_jobs = [pool.submit(load_shorts, ch, shorts_limit) for ch in cfg.get("youtube", [])]
        for ch in cfg.get("youtube", []):
            jobs.append(pool.submit(load_youtube, ch, now))
        for sec in cfg["sections"]:
            for src in sec["feeds"]:
                jobs.append(pool.submit(load_source, sec["id"], src, cfg))
        results = [j.result() for j in jobs]
        short_lists = [j.result() for j in short_jobs]

    shorts = [s for l in short_lists for s in l]

    all_sections = {"videos": "Videos", "shorts": "Shorts"}
    all_sections.update({s["id"]: s["label"] for s in cfg["sections"]})
    order = cfg.get("tab_order") or list(all_sections)
    order += [sid for sid in all_sections if sid not in order]
    sections = [{"id": sid, "label": all_sections[sid]} for sid in order if sid in all_sections]
    by_section = {s["id"]: [] for s in sections}
    sec_cfg = {s["id"]: s for s in cfg["sections"]}
    seen = set()
    for batch in results:
        per_source = {}
        for it in batch:
            key = norm_title(it["title"])
            if not it["title"] or not it["link"] or key in seen:
                continue
            per_source[it["source"]] = per_source.get(it["source"], 0) + 1
            cap = sec_cfg.get(it["section"], {}).get("max_items_per_source", cfg["max_items_per_source"])
            if per_source[it["source"]] > cap:
                continue
            seen.add(key)
            by_section[it["section"]].append(it)

    oldest = datetime(1970, 1, 1, tzinfo=timezone.utc)
    for sid, items in by_section.items():
        items.sort(key=lambda i: i["date"] or oldest, reverse=True)
        by_section[sid] = items[: sec_cfg.get(sid, {}).get("max_items", cfg["max_items_per_section"])]
    shorts.sort(key=lambda i: i["date"] or oldest, reverse=True)
    by_section["shorts"] = shorts[: cfg["max_items_per_section"]]

    # Anything new from a recommended channel (video or Short) goes above everything else.
    cutoff = now.timestamp() - cfg.get("priority_hours", 72) * 3600
    priority = [i for i in by_section["videos"] + by_section["shorts"]
                if i["recommended"] and i["date"] and i["date"].timestamp() >= cutoff]
    priority.sort(key=lambda i: i["date"], reverse=True)
    by_section["new"] = priority[:12]
    sections.insert(0, {"id": "new", "label": cfg.get("priority_label", "New from your channels"), "home_only": True})

    for items in by_section.values():
        for it in items:
            if isinstance(it["date"], datetime) or not it["date"]:  # items can appear in two sections
                it["date"] = it["date"].isoformat() if it["date"] else ""

    template = (ROOT / "template.html").read_text(encoding="utf-8")
    payload = {"title": cfg["title"], "badge": cfg["badge_text"], "built": now.isoformat(),
               "sections": sections, "items": by_section}
    page = (template
            .replace("{{TITLE}}", html.escape(cfg["title"]))
            .replace("{{DATA}}", json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")))
    out = ROOT / "site"
    out.mkdir(exist_ok=True)
    (out / "index.html").write_text(page, encoding="utf-8")
    for f in (ROOT / "static").iterdir():  # app manifest, offline support, icons
        (out / f.name).write_bytes(f.read_bytes())

    counts = ", ".join(f"{s['label']}: {len(by_section[s['id']])}" for s in sections)
    print(f"Built site/index.html  ({counts})")
    for w in warnings:
        print("  warning:", w, file=sys.stderr)


if __name__ == "__main__":
    build()
