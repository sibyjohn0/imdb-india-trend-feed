"""IMDb India trend feed: free, public sources, refreshed by GitHub Actions.

Writes data/latest.json for the IMDb India Trend Desk scan to read.
Standard library only. Every source is optional: a failure is logged
in sources_status and the rest still run.
"""
import json
import os
import re
import time
import urllib.parse
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime

DATA = "data"
IST = timezone(timedelta(hours=5, minutes=30))
UA = "Mozilla/5.0 (compatible; imdb-india-trend-feed/1.0)"
SEEN_CAP = 6000

# Google News RSS searches, per language edition (hl, ceid) and query.
# when:6h keeps results fresh; queries mix film, people, crew and IMDb terms.
NEWS = {
    ("en-IN", "IN:en"): [
        "trailer OR teaser bollywood OR tollywood OR kollywood OR mollywood when:6h",
        "box office collection when:6h",
        "IMDb rating OR IMDb india OR STARmeter when:12h",
        "cinematographer OR \"music director\" OR composer film india when:12h",
        "indian short film OR documentary award OR festival OR shortlist when:24h",
        "OTT release this week india when:12h",
        "red carpet OR trailer launch OR success party actor when:6h",
        "review site:filmcompanion.in OR site:hollywoodreporterindia.com OR site:cinemaexpress.com when:24h",
        "movie review site:thehindu.com OR site:scroll.in OR site:indianexpress.com when:24h",
        "review site:onmanorama.com OR site:firstpost.com OR site:ndtv.com when:24h",
        "movie review critic rating when:12h",
        "india site:billboard.com OR site:variety.com OR site:deadline.com when:24h",
        "india film site:rollingstoneindia.com OR site:screendaily.com OR site:indiewire.com when:24h",
        "site:pinkvilla.com OR site:filmfare.com when:6h",
        "site:etimes.in OR site:galatta.com entertainment when:6h",
        "billboard india songs chart OR spotify india top OR film song chart when:48h",
    ],
    ("hi", "IN:hi"): ["ट्रेलर रिलीज when:6h", "बॉक्स ऑफिस कलेक्शन when:6h"],
    ("ta", "IN:ta"): ["டிரெய்லர் when:6h", "பாக்ஸ் ஆபிஸ் when:12h"],
    ("te", "IN:te"): ["ట్రైలర్ when:6h", "బాక్సాఫీస్ when:12h"],
    ("ml", "IN:ml"): ["ട്രെയിലർ when:6h", "ബോക്സ് ഓഫീസ് when:12h"],
    ("kn", "IN:kn"): ["ಟ್ರೈಲರ್ when:12h"],
    ("mr", "IN:mr"): ["ट्रेलर चित्रपट when:12h"],
    ("bn", "IN:bn"): ["ট্রেলার সিনেমা when:12h"],
}
DIRECT_RSS = {  # entertainment sites' own feeds: usually faster than Google News
    "Bollywood Hungama": "https://www.bollywoodhungama.com/rss/news.xml",
    "Koimoi": "https://www.koimoi.com/feed/",
    "Filmibeat": "https://www.filmibeat.com/rss/feeds/filmibeat-fb.xml",
}
INSHORTS = {"en": "https://inshorts.com/en/read/entertainment",
            "hi": "https://inshorts.com/hi/read/entertainment"}
# Film critics' and journalists' YouTube channels (by @handle). Unknown handles are
# reported in sources_status and skipped. Uploads come from YouTube's free RSS.
# "@handle" entries resolve with channels?forHandle (1 quota unit); plain names use
# search (100 units) once and are cached in data/critic_channels.json.
CRITIC_CHANNELS = [
    "Film Companion", "@FilmCompanionSouth", "@GalattaPlus", "@SucharitaTyagi",
    "@MayankShekhar", "@CinemaExpress", "@BehindwoodsTV", "@CueStudio",
]
SUBREDDITS = ["bollywood", "kollywood", "tollywood", "MalayalamMovies", "IndianCinema"]
FILM_WORDS = re.compile(
    r"trailer|teaser|official|song|lyric|video song|full video|movie|film|cinema|\bbgm\b|\bost\b|"
    r"glimpse|first look|promo|making|bts|behind the scenes|interview|review|box office|"
    r"web series|season|episode|netflix|prime video|jiohotstar|zee5|sonyliv|"
    r"ट्रेलर|गाना|फिल्म|டிரெய்லர்|பாடல்|ట్రైలర్|పాట|ട്രെയിലർ|ഗാനം|ಟ್ರೈಲರ್|ಹಾಡು",
    re.I)
