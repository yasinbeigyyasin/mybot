#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Z Filter auto-poster
--------------------
Reads public Telegram channels (via t.me/s/ web preview - no API key needed),
extracts vless/vmess/trojan/ss configs, renames them with your brand,
checks the server IP location, and posts a nicely formatted post to your channel.

Works two ways:
  1) As a standalone script (GitHub Actions / cron / your PC):  python bot.py
  2) As a tiny zero-dependency web server (for free hosts like Render):
       python bot.py --serve   ->  GET /  triggers one run
"""

import base64
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

# ----------------------------------------------------------------------------
# CONFIG - set these as environment variables (or edit defaults here)
# ----------------------------------------------------------------------------
SOURCES = [s.strip() for s in os.environ.get(
    "SOURCES", "filembad,persianvpnhub").split(",") if s.strip()]

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")          # 123456:ABC...  from @BotFather
CHANNEL_ID = os.environ.get("CHANNEL_ID", "@Zfilterng")  # your channel username or -100xxxx id

# brand name written on every config (bold unicode font)
BRAND = os.environ.get("BRAND", "𝐙 𝐟𝐢𝐥𝐭𝐞𝐫")

# max configs per post
MAX_PER_POST = int(os.environ.get("MAX_PER_POST", "6"))

# MIRROR mode: every time the source channel posts a pack, mirror it 1:1
# (one source message -> one branded post in your channel)
MIRROR = os.environ.get("MIRROR", "1") == "1"
# how many new source messages to publish per run (rest stay queued for next runs)
MAX_GROUPS_PER_RUN = int(os.environ.get("MAX_GROUPS_PER_RUN", "2"))

# remove configs whose server IP is in Iran (usually useless for Iranian users)
SKIP_IRAN = os.environ.get("SKIP_IRAN", "1") == "1"

# location check timeout (seconds) and max hosts to look up per run
GEO_TIMEOUT = int(os.environ.get("GEO_TIMEOUT", "6"))

# footer links of your channel posts
LINK_ANDROID = os.environ.get("LINK_ANDROID", "https://t.me/Zfilterng/7")
LINK_IOS = os.environ.get("LINK_IOS", "https://t.me/Zfilterng/9")
LINK_WIN = os.environ.get("LINK_WIN", "https://t.me/Zfilterng/11")

# where we remember which configs were already posted
SEEN_FILE = os.environ.get("SEEN_FILE", "posted.json")
MAX_SEEN = 5000

FLAGS = {
    "Germany": "🇩🇪", "Netherlands": "🇳🇱", "France": "🇫🇷", "United Kingdom": "🇬🇧",
    "United States": "🇺🇸", "Finland": "🇫🇮", "Sweden": "🇸🇪", "Austria": "🇦🇹",
    "Poland": "🇵🇱", "Russia": "🇷🇺", "Turkey": "🇹🇷", "United Arab Emirates": "🇦🇪",
    "Singapore": "🇸🇬", "Japan": "🇯🇵", "Hong Kong": "🇭🇰", "Switzerland": "🇨🇭",
    "Romania": "🇷🇴", "Czechia": "🇨🇿", "Spain": "🇪🇸", "Italy": "🇮🇹",
    "Canada": "🇨🇦", "Latvia": "🇱🇻", "Lithuania": "🇱🇹", "Estonia": "🇪🇪",
    "Moldova": "🇲🇩", "Ukraine": "🇺🇦", "Hungary": "🇭🇺", "Bulgaria": "🇧🇬",
}

PERSIAN = {
    "Germany": "آلمان", "Netherlands": "هلند", "France": "فرانسه", "United Kingdom": "انگلیس",
    "United States": "آمریکا", "Finland": "فنلاند", "Sweden": "سوئد", "Austria": "اتریش",
    "Poland": "لهستان", "Russia": "روسیه", "Turkey": "ترکیه",
    "United Arab Emirates": "امارات", "Singapore": "سنگاپور", "Japan": "ژاپن",
    "Hong Kong": "هنگ‌کنگ", "Switzerland": "سوئیس", "Romania": "رومانی",
    "Czechia": "چک", "Spain": "اسپانیا", "Italy": "ایتالیا", "Canada": "کانادا",
    "Latvia": "لتونی", "Lithuania": "لیتوانی", "Estonia": "استونی",
    "Moldova": "مولداوی", "Ukraine": "اوکراین", "Hungary": "مجارستان", "Bulgaria": "بلغارستان",
}

CFG_RE = re.compile(r'(?:vless|vmess|trojan|ss|ssr|hy2|tuic)://[^\s`<>"\']+')


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
def fetch(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (zfilter-bot)"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", "ignore")
    except Exception as e:
        print("fetch fail:", url, e)
        return ""


def get_host(cfg):
    if cfg.startswith("vmess://"):
        b = cfg[8:].strip()
        try:
            data = json.loads(base64.b64decode(b + "=" * (-len(b) % 4)).decode("utf-8", "ignore"))
            return (data.get("add") or "").strip()
        except Exception:
            return ""
    try:
        u = urllib.parse.urlparse(cfg)
        return u.hostname or ""
    except Exception:
        return ""


def geo(host):
    """return (country, city) or ('','')"""
    if not host:
        return ("", "")
    url = "http://ip-api.com/json/%s?fields=status,country,city" % urllib.parse.quote(host)
    try:
        with urllib.request.urlopen(url, timeout=GEO_TIMEOUT) as r:
            d = json.loads(r.read().decode())
        if d.get("status") == "success":
            return (d.get("country", ""), d.get("city", ""))
    except Exception:
        pass
    return ("", "")


def rename(cfg, name):
    """set the config's display name (remark) to `name`"""
    if cfg.startswith("vmess://"):
        b = cfg[8:].strip()
        try:
            data = json.loads(base64.b64decode(b + "=" * (-len(b) % 4)).decode("utf-8", "ignore"))
            data["ps"] = name
            return "vmess://" + base64.b64encode(
                json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).decode()
        except Exception:
            return cfg
    base = cfg.split("#")[0]
    return base + "#" + urllib.parse.quote(name)


