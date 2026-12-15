#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Z Filter LIVE mirror
--------------------
Listens to @filembad in real time (Telegram MTProto via Telethon).
The moment the source channel posts a message that contains configs,
they are extracted, branded and posted to your channel immediately.

Proxy links (tg://proxy..., t.me/proxy...) are ignored - only
vless / vmess / trojan / ss / ssr / hy2 / tuic configs are mirrored.

Runs inside GitHub Actions for ~5h45m per job; cron restarts it every 6h.
Needs 3 secrets: API_ID, API_HASH, SESSION_STRING (see make_session.py).
"""

import asyncio
import os
import sys
import time

import bot as core  # re-use all the helpers from bot.py
from telethon import TelegramClient, events
from telethon.sessions import StringSession

API_ID = int(os.environ.get("LIVE_API_ID") or os.environ.get("API_ID") or "2040")
API_HASH = os.environ.get("LIVE_API_HASH") or os.environ.get("API_HASH") or "b18441a1ff607e10a989891a5462e627"
# ↑ defaults = the public Telegram Desktop app credentials:
#   handy when my.telegram.org refuses to create an app ("too many attempts").
#   They work for reading channels; if Telegram ever flags them (FLOOD errors),
#   create your own app later and set API_ID / API_HASH secrets.
SESSION = os.environ.get("SESSION_STRING", "")
SOURCE = os.environ.get("LIVE_SOURCE", "filembad")
RUN_HOURS = float(os.environ.get("RUN_HOURS", "5.7"))

seen = core.load_seen()


def process_text(text, msg_id=""):
    """extract configs from one source message and post a branded pack"""
    cfgs = [m.strip() for m in core.CFG_RE.findall(text or "")]
    cfgs = [c for c in cfgs if len(c) >= 25 and core.dedup_key(c) not in seen]
    if not cfgs:
        return False  # proxy-only post / text post -> ignore

    items = []
    for c in cfgs[:core.MAX_PER_POST]:
        host = core.get_host(c)
        country, city = core.geo(host)
        seen[core.dedup_key(c)] = int(time.time())
        if core.SKIP_IRAN and country == "Iran":
            continue
        items.append((c, country, city))

    if not items:
        core.save_seen(seen)
        return False

    branded = []
    for c, country, city in items:
        flag = core.FLAGS.get(country, "🌐")
        fa = core.PERSIAN.get(country, country or "")
        name = ("%s | %s %s" % (core.BRAND, flag, fa)).strip()
        branded.append((core.rename(c, name), country, city))

    post = core.build_post(branded)
    print("── new source message %s → mirroring %d configs" % (msg_id, len(branded)))
    ok = core.send_post(post)
    core.save_seen(seen)
    return ok


async def main():
    if not (API_ID and API_HASH and SESSION):
        print("API_ID / API_HASH / SESSION_STRING missing – cannot start live mode")
        print("run make_session.py once, then put the 3 values in GitHub secrets")
        sys.exit(1)

    client = TelegramClient(StringSession(SESSION), API_ID, API_HASH)
    await client.connect()
    if not await client.is_user_authorized():
        print("session is not authorized – regenerate with make_session.py")
        sys.exit(1)

    entity = await client.get_entity(SOURCE)
    print("live listening on @%s … (%.1f hours max)" % (SOURCE, RUN_HOURS))

    # catch-up on the last 20 messages (covers the small gap between jobs)
    try:
        msgs = await client.get_messages(entity, limit=20)
        for m in reversed(msgs):
            txt = m.message or ""
            # deadline: only posts from the last 45 minutes are caught up
            if m.date and (time.time() - m.date.timestamp()) < 45 * 60:
                process_text(txt, "catchup-%s" % m.id)
    except Exception as e:
        print("catchup fail:", e)

    @client.on(events.NewMessage(chats=entity))
    async def handler(event):
        try:
            process_text(event.message.message or "", event.message.id)
        except Exception as e:
            print("handler error:", e)

    while True:
        try:
            await asyncio.wait_for(client.run_until_disconnected(), timeout=RUN_HOURS * 3600)
            # disconnected unexpectedly (network blip) - reconnect and keep going
            print("disconnected from Telegram – reconnecting…")
            await asyncio.sleep(3)
            await client.connect()
            print("reconnected ✔")
        except asyncio.TimeoutError:
            print("time window finished – exiting cleanly")
            break
        except Exception as e:
            print("listener error:", e, "- retrying in 5s")
            await asyncio.sleep(5)
            try:
                if not client.is_connected():
                    await client.connect()
            except Exception as e2:
                print("reconnect failed:", e2)

    await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
