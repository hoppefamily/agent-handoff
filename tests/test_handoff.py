import io
import json
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import datetime, timedelta
from email.message import Message
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import handoff
import pytest

UPLOAD_URL = "https://acct.blob.core.windows.net/%24web?si=upload&sig=SECRET"
WEB_URL = "https://acct.z1.web.core.windows.net/"


@pytest.fixture
def storage(monkeypatch: pytest.MonkeyPatch) -> dict[str, urllib.request.Request]:
    """Stands in for Azure: keeps what is uploaded and serves it at its web address."""
    stored: dict[str, urllib.request.Request] = {}

    def urlopen(request: Any, timeout: int) -> io.BytesIO:
        if isinstance(request, urllib.request.Request):
            name = request.full_url.partition("%24web/")[2].partition("?")[0]
            stored[WEB_URL + name] = request
            return io.BytesIO()
        if request not in stored:
            raise urllib.error.HTTPError(request, 404, "Not Found", Message(), io.BytesIO())
        body = stored[request].data
        assert isinstance(body, bytes)
        return io.BytesIO(body)

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setenv("HANDOFF_UPLOAD_URL", UPLOAD_URL)
    monkeypatch.setenv("HANDOFF_WEB_URL", WEB_URL)
    return stored


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Callable[..., Any]:
    def call(*args: str) -> tuple[int, str, str]:
        monkeypatch.setattr(sys, "argv", ["handoff", *args])
        code = handoff.main()
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return call


def test_markdown_comes_back_unchanged(storage, run, tmp_path: Path) -> None:
    text = "# Übergabe </script>\n\n| a | b |\n|---|---|\n| 1 | <b>2</b> |\n"
    file = tmp_path / "note.md"
    file.write_text(text, encoding="utf-8")
    code, out, _ = run("put", str(file))
    assert code == 0
    assert run("get", out.strip())[1] == text + "\n"


def expiry_headers(request: urllib.request.Request) -> dict[str, str]:
    return {name.lower(): value for name, value in request.header_items()}


def test_upload_expires_and_never_overwrites(storage, run, tmp_path: Path) -> None:
    file = tmp_path / "note.md"
    file.write_text("Text")
    url = run("put", str(file), "--ttl", "30m")[1].strip()
    request = storage[url]
    assert request.method == "PUT"
    assert request.full_url.endswith("?si=upload&sig=SECRET")
    headers = expiry_headers(request)
    assert headers["x-ms-expiry-option"] == "RelativeToNow"
    assert headers["x-ms-expiry-time"] == "1800000"
    assert headers["x-ms-blob-cache-control"] == "no-store"
    assert headers["if-none-match"] == "*"


def test_default_ttl_is_one_hour(storage, run, tmp_path: Path) -> None:
    file = tmp_path / "note.md"
    file.write_text("Text")
    url = run("put", str(file))[1].strip()
    assert expiry_headers(storage[url])["x-ms-expiry-time"] == "3600000"


@pytest.mark.parametrize(
    ("ttl", "milliseconds"),
    [("2h", "7200000"), ("8h", "28800000"), ("1d", "86400000"), ("7d", "604800000")],
)
def test_longer_ttl_is_sent_on_upload(
    storage, run, tmp_path: Path, ttl: str, milliseconds: str
) -> None:
    file = tmp_path / "note.md"
    file.write_text("Text")
    url = run("put", str(file), "--ttl", ttl)[1].strip()
    assert expiry_headers(storage[url])["x-ms-expiry-time"] == milliseconds


def test_html_is_uploaded_unchanged(storage, run, tmp_path: Path) -> None:
    file = tmp_path / "page.html"
    file.write_text("<!DOCTYPE html><p>Hallo</p>")
    url = run("put", str(file))[1].strip()
    assert run("get", url)[1] == "<!DOCTYPE html><p>Hallo</p>\n"


def test_reads_markdown_from_stdin(storage, run, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Hallo"))
    url = run("put", "-")[1].strip()
    assert run("get", url)[1] == "# Hallo\n"


def test_page_escapes_html_and_shows_local_expiry() -> None:
    expires = datetime(2026, 7, 1, 14, 0, tzinfo=ZoneInfo("Europe/Berlin"))
    page = handoff.render("# <img src=x>\n\n<script>alert(1)</script>", "<img src=x>", expires)
    assert "<img" not in page
    assert "<script>alert" not in page
    assert "Available until 2026-07-01 14:00 CEST" in page


def test_expired_address_says_so(storage, run) -> None:
    code, out, err = run("get", WEB_URL + "h/gone.html")
    assert (code, out) == (1, "")
    assert "expired" in err


def test_refused_upload_does_not_reveal_the_key(
    storage, run, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def refuse(request: urllib.request.Request, timeout: int) -> None:
        headers = Message()
        headers["x-ms-error-code"] = "AuthorizationPermissionMismatch"
        raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", headers, io.BytesIO())

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    file = tmp_path / "note.md"
    file.write_text("Text")
    code, out, err = run("put", str(file))
    assert (code, out) == (1, "")
    assert "403, AuthorizationPermissionMismatch" in err
    assert "SECRET" not in err


def test_unknown_time_zone_is_refused(
    storage, run, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HANDOFF_TIMEZONE", "Mars/Olympus")
    file = tmp_path / "note.md"
    file.write_text("Text")
    code, _, err = run("put", str(file))
    assert code == 1
    assert "Mars/Olympus" in err
    assert storage == {}


def test_empty_input_is_refused(storage, run, tmp_path: Path) -> None:
    file = tmp_path / "note.md"
    file.write_text(" \n")
    assert run("put", str(file))[0] == 1
    assert storage == {}


def test_config_file_is_used_without_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("HANDOFF_UPLOAD_URL", raising=False)
    monkeypatch.delenv("HANDOFF_WEB_URL", raising=False)
    config = tmp_path / "config.json"
    monkeypatch.setattr(handoff, "CONFIG_FILE", config)
    with pytest.raises(handoff.HandoffError, match="not configured"):
        handoff.load_config()
    config.write_text(json.dumps({"upload_url": UPLOAD_URL, "web_url": WEB_URL}))
    assert handoff.load_config() == (UPLOAD_URL, WEB_URL)


def test_half_an_environment_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HANDOFF_UPLOAD_URL", UPLOAD_URL)
    monkeypatch.delenv("HANDOFF_WEB_URL", raising=False)
    with pytest.raises(handoff.HandoffError, match="incomplete"):
        handoff.load_config()


@pytest.mark.parametrize("text", ["0m", "0d", "8d", "169h", "60", "-5m", "1w"])
def test_ttl_outside_the_limits_is_refused(text: str) -> None:
    with pytest.raises(handoff.argparse.ArgumentTypeError):
        handoff.parse_ttl(text)


def test_ttl_limits() -> None:
    assert handoff.parse_ttl("1m") == timedelta(minutes=1)
    assert handoff.parse_ttl("1h") == timedelta(hours=1)
    assert handoff.parse_ttl("24h") == timedelta(hours=24)
    assert handoff.parse_ttl("1d") == timedelta(days=1)
    assert handoff.parse_ttl("7d") == timedelta(days=7)


def test_lifecycle_keeps_the_longest_ttl() -> None:
    policy = json.loads(
        (Path(__file__).resolve().parents[1] / "storage" / "lifecycle.json").read_text(
            encoding="utf-8"
        )
    )
    days = policy["rules"][0]["definition"]["actions"]["baseBlob"]["delete"][
        "daysAfterCreationGreaterThan"
    ]
    assert timedelta(days=days) >= handoff.MAX_TTL