def dedup_key(cfg):
    """server+user key so the same config with a different name is not posted twice"""
    if cfg.startswith("vmess://"):
        return cfg[8:]
    return cfg.split("#")[0]


def load_seen():
    try:
        with open(SEEN_FILE, "r") as f:
            return json.load(f)
    except Exception:
        return {}


def save_seen(seen):
    items = sorted(seen.items(), key=lambda kv: kv[1], reverse=True)[:MAX_SEEN]
    with open(SEEN_FILE, "w") as f:
        json.dump(dict(items), f)


# ----------------------------------------------------------------------------
# main logic
# ----------------------------------------------------------------------------
MSG_SPLIT_RE = re.compile(r'data-post="([^"]+)"')


def parse_groups(html):
    """split a t.me/s/ page into messages and return [(post_id, [configs])]
    in page order (oldest -> newest)."""
    parts = MSG_SPLIT_RE.split(html)
    groups = []
    # parts = [head, post_id1, chunk1, post_id2, chunk2, ...]
    for i in range(1, len(parts) - 1, 2):
        pid = parts[i]
        chunk = parts[i + 1]
        import html as _html
        chunk = _html.unescape(chunk)
        cfgs = []
        for m in CFG_RE.findall(chunk):
            m = m.strip()
            if len(m) >= 25 and m not in cfgs:
                cfgs.append(m)
        if cfgs:
            groups.append((pid, cfgs))
    # de-dup by post id keeping last occurrence (page can repeat pinned etc.)
    seen_ids = {}
    order = []
    for pid, cfgs in groups:
        if pid not in seen_ids:
            order.append(pid)
        seen_ids[pid] = cfgs
    return [(pid, seen_ids[pid]) for pid in order]


def collect():
    """scrape configs from the public preview of each channel"""
    found = []
    for ch in SOURCES:
        html = fetch("https://t.me/s/" + ch)
        if not html:
            continue
        # take the newest messages first: t.me/s/ page is ordered oldest->newest
        for m in CFG_RE.findall(html):
            m = m.replace("&amp;", "&").strip()
            if len(m) < 25:
                continue
            found.append(m)
    return found


def build_post(items):
    """items: list of (cfg, country, city)"""
    lines = []
    lines.append("📡 𝐙 𝐟𝐢𝐥𝐭𝐞𝐫 | اینترنت آزاد")
    lines.append("")
    lines.append("🔐 کانفیگ‌های تازه — %d کانفیگ" % len(items))
    import datetime
    try:
        pdt = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=3, minutes=30)
        j = ["فروردین","اردیبهشت","خرداد","تیر","مرداد","شهریور","مهر","آبان","آذر","دی","بهمن","اسفند"][pdt.month-1]
        lines.append("🕐 %d %s %d" % (pdt.day, j, pdt.year - 621))
    except Exception:
        pass
    lines.append("")
    lines.append("━━━━━━━━━━━━━━━")
    for i, (cfg, country, city) in enumerate(items, 1):
        flag = FLAGS.get(country, "🌐")
        fa = PERSIAN.get(country, country or "نامشخص")
        # protocol label
        if cfg.startswith("vless://"):
            proto = "VLESS"
            if "security=reality" in cfg:
                proto += " Reality ⚡️"
        elif cfg.startswith("vmess://"):
            proto = "VMess"
        elif cfg.startswith("trojan://"):
            proto = "Trojan"
        elif cfg.startswith("ss://"):
            proto = "Shadowsocks"
        else:
            proto = "Proxy"
        lines.append("%s %d. %s — %s" % (flag, i, fa, proto))
        lines.append("```")
        lines.append(cfg)
        lines.append("```")
        lines.append("")
    lines.append("━━━━━━━━━━━━━━━")
    lines.append("📱 آموزش اتصال: [اندروید](%s) · [آیفون](%s) · [ویندوز](%s)" % (LINK_ANDROID, LINK_IOS, LINK_WIN))
    lines.append("")
    lines.append("⚠️ اگه یکی وصل نشد، بعدی رو امتحان کن")
    lines.append("💬 وصل شد؟ یه 👍 بذار — نشد، کامنت بذار جایگزین می‌ذارم")
    lines.append("")
    lines.append("🆔 @Zfilterng")
    return "\n".join(lines)


