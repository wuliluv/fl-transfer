"""Check stable releases and hand a verified installer to Inno Setup on Windows."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from . import __version__, diagnostics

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
        if _newer(match[1]):
            result["available"] = tag
    except (OSError, HTTPException, ValueError):
        result["error"] = "暂时无法检查更新，请稍后重试。"
    return result


def check_mac() -> dict:
    """Only offer published releases carrying a disk image for this Mac's CPU."""
    import platform
    result = {"current": __version__}
    try:
        headers = {"User-Agent": "FL-Transfer/" + __version__, "Accept": "application/vnd.github+json"}
        request = Request(API.removesuffix("/latest") + "?per_page=20", headers=headers)
        with urlopen(request, timeout=6) as response:
            releases = json.loads(response.read(2 * 1024 * 1024))
        if not isinstance(releases, list):
            raise ValueError("Missing release list")
        arch = platform.machine()
        candidates = []
        for release in releases:
            if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
                continue
            tag = release.get("tag_name")
            match = _TAG.fullmatch(tag) if isinstance(tag, str) else None
            if not match or not _newer(match[1]):
                continue
            filename = f"FL-Transfer-{match[1]}-macos-{arch}.dmg"
            if any(isinstance(a, dict) and a.get("name") == filename and a.get("state") == "uploaded"
                   for a in release.get("assets") or ()):
                candidates.append((tuple(map(int, match[1].split("."))), tag))
        if candidates:
            result["available"] = max(candidates)[1]
    except (OSError, HTTPException, ValueError, TypeError):
        result["error"] = "暂时无法检查 Mac 更新，请稍后重试。"
    return result


def open_release(tag: str) -> bool:
    if not isinstance(tag, str) or not _TAG.fullmatch(tag):
        return False
    return webbrowser.open(RELEASES + "/tag/" + tag)


def _newer(version: str) -> bool:
    return tuple(map(int, version.split("."))) > tuple(map(int, __version__.split(".")))


class UpdateError(Exception):
    pass


class Cancelled(Exception):
    pass


_MAX_SETUP = 256 * 1024 * 1024
_CHUNK = 128 * 1024
_HOSTS = {"github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com",
          "github-releases.githubusercontent.com"}


def _asset(tag: str, name: str):
    # Both the repository and filenames are fixed here. Never execute a URL or
    # a path supplied by the WebView, a release description or a checksum file.
    request = Request(f"{RELEASES}/download/{tag}/{name}", headers={"User-Agent": "FL-Transfer/" + __version__})
    response = urlopen(request, timeout=15)
    url = urlsplit(response.geturl())
    if url.scheme != "https" or url.hostname not in _HOSTS:
        response.close()
        raise UpdateError("下载地址不属于 GitHub，已停止更新。")
    return response


def _checksum(tag: str, filename: str) -> str:
    with _asset(tag, "SHA256SUMS.txt") as response:
        body = response.read(65537)
    if len(body) <= 65536:
        pattern = rb"([0-9a-fA-F]{64})  " + re.escape(filename.encode("ascii"))
        matches = [m[1] for line in body.splitlines() if (m := re.fullmatch(pattern, line))]
        if len(matches) == 1:
            return matches[0].decode("ascii").lower()
    raise UpdateError("发布页缺少有效的安装包校验值，请稍后重试。")


def _stage(token: str) -> Path:
    return Path(tempfile.gettempdir()) / ("FLTransfer-Update-" + token)


def _cleanup(folder: Path) -> None:
    # Setup may still be releasing its own executable when it restarts the app.
    for _ in range(20):
        try:
            for name in ("setup.exe", "ready", "resume.json"):
                (folder / name).unlink(missing_ok=True)
            folder.rmdir()
            return
        except FileNotFoundError:
            return
        except PermissionError:
            time.sleep(.25)
        except OSError:
            return


def resume(token: str) -> tuple[str, str]:
    """Read only our update handoff, never a command line or executable from it."""
    if not re.fullmatch(r"[0-9a-f]{32}", token):
        return "", ""
    folder = _stage(token)
    try:
        data = json.loads((folder / "resume.json").read_text("utf8"))
        source = data.get("source")
        if not isinstance(source, str) or Path(source).suffix.lower() not in (".flp", ".zip") or not os.path.isfile(source):
            source = ""
        ok = data.get("version") == __version__
    except (OSError, ValueError, AttributeError):
        return "", ""
    threading.Thread(target=_cleanup, args=(folder,), daemon=True).start()
    diagnostics.write("更新", f"已更新到 v{__version__}" if ok else "覆盖安装未完成，已返回原版本。", "info" if ok else "error")
    return source, "ok" if ok else "failed"