JUNK = re.compile(r"full episode|episode \d|#shorts|#viral|#comedy|#funny|#trending|prank|challenge|reaction", re.I)
YT_CATEGORIES = {"1": "Film & Animation", "10": "Music", "24": "Entertainment"}


def get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def iso(dt):
    return dt.astimezone(IST).isoformat(timespec="seconds") if dt else None


def parse_date(s):
    if not s:
        return None
    try:
        return parsedate_to_datetime(s)
    except Exception:
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00"))
        except Exception:
            return None


def rss_items(xml_bytes):
    root = ET.fromstring(xml_bytes)
    out = []
    for it in root.iter("item"):
        src = it.find("source")
        out.append({
            "title": (it.findtext("title") or "").strip(),
            "link": (it.findtext("link") or "").strip(),
            "source": (src.text or "").strip() if src is not None else "",
            "published": parse_date(it.findtext("pubDate")),
            "extra": it,
        })
    return out


def fetch_news(status, now):
    items = []
    for (hl, ceid), queries in NEWS.items():
        lang = hl.split("-")[0]
        for q in queries:
            url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
                {"q": q, "hl": hl, "gl": "IN", "ceid": ceid})
            key = f"news:{lang}:{q[:30]}"
            try:
                got = rss_items(get(url))
                n = 0
                for it in got:
                    p = it["published"]
                    if p and now - p > timedelta(hours=24):
                        continue
                    title = re.sub(r"\s+-\s+[^-]+$", "", it["title"])  # drop " - Publisher"
                    items.append({"lang": lang, "query": q, "title": title,
                                  "source": it["source"], "link": it["link"],
                                  "published": iso(p)})
                    n += 1
                status[key] = f"ok ({n})"
            except Exception as e:
                status[key] = f"error: {type(e).__name__}"
            time.sleep(1)
    return items


def fetch_direct_rss(status, now):
    out = []
    for name, url in DIRECT_RSS.items():
        try:
            n = 0
            for it in rss_items(get(url)):
                p = it["published"]
                if p and now - p > timedelta(hours=24):
                    continue
                out.append({"lang": "en", "query": "direct feed", "title": it["title"],
                            "source": name, "link": it["link"], "published": iso(p)})
                n += 1
            status[f"rss:{name}"] = f"ok ({n})"
        except Exception as e:
            status[f"rss:{name}"] = f"error: {type(e).__name__}"
    return out


def fetch_inshorts(status, now):
    out = []
    for lang, url in INSHORTS.items():
        try:
            html = get(url).decode("utf-8", "replace")
            n = 0
            for art in html.split("<article")[1:]:
                link = re.search(r'itemprop="mainEntityOfPage"[^>]*itemid="([^"]+)"', art)
                head = re.search(r'itemprop="headline"[^>]*>(.*?)</span>', art, re.S)
                when = re.search(r'itemprop="datePublished" content="([^"]+)"', art)
                body = re.search(r'itemprop="articleBody"[^>]*>(.*?)</div>', art, re.S)
                src = re.search(r'read more at <a[^>]*href="([^"]+)"[^>]*>([^<]+)</a>', art)
                if not (link and head):
                    continue
                p = parse_date(when.group(1)) if when else None
                if p and now - p > timedelta(hours=24):
                    continue
                clean = lambda t: re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", t)).replace("&amp;", "&").replace("&quot;", '"').strip()
                out.append({"lang": lang, "query": "inshorts entertainment",
                            "title": clean(head.group(1)),
                            "summary": clean(body.group(1)) if body else "",
                            "source": "Inshorts" + (f" (via {src.group(2).strip()})" if src else ""),
                            "link": link.group(1),
                            "original_link": re.sub(r"[?&]utm_[^&]*", "", src.group(1).replace("&amp;", "&")) if src else None,
                            "published": iso(p)})
                n += 1
            if n == 0:
                for blob in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', html, re.S):
                    try:
                        j = json.loads(blob)
                    except Exception:
                        continue
                    for el in (j.get("itemListElement") or []) if isinstance(j, dict) else []:
                        out.append({"lang": lang, "query": "inshorts entertainment", "title": (el.get("name") or "").strip(),
                                    "summary": "", "source": "Inshorts", "link": el.get("url"),
                                    "original_link": None, "published": None})
                        n += 1
                status[f"inshorts:{lang}"] = f"ok ({n}, list only)" if n else f"empty ({len(html)} bytes)"
            else:
                status[f"inshorts:{lang}"] = f"ok ({n})"
        except Exception as e:
            status[f"inshorts:{lang}"] = f"error: {type(e).__name__}"
    return out