def send_post(text):
    if not BOT_TOKEN:
        print("!! BOT_TOKEN not set - dry run. Post text:")
        print(text)
        return False
    url = "https://api.telegram.org/bot%s/sendMessage" % BOT_TOKEN
    data = urllib.parse.urlencode({
        "chat_id": CHANNEL_ID,
        "text": text,
        "parse_mode": "Markdown",
        "disable_web_page_preview": "true",
    }).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=30) as r:
            ok = r.status == 200
            print("send:", r.status, r.read().decode()[:200])
            return ok
    except Exception as e:
        print("send fail:", e)
        return False


def run():
    seen = load_seen()
    now = int(time.time())

    if MIRROR:
        # gather source messages from all channels
        groups = []
        for ch in SOURCES:
            h = fetch("https://t.me/s/" + ch)
            if h:
                groups += parse_groups(h)
        print("source messages with configs:", len(groups))

        pending = []
        for pid, cfgs in groups:
            new_cfgs = [c for c in cfgs if dedup_key(c) not in seen]
            if new_cfgs:
                pending.append((pid, new_cfgs))
        print("messages with unseen configs:", len(pending))

        if not pending:
            print("nothing new - source channel has not posted a new pack")
            save_seen(seen)
            return

        # newest first - we mirror the freshest packs, old backlog is skipped
        pending = pending[::-1]

        if len(pending) > MAX_GROUPS_PER_RUN:
            # mark the stale backlog as seen so it is not retried forever
            for pid, cfgs in pending[MAX_GROUPS_PER_RUN:]:
                for c in cfgs:
                    seen[dedup_key(c)] = now
            pending = pending[:MAX_GROUPS_PER_RUN]

        sent = 0
        for pid, cfgs in pending:
            items = []
            for c in cfgs[:MAX_PER_POST]:
                host = get_host(c)
                country, city = geo(host)
                seen[dedup_key(c)] = now          # mark as handled even if skipped
                if SKIP_IRAN and country == "Iran":
                    continue
                items.append((c, country, city))
            if not items:
                continue
            branded = []
            for c, country, city in items:
                flag = FLAGS.get(country, "🌐")
                fa = PERSIAN.get(country, country or "")
                name = ("%s | %s %s" % (BRAND, flag, fa)).strip()
                branded.append((rename(c, name), country, city))
            post = build_post(branded)
            print("mirroring source message:", pid)
            print(post)
            if send_post(post):
                sent += 1
                print("posted ok:", pid)

        save_seen(seen)
        print("done. posts sent:", sent)
        return

    # ---- pool mode (MIRROR=0): mix configs from all channels into one post ----
    print("collect...")
    raw = collect()
    print("raw configs found:", len(raw))

    fresh = []
    keys = set()
    for c in raw:
        k = dedup_key(c)
        if k in seen or k in keys:
            continue
        keys.add(k)
        fresh.append(c)

    print("fresh (not posted yet):", len(fresh))

    items = []
    for c in fresh:
        if len(items) >= MAX_PER_POST:
            break
        host = get_host(c)
        country, city = geo(host)
        if SKIP_IRAN and country == "Iran":
            seen[dedup_key(c)] = now
            continue
        items.append((c, country, city))
        seen[dedup_key(c)] = now

    if not items:
        print("nothing new to post")
        save_seen(seen)
        return

    branded = []
    for i, (c, country, city) in enumerate(items, 1):
        flag = FLAGS.get(country, "🌐")
        fa = PERSIAN.get(country, country or "")
        name = ("%s | %s %s" % (BRAND, flag, fa)).strip()
        branded.append((rename(c, name), country, city))

    post = build_post(branded)
    print(post)
    if send_post(post):
        save_seen(seen)
        print("posted ✔")


def serve(port):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            try:
                run()
                body = "ok - run finished"
            except Exception as e:
                body = "error: %s" % e
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(body.encode())
        def log_message(self, *a):
            pass
    srv = HTTPServer(("0.0.0.0", port), H)
    print("serving on :%d - open / to trigger a run" % port)
    srv.serve_forever()


if __name__ == "__main__":
    if "--serve" in sys.argv:
        serve(int(os.environ.get("PORT", "8080")))
    else:
        run()
