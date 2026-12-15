#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
One-time helper: creates a Telegram session string for live.py
Run it on your PC/phone-termux ONCE:

    pip install telethon
    python make_session.py

Steps:
  1. Go to https://my.telegram.org → API development tools
     → create an app (any name) → you get api_id and api_hash
  2. Run this script, enter api_id, api_hash, your phone (+98...) and the code
     Telegram sends you.
  3. It prints SESSION_STRING → copy it into GitHub Secrets.

⚠️ Use a spare Telegram account if you can: the session string gives full
access to that account. Keep it only in GitHub Secrets (never in code).
"""

from telethon.sync import TelegramClient
from telethon.sessions import StringSession

api_id = int(input("API_ID: ").strip())
api_hash = input("API_HASH: ").strip()

with TelegramClient(StringSession(), api_id, api_hash) as c:
    print("\n--- your SESSION_STRING (copy everything between the lines) ---")
    print(c.session.save())
    print("--- end ---")