def fetch_critics_youtube(status, now, cache):
    key = os.environ.get("YT_API_KEY")
    if not key:
        status["critics"] = "skipped: no YT_API_KEY secret"
        return []
    api = "https://www.googleapis.com/youtube/v3/"
    out = []
    for name in CRITIC_CHANNELS:
        ch = cache.get(name)
        if not ch:
            try:
                if name.startswith("@"):
                    data = json.loads(get(api + "channels?" + urllib.parse.urlencode(
                        {"part": "snippet", "forHandle": name, "key": key})))
                    it = (data.get("items") or [None])[0]
                    ch = {"id": it["id"], "title": it["snippet"]["title"]} if it else {"id": None}
                else:
                    data = json.loads(get(api + "search?" + urllib.parse.urlencode(
                        {"part": "snippet", "q": name, "type": "channel", "maxResults": 1, "regionCode": "IN", "key": key})))
                    it = (data.get("items") or [None])[0]
                    ch = {"id": it["snippet"]["channelId"], "title": it["snippet"]["channelTitle"]} if it else {"id": None}
                cache[name] = ch
            except urllib.error.HTTPError as e:
                status[f"critic:{name}"] = f"error resolving: HTTP {e.code}"
                continue
            except Exception as e:
                status[f"critic:{name}"] = f"error resolving: {type(e).__name__}"
                continue
        if not ch.get("id"):
            status[f"critic:{name}"] = "channel not found"
            continue
        try:
            data = json.loads(get(api + "playlistItems?" + urllib.parse.urlencode(
                {"part": "snippet,contentDetails", "playlistId": "UU" + ch["id"][2:], "maxResults": 10, "key": key})))
            n = 0
            for it in data.get("items", []):
                sn = it["snippet"]
                p = parse_date(it.get("contentDetails", {}).get("videoPublishedAt") or sn.get("publishedAt"))
                if p and now - p > timedelta(hours=48):
                    continue
                vid = it.get("contentDetails", {}).get("videoId") or sn.get("resourceId", {}).get("videoId")
                out.append({"channel": ch.get("title", name), "searched_as": name, "title": sn.get("title", ""),
                            "url": f"https://www.youtube.com/watch?v={vid}", "published": iso(p)})
                n += 1
            status[f"critic:{name}"] = f"ok ({n}) {ch.get('title','')}"
        except urllib.error.HTTPError as e:
            status[f"critic:{name}"] = f"error: HTTP {e.code}"
        except Exception as e:
            status[f"critic:{name}"] = f"error: {type(e).__name__}"
    out.sort(key=lambda x: x["published"] or "", reverse=True)
    return out


