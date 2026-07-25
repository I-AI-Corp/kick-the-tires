#!/usr/bin/env python3
"""Apple Canada refurbished Mac mini monitor.

Fetches https://www.apple.com/ca/shop/refurbished/mac/mac-mini, extracts the
product grid Apple embeds in the page (window.REFURB_GRID_BOOTSTRAP), filters
it down to Mac minis, and sends the details + links via SMS (Twilio).

Uses only the Python standard library, so it can be run by cron/launchd with
a bare `python3` — no virtualenv or pip install required.

Configuration is read from environment variables, optionally loaded from a
`monitor.env` file sitting next to this script (see monitor.env.example):

  TWILIO_ACCOUNT_SID   Twilio account SID (required to actually send SMS)
  TWILIO_AUTH_TOKEN    Twilio auth token  (required to actually send SMS)
  TWILIO_FROM_NUMBER   Your Twilio phone number, e.g. +16475551234
  SMS_TO_NUMBER        Your phone number, e.g. +14165551234
  MAX_PRICE            Optional. Only report minis at or under this CAD price.
  ONLY_NEW             Optional, "true"/"false" (default false). When true,
                       only texts about part numbers not seen on a previous
                       run (state kept in STATE_FILE), so a recurring job
                       doesn't text you the same inventory every time.
  NOTIFY_WHEN_NONE     Optional, "true"/"false" (default false). When true,
                       texts you even when no Mac minis are in stock.
  STATE_FILE           Optional. Path for the seen-items state file.
                       Default: seen_items.json next to this script.

Usage:
  python3 check_refurb_mac_mini.py            # fetch, filter, send SMS
  python3 check_refurb_mac_mini.py --dry-run  # print the message, no SMS
"""

import base64
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from html import unescape

REFURB_URL = "https://www.apple.com/ca/shop/refurbished/mac/mac-mini"
BASE_URL = "https://www.apple.com"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ENV_FILE = os.path.join(SCRIPT_DIR, "monitor.env")


