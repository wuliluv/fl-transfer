"""Read the Windows stable tag from GitHub. No installer is downloaded or run."""
from __future__ import annotations

import json
import re
import webbrowser
from http.client import HTTPException
from urllib.request import Request, urlopen

from . import __version__

RELEASES = "https://github.com/wuliluv/fl-transfer/releases"
API = "https://api.github.com/repos/wuliluv/fl-transfer/releases/latest"
_TAG = re.compile(r"v?([0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6})")


def _fetch_tag() -> str:
    # The public /latest redirect also works when the shared IP's API quota
    # has run out. Only inspect the final URL, never parse or execute HTML.
    headers = {"User-Agent": "FL-Transfer/" + __version__}
    try:
        with urlopen(Request(RELEASES + "/latest", headers=headers), timeout=4) as response:
            url = response.geturl()
        prefix = RELEASES + "/tag/"
        if url.startswith(prefix) and _TAG.fullmatch(url[len(prefix):]):
            return url[len(prefix):]
    except (OSError, HTTPException):
        pass
    headers["Accept"] = "application/vnd.github+json"
    with urlopen(Request(API, headers=headers), timeout=4) as response:
        release = json.loads(response.read(512 * 1024))
    if isinstance(release, dict) and not release.get("draft") and not release.get("prerelease"):
        tag = release.get("tag_name")
        if isinstance(tag, str) and _TAG.fullmatch(tag):
            return tag
    raise ValueError("No stable Windows release")


def check() -> dict:
    result = {"current": __version__}
    try:
        tag = _fetch_tag()
        match = _TAG.fullmatch(tag)
        if not match:
            raise ValueError("Unexpected release tag")
        if tuple(map(int, match[1].split("."))) > tuple(map(int, __version__.split("."))):
            result["available"] = tag
    except (OSError, HTTPException, ValueError):
        result["error"] = "暂时无法检查更新，请稍后重试。"
    return result


def open_release(tag: str) -> bool:
    if not isinstance(tag, str) or not _TAG.fullmatch(tag):
        return False
    return webbrowser.open(RELEASES + "/tag/" + tag)