def fetch_x_trends(status):
    """X (Twitter) trending topics for India, hour by hour, from trends24.in (public page)."""
    try:
        html = get("https://trends24.in/india/").decode("utf-8", "replace")
        blocks = [b for b in re.split(r'list-container', html)[1:] if 'trend-link' in b][:3]  # latest 3 hours
        status["x_trends_debug"] = (f"{len(html)} bytes, {len(blocks)} blocks, "
                                    f"{html.count('trend-link')} trend-link, {html.count('trend-card')} trend-card, "
                                    f"title={re.search(r'<title>(.*?)</title>', html, re.S).group(1)[:60] if '<title>' in html else ''}")
        hours = []
        for b in blocks:
            ts = re.search(r'data-timestamp=["\']?([0-9.]+)', b)
            items = re.findall(
                r'<a[^>]*?href=["\']?([^"\'\s>]+)["\']?[^>]*?class=["\']?[^"\'>]*trend-link[^>]*>(.*?)</a>'
                r'(?:\s*<span[^>]*tweet-count[^>]*?data-count=["\']?([^"\'\s>]*))?', b, re.S)
            hours.append({"at": iso(datetime.fromtimestamp(float(ts.group(1)), timezone.utc)) if ts else None,
                          "trends": [{"name": re.sub(r"<[^>]+>", "", n).strip(), "x_search": u,
                                      "tweets": int(c) if c and c.isdigit() else None}
                                     for u, n, c in items[:30]]})
        if not hours or not hours[0]["trends"]:
            i = html.find("trend-link")
            with open(f"{DATA}/x_trends_debug.html", "w", encoding="utf-8") as f:
                f.write(html[max(0, i - 3000): i + 3000])
        if hours:
            earlier = {t["name"] for h in hours[1:] for t in h["trends"]}
            for i, t in enumerate(hours[0]["trends"]):
                t["rank"] = i + 1
                t["new_this_hour"] = t["name"] not in earlier
        status["x_trends_in"] = f"ok ({len(hours[0]['trends']) if hours else 0})"
        return hours
    except Exception as e:
        status["x_trends_in"] = f"error: {type(e).__name__}"
        return []


def fetch_google_trends(status):
    try:
        root = ET.fromstring(get("https://trends.google.com/trending/rss?geo=IN"))
        ns = {"ht": "https://trends.google.com/trending/rss"}
        out = []
        for it in root.iter("item"):
            news = [{"title": (n.findtext("ht:news_item_title", namespaces=ns) or "").strip(),
                     "source": (n.findtext("ht:news_item_source", namespaces=ns) or "").strip(),
                     "link": (n.findtext("ht:news_item_url", namespaces=ns) or "").strip()}
                    for n in it.findall("ht:news_item", ns)][:2]
            out.append({"term": (it.findtext("title") or "").strip(),
                        "traffic": (it.findtext("ht:approx_traffic", namespaces=ns) or "").strip(),
                        "started": iso(parse_date(it.findtext("pubDate"))),
                        "news": news})
        status["google_trends_in"] = f"ok ({len(out)})"
        return out
    except Exception as e:
        status["google_trends_in"] = f"error: {type(e).__name__}"
        return []


def fetch_youtube(status, now, prev):
    key = os.environ.get("YT_API_KEY")
    if not key:
        status["youtube"] = "skipped: no YT_API_KEY secret"
        return [], prev
    out, snap = [], {}
    for cat, cat_name in YT_CATEGORIES.items():
        url = "https://www.googleapis.com/youtube/v3/videos?" + urllib.parse.urlencode({
            "part": "snippet,statistics", "chart": "mostPopular", "regionCode": "IN",
            "videoCategoryId": cat, "maxResults": 50, "key": key})
        try:
            data = json.loads(get(url))
            for v in data.get("items", []):
                vid = v["id"]
                sn, st = v["snippet"], v.get("statistics", {})
                views = int(st.get("viewCount", 0))
                pub = parse_date(sn.get("publishedAt"))
                hours_live = max((now - pub).total_seconds() / 3600, 0.25) if pub else None
                vph_recent = None
                p = prev.get(vid)
                if p:
                    dt_h = (now - datetime.fromisoformat(p["at"])).total_seconds() / 3600
                    if dt_h > 0.05:
                        vph_recent = round((views - p["views"]) / dt_h)
                snap[vid] = {"views": views, "at": now.isoformat()}
                out.append({
                    "id": vid, "url": f"https://www.youtube.com/watch?v={vid}",
                    "title": sn.get("title", ""), "channel": sn.get("channelTitle", ""),
                    "category": cat_name, "published": iso(pub), "views": views,
                    "likes": int(st.get("likeCount", 0) or 0),
                    "comments": int(st.get("commentCount", 0) or 0),
                    "views_per_hour_lifetime": round(views / hours_live) if hours_live else None,
                    "views_per_hour_since_last_run": vph_recent,
                    "new_in_chart": vid not in prev,
                    "film_related": bool(FILM_WORDS.search(sn.get("title", ""))) and not JUNK.search(sn.get("title", "")),
                })
            status[f"youtube:{cat_name}"] = f"ok ({len(data.get('items', []))})"
        except Exception as e:
            status[f"youtube:{cat_name}"] = f"error: {type(e).__name__}"
    out.sort(key=lambda x: (x["film_related"], x["views_per_hour_since_last_run"] or x["views_per_hour_lifetime"] or 0), reverse=True)
    return out, snap