def _installer_args(folder: Path, root: Path, token: str) -> list[str]:
    args = [str(folder / "setup.exe"), "/SP-", "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
            "/NOCLOSEAPPLICATIONS", "/NORESTARTAPPLICATIONS", f"/DIR={root}",
            f"/FLUPDATE={os.getpid()}", f"/FLTOKEN={token}"]
    if not any(p.with_suffix(".exe").is_file() for p in root.glob("unins???.dat")):
        args.append("/FLPORTABLE=1")
    return args


class Updater:
    """One update per application. The bridge worker downloads while the UI polls progress."""
    def __init__(self):
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self.progress = {"phase": "idle"}

    def cancel(self):
        with self._lock:
            if self.progress["phase"] in ("checking", "downloading"):
                self._cancel.set()
                return True
        return False

    def _check_cancelled(self):
        if self._cancel.is_set():
            raise Cancelled

    def _download(self, tag: str, filename: str, target: Path):
        digest = _checksum(tag, filename)
        self._check_cancelled()
        hasher = hashlib.sha256()
        received = 0
        with _asset(tag, filename) as response, target.open("xb") as output:
            total = int(response.headers.get("Content-Length", 0))
            if total < 0 or total > _MAX_SETUP:
                raise UpdateError("安装包大小异常，已停止更新。")
            while True:
                self._check_cancelled()
                chunk = response.read(_CHUNK)
                if not chunk:
                    break
                received += len(chunk)
                if received > _MAX_SETUP:
                    raise UpdateError("安装包大小异常，已停止更新。")
                output.write(chunk)
                hasher.update(chunk)
                self.progress = {"phase": "downloading", "received": received, "total": total}
        if not received or (total and received != total) or hasher.hexdigest() != digest:
            raise UpdateError("安装包不完整或 SHA-256 校验失败，已停止安装。请重新下载。")

    def install(self, tag: str, source: str, close) -> dict:
        if sys.platform != "win32" or not getattr(sys, "frozen", False):
            return {"ok": False, "error": "一键更新仅适用于 Windows 安装版和便携版。"}
        match = _TAG.fullmatch(tag) if isinstance(tag, str) else None
        if not match or not _newer(match[1]):
            return {"ok": False, "error": "版本号无效或已是最新版本。"}
        with self._lock:
            if self.progress["phase"] != "idle":
                return {"ok": False, "error": "正在更新，请勿重复操作。"}
            self._cancel.clear()
            self.progress = {"phase": "checking"}
        folder = None
        handed_off = False
        try:
            root = Path(sys.executable).resolve().parent
            if _fetch_tag() != tag:
                raise UpdateError("最新版本发生变化，请重新检查更新。")
            self._check_cancelled()
            token = secrets.token_hex(16)
            stage = _stage(token)
            stage.mkdir(mode=0o700)
            folder = stage
            diagnostics.write("更新", f"开始下载 {tag}")
            self._download(tag, f"FL-Transfer-Setup-{match[1]}-x64.exe", folder / "setup.exe")
            with self._lock:
                self._check_cancelled()
                self.progress = {"phase": "installing"}
            (folder / "resume.json").write_text(json.dumps({"version": match[1], "source": source}), "utf8")
            process = subprocess.Popen(_installer_args(folder, root, token), cwd=folder)
            # Wait for Setup to pass its preflight and obtain a handle to this process.
            # A blocked or failed launch leaves the current app open for a retry.
            deadline = time.monotonic() + 90
            while not (folder / "ready").is_file():
                if process.poll() is not None or time.monotonic() >= deadline:
                    raise UpdateError("安装程序未能准备就绪，请检查目录权限和可用空间后重试。")
                time.sleep(.1)
            diagnostics.write("更新", f"已校验 {tag}，正在退出并覆盖安装。")
            close()
            handed_off = True
            return {"ok": True}
        except Cancelled:
            diagnostics.write("更新", "已取消下载。")
            return {"ok": False, "cancelled": True}
        except (UpdateError, OSError, HTTPException, ValueError) as exc:
            message = str(exc) if isinstance(exc, UpdateError) else "更新失败，请检查网络和安装目录权限后重试。"
            diagnostics.write("更新", f"{message} ({type(exc).__name__})", "error")
            return {"ok": False, "error": message}
        finally:
            if not handed_off:
                if folder is not None:
                    _cleanup(folder)
                with self._lock:
                    self.progress = {"phase": "idle"}
