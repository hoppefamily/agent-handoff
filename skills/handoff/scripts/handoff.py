#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["markdown-it-py==4.4.0", "tzdata"]
# ///
"""Hand work from one agent to another as a web page that deletes itself.

put  uploads a Markdown or HTML file and prints its address.
get  prints what was handed over; it needs the address and no credentials.
"""

import argparse
import base64
import html
import json
import os
import re
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from markdown_it import MarkdownIt

CONFIG_FILE = Path.home() / ".config" / "agent-handoff" / "config.json"
# The first version of the storage API that accepts an expiry on upload.
API_VERSION = "2023-08-03"
# The storage's lifecycle rule deletes everything under this folder after a week.
FOLDER = "h"
MIN_TTL = timedelta(minutes=1)
MAX_TTL = timedelta(days=7)
TIMEOUT_SECONDS = 30
SOURCE = re.compile(r'<script type="text/plain" id="handoff-source">([A-Za-z0-9+/=]*)</script>')

# No scripts and no outside requests: the text may quote anything, and an
# external image would tell its host that the page was opened.
PAGE = """<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy"
 content="default-src 'none'; style-src 'unsafe-inline'; img-src data:">
<title>{title}</title>
<style>
:root {{ color-scheme: light dark; --line: light-dark(#d5d9de, #3b424a);
  --soft: light-dark(#f2f4f6, #1d2227); --muted: light-dark(#59636e, #a0aab4); }}
body {{ margin: 0 auto; max-width: 46rem; padding: 1.5rem 1.25rem 4rem;
  font: 1.2rem/1.6 system-ui, sans-serif; overflow-wrap: break-word;
  background: light-dark(#fff, #14181c); color: light-dark(#1a1f24, #e8ecef); }}
h1, h2, h3 {{ line-height: 1.25; margin: 2rem 0 .6rem; }}
a {{ color: light-dark(#0b5cad, #7db8f5); }}
.expiry {{ color: var(--muted); font-size: 1rem; margin: 0; }}
pre, code {{ font-family: ui-monospace, Menlo, Consolas, monospace; font-size: .95em; }}
code, pre {{ background: var(--soft); border-radius: .3rem; }}
code {{ padding: .1em .3em; }}
pre {{ padding: 1rem; overflow-x: auto; }}
pre code {{ padding: 0; }}
table {{ border-collapse: collapse; display: block; overflow-x: auto; }}
th, td {{ border: 1px solid var(--line); padding: .4rem .7rem; text-align: left; }}
blockquote {{ margin: 1rem 0; padding-left: 1rem; border-left: 3px solid var(--line); }}
</style>
</head>
<body>
<p class="expiry">Available until {expires}</p>
<main>
{body}</main>
<script type="text/plain" id="handoff-source">{source}</script>
</body>
</html>
"""


class HandoffError(Exception):
    """A failure the calling agent can act on; its text never holds the SAS."""


def parse_ttl(text: str) -> timedelta:
    match = re.fullmatch(r"(\d+)([mhd])", text)
    if match is None:
        raise argparse.ArgumentTypeError("use minutes, hours or days, for example 30m, 2h or 3d")
    amount = int(match[1])
    unit = match[2]
    if unit == "m":
        ttl = timedelta(minutes=amount)
    elif unit == "h":
        ttl = timedelta(hours=amount)
    else:
        ttl = timedelta(days=amount)
    if not MIN_TTL <= ttl <= MAX_TTL:
        raise argparse.ArgumentTypeError("must be between 1m and 7d")
    return ttl


def load_config() -> tuple[str, str]:
    """The upload and web addresses, from the environment or the config file."""
    upload, web = os.environ.get("HANDOFF_UPLOAD_URL"), os.environ.get("HANDOFF_WEB_URL")
    if upload is None and web is None:
        if not CONFIG_FILE.exists():
            raise HandoffError(
                f"not configured: set HANDOFF_UPLOAD_URL and HANDOFF_WEB_URL, or create {CONFIG_FILE}"
            )
        config = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        upload, web = config.get("upload_url"), config.get("web_url")
    if not upload or not web:
        raise HandoffError(
            "incomplete configuration: the upload and the web address are both needed"
        )
    if not upload.startswith("https://") or not web.startswith("https://"):
        raise HandoffError("the upload and the web address must start with https://")
    return upload, web


def render(markdown: str, title: str, expires: datetime) -> str:
    parser = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])
    return PAGE.format(
        title=html.escape(title),
        expires=expires.strftime("%Y-%m-%d %H:%M %Z"),
        body=parser.render(markdown),
        source=base64.b64encode(markdown.encode()).decode(),
    )


def local_zone() -> ZoneInfo:
    """The reader's time zone; the machine this runs on is often a server in UTC."""
    name = os.environ.get("HANDOFF_TIMEZONE", "UTC")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise HandoffError(f"HANDOFF_TIMEZONE is not a time zone: {name}") from None


def find_title(markdown: str) -> str:
    heading = re.search(r"^# +(.+?)\s*$", markdown, re.MULTILINE)
    return heading[1] if heading else "Handoff"


def upload(page: str, ttl: timedelta, upload_url: str, web_url: str) -> str:
    # The address is the only protection, so it carries 128 random bits.
    name = f"{FOLDER}/{secrets.token_hex(16)}.html"
    target = urllib.parse.urlsplit(upload_url)
    request = urllib.request.Request(
        target._replace(path=f"{target.path.rstrip('/')}/{name}").geturl(),
        data=page.encode(),
        method="PUT",
        headers={
            "Content-Type": "text/html; charset=utf-8",
            "If-None-Match": "*",
            "x-ms-version": API_VERSION,
            "x-ms-blob-type": "BlockBlob",
            "x-ms-blob-content-type": "text/html; charset=utf-8",
            "x-ms-blob-cache-control": "no-store",
            "x-ms-expiry-option": "RelativeToNow",
            "x-ms-expiry-time": str(ttl // timedelta(milliseconds=1)),
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS):
            pass
    except urllib.error.HTTPError as error:
        with error:
            code = error.headers.get("x-ms-error-code", "no error code")
            raise HandoffError(f"upload refused: HTTP {error.code}, {code}") from None
    return f"{web_url.rstrip('/')}/{name}"


def put(path: str, ttl: timedelta) -> str:
    upload_url, web_url = load_config()
    text = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    if not text.strip():
        raise HandoffError("nothing to hand over: the input is empty")
    if Path(path).suffix.lower() not in {".html", ".htm"}:
        text = render(text, find_title(text), datetime.now(local_zone()) + ttl)
    return upload(text, ttl, upload_url, web_url)


def get(url: str) -> str:
    if not url.startswith("https://"):
        raise HandoffError("the address must start with https://")
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT_SECONDS) as response:
            page = response.read().decode()
    except urllib.error.HTTPError as error:
        with error:
            if error.code == 404:
                raise HandoffError("not found: the handoff has expired or never existed") from None
            raise HandoffError(f"download refused: HTTP {error.code}") from None
    source = SOURCE.search(page)
    return base64.b64decode(source[1]).decode() if source else page


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    put_parser = commands.add_parser("put", help="upload a file and print its address")
    put_parser.add_argument("file", help="Markdown or .html file; - reads Markdown from stdin")
    put_parser.add_argument("--ttl", type=parse_ttl, default="1h", help="1m to 7d, default 1h")
    get_parser = commands.add_parser("get", help="print what was handed over")
    get_parser.add_argument("url")
    args = parser.parse_args()
    try:
        print(put(args.file, args.ttl) if args.command == "put" else get(args.url))
    except (HandoffError, OSError) as error:
        print(f"handoff: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