def fetch_reddit(status, now):
    out = []
    for sub in SUBREDDITS:
        try:
            raw = get(f"https://www.reddit.com/r/{sub}/top/.rss?t=day&limit=10")
            root = ET.fromstring(raw)
            atom = "{http://www.w3.org/2005/Atom}"
            n = 0
            for e in root.iter(atom + "entry"):
                link = e.find(atom + "link")
                out.append({"subreddit": sub,
                            "title": (e.findtext(atom + "title") or "").strip(),
                            "link": link.get("href") if link is not None else "",
                            "published": iso(parse_date(e.findtext(atom + "updated")))})
                n += 1
            status[f"reddit:{sub}"] = f"ok ({n})"
        except Exception as e:
            status[f"reddit:{sub}"] = f"error: {type(e).__name__}"
        time.sleep(2)
    return out


def main():
    os.makedirs(DATA, exist_ok=True)
    now = datetime.now(timezone.utc)
    status = {}
    seen = set(load(f"{DATA}/seen.json", []))
    yt_prev = load(f"{DATA}/youtube_prev.json", {})

    news = fetch_inshorts(status, now) + fetch_direct_rss(status, now) + fetch_news(status, now)
    # de-duplicate by link, mark items not seen in earlier runs
    uniq, links = [], set()
    for n in sorted(news, key=lambda x: x["published"] or "", reverse=True):
        if n["link"] in links:
            continue
        links.add(n["link"])
        n["new"] = n["link"] not in seen
        uniq.append(n)
    trends = fetch_google_trends(status)
    x_trends = fetch_x_trends(status)
    critic_cache = load(f"{DATA}/critic_channels.json", {})
    critics = fetch_critics_youtube(status, now, critic_cache)
    youtube, yt_snap = fetch_youtube(status, now, yt_prev)
    reddit = []  # Reddit blocks GitHub runners; the scan covers Reddit via LunarCrush

    new_links = [n["link"] for n in uniq if n["new"]] + [r["link"] for r in reddit if r["new"]]
    seen_list = (list(seen) + new_links)[-SEEN_CAP:]

    latest = {
        "generated_at": iso(now),
        "about": "Free public signals (Inshorts entertainment EN/HI, Bollywood Hungama, Koimoi, Filmibeat RSS, Google News in 8 languages, Google Trends IN, X trending IN by hour via trends24.in, YouTube IN trending) for the IMDb India Trend Desk. Leads only: open the source before using any fact.",
        "counts": {"news": len(uniq), "news_new": sum(n["new"] for n in uniq),
                   "google_trends": len(trends),
                   "critic_videos": len(critics),
                   "x_trends": len(x_trends[0]["trends"]) if x_trends else 0, "youtube": len(youtube),
                   "youtube_film_related": sum(y["film_related"] for y in youtube),
                   "reddit": len(reddit)},
        "sources_status": status,
        "news": uniq[:250],
        "google_trends_in": trends,
        "x_trends_in_by_hour": x_trends,
        "critics_youtube_48h": critics,
        "youtube_trending_in": youtube[:60],
        "reddit_top_today": reddit,
    }
    with open(f"{DATA}/latest.json", "w", encoding="utf-8") as f:
        json.dump(latest, f, ensure_ascii=False, indent=1)
    with open(f"{DATA}/seen.json", "w", encoding="utf-8") as f:
        json.dump(seen_list, f)
    with open(f"{DATA}/critic_channels.json", "w", encoding="utf-8") as f:
        json.dump(critic_cache, f, indent=1)
    if yt_snap:
        with open(f"{DATA}/youtube_prev.json", "w", encoding="utf-8") as f:
            json.dump(yt_snap, f)
    print(json.dumps(latest["counts"]), json.dumps(status, ensure_ascii=False))


if __name__ == "__main__":
    main()