def load_env_file(path):
    """Load KEY=VALUE lines into os.environ (existing env vars win)."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key, value = key.strip(), value.strip().strip("'\"")
            os.environ.setdefault(key, value)


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def fetch_page(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read().decode("utf-8", errors="replace")


def strip_html(text):
    return unescape(re.sub(r"<[^>]+>", "", text or "")).strip()


def parse_tiles(html):
    """Extract the tile list from the embedded REFURB_GRID_BOOTSTRAP JSON."""
    match = re.search(
        r"window\.REFURB_GRID_BOOTSTRAP\s*=\s*(\{.*?\});?\s*</script>",
        html,
        re.DOTALL,
    )
    if not match:
        raise RuntimeError(
            "Could not find REFURB_GRID_BOOTSTRAP on the page - Apple may "
            "have changed the refurbished store layout."
        )
    return json.loads(match.group(1)).get("tiles", [])


def is_mac_mini(tile):
    model = (tile.get("filters", {}).get("dimensions", {}) or {}).get(
        "refurbClearModel", ""
    )
    if model:
        return model == "macmini"
    return "mac mini" in (tile.get("title") or "").lower()


def tile_details(tile):
    """Normalize one grid tile into the fields we text about."""
    title = strip_html(tile.get("title", "")).removeprefix("Refurbished ").strip()

    price = tile.get("price", {}) or {}
    current = price.get("currentPrice", {}) or {}
    price_display = strip_html(current.get("amount", ""))
    # The amount can carry screen-reader text (e.g. "Now$1,189.00");
    # keep just the dollar figure when one is present.
    amount_match = re.search(r"\$[\d,]+(?:\.\d{2})?", price_display)
    if amount_match:
        price_display = amount_match.group(0)
    price_display = price_display or "price unknown"
    try:
        price_raw = float(current.get("raw_amount"))
    except (TypeError, ValueError):
        price_raw = None

    url = tile.get("productDetailsUrl", "")
    # Drop Apple's tracking query string to keep the SMS short.
    url = urllib.parse.urljoin(BASE_URL, url.split("?")[0])

    dims = tile.get("filters", {}).get("dimensions", {}) or {}
    extras = []
    capacity = dims.get("dimensionCapacity")
    if capacity:
        extras.append(capacity.upper())
    year = dims.get("dimensionRelYear")
    if year:
        extras.append(str(year))
    if extras:
        title = f"{title} ({', '.join(extras)})"

    return {
        "part_number": tile.get("partNumber", url),
        "title": title,
        "price_display": price_display,
        "price_raw": price_raw,
        "url": url,
    }


def load_seen(state_file):
    try:
        with open(state_file, encoding="utf-8") as fh:
            return set(json.load(fh))
    except (OSError, ValueError):
        return set()


def save_seen(state_file, seen):
    with open(state_file, "w", encoding="utf-8") as fh:
        json.dump(sorted(seen), fh, indent=2)


def build_message(items, total_found):
    lines = [f"Apple CA refurb Mac mini: {total_found} in stock"]
    if len(items) != total_found:
        lines[0] += f" ({len(items)} matching your filters/new)"
    for i, item in enumerate(items, 1):
        lines.append("")
        lines.append(f"{i}) {item['title']} - {item['price_display']}")
        lines.append(item["url"])
    lines.append("")
    lines.append(f"All listings: {REFURB_URL}")
    return "\n".join(lines)


def send_sms(body):
    sid = os.environ.get("TWILIO_ACCOUNT_SID")
    token = os.environ.get("TWILIO_AUTH_TOKEN")
    from_number = os.environ.get("TWILIO_FROM_NUMBER")
    to_number = os.environ.get("SMS_TO_NUMBER")
    missing = [
        name
        for name, value in (
            ("TWILIO_ACCOUNT_SID", sid),
            ("TWILIO_AUTH_TOKEN", token),
            ("TWILIO_FROM_NUMBER", from_number),
            ("SMS_TO_NUMBER", to_number),
        )
        if not value
    ]
    if missing:
        raise RuntimeError(
            "Missing Twilio configuration: " + ", ".join(missing)
        )

    api_url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
    payload = urllib.parse.urlencode(
        {"To": to_number, "From": from_number, "Body": body}
    ).encode("utf-8")
    auth = base64.b64encode(f"{sid}:{token}".encode("utf-8")).decode("ascii")
    request = urllib.request.Request(
        api_url,
        data=payload,
        headers={
            "Authorization": f"Basic {auth}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Twilio API error {err.code}: {detail}") from err
    return result.get("sid", "unknown")


def main(argv):
    dry_run = "--dry-run" in argv
    load_env_file(ENV_FILE)

    only_new = env_bool("ONLY_NEW")
    notify_when_none = env_bool("NOTIFY_WHEN_NONE")
    state_file = os.environ.get(
        "STATE_FILE", os.path.join(SCRIPT_DIR, "seen_items.json")
    )
    max_price = None
    if os.environ.get("MAX_PRICE"):
        try:
            max_price = float(os.environ["MAX_PRICE"])
        except ValueError:
            print(f"Ignoring invalid MAX_PRICE: {os.environ['MAX_PRICE']!r}")

    print(f"Fetching {REFURB_URL} ...")
    html = fetch_page(REFURB_URL)
    tiles = parse_tiles(html)
    minis = [tile_details(t) for t in tiles if is_mac_mini(t)]
    print(f"Found {len(minis)} refurbished Mac mini listing(s).")

    items = minis
    if max_price is not None:
        items = [
            m for m in items
            if m["price_raw"] is not None and m["price_raw"] <= max_price
        ]
        print(f"{len(items)} at or under ${max_price:,.2f} CAD.")

    if only_new:
        seen = load_seen(state_file)
        new_items = [m for m in items if m["part_number"] not in seen]
        # Remember everything currently listed so items that sell out and
        # come back are treated as new again.
        save_seen(state_file, {m["part_number"] for m in items})
        print(f"{len(new_items)} not seen on a previous run.")
        items = new_items

    if not items and not notify_when_none:
        print("Nothing to report; not sending an SMS.")
        return 0

    if items:
        message = build_message(items, len(minis))
    else:
        message = (
            "Apple CA refurb Mac mini: nothing in stock right now.\n"
            f"{REFURB_URL}"
        )

    print("-" * 60)
    print(message)
    print("-" * 60)

    if dry_run:
        print("Dry run: SMS not sent.")
        return 0

    sms_sid = send_sms(message)
    print(f"SMS sent (Twilio message SID: {sms_sid}).")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as err:  # surface a clean one-line error for cron logs
        print(f"ERROR: {err}", file=sys.stderr)
        sys.exit(1)
