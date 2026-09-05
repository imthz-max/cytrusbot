"""
Run this once per trading day (Kite access tokens expire daily) to generate
ZERODHA_ACCESS_TOKEN. Kite Connect requires a one-time browser login — there
is no fully headless way around this.

Usage:
    python -m broker.zerodha_auth

It will print a login URL, open it, log in, and Kite will redirect you to
your registered redirect URL with a `request_token` in the query string.
Paste that token back into this script when prompted, and it prints the
access token to put in your .env.
"""
import os
from kiteconnect import KiteConnect

API_KEY = os.getenv("ZERODHA_API_KEY", "")
API_SECRET = os.getenv("ZERODHA_API_SECRET", "")

if not API_KEY or not API_SECRET:
    raise SystemExit("Set ZERODHA_API_KEY and ZERODHA_API_SECRET in your environment first.")

kite = KiteConnect(api_key=API_KEY)
print("1. Open this URL, log in, and copy the `request_token` from the redirect URL:")
print(kite.login_url())

request_token = input("2. Paste request_token here: ").strip()

session = kite.generate_session(request_token, api_secret=API_SECRET)
access_token = session["access_token"]

print("\nAccess token generated. Add this to your .env:")
print(f"ZERODHA_ACCESS_TOKEN={access_token}")
