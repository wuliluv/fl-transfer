"""Resolve preview audio for one open project. ZIP members never become disk files."""
from __future__ import annotations

import os
import re
import secrets
import unicodedata
import zipfile
import zlib
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

from . import export, peaks
from .transfer import TransferError

PREFIX = "/__audio/"
TYPES = {".wav": "audio/wav", ".wave": "audio/wav", ".mp3": "audio/mpeg", ".flac": "audio/flac",
         ".ogg": "audio/ogg", ".oga": "audio/ogg", ".opus": "audio/ogg", ".m4a": "audio/mp4",
         ".aac": "audio/aac", ".aif": "audio/aiff", ".aiff": "audio/aiff", ".wma": "audio/x-ms-wma"}
READ_ERRORS = (OSError, EOFError, RuntimeError, zipfile.BadZipFile, zlib.error)


@dataclass(frozen=True)
class Audio:
    path: Path
    mime: str
    member: zipfile.ZipInfo | None = None

    @contextmanager
    def open(self):
        if self.member is None:
            with self.path.open("rb") as stream:
                yield stream, os.fstat(stream.fileno()).st_size
        else:
            with zipfile.ZipFile(self.path) as archive, archive.open(self.member) as stream:
                yield stream, self.member.file_size

    def waveform(self):
        if self.mime != "audio/wav":
            return None
        try:
            with self.open() as (stream, size):
                return peaks.read(stream, 320, file_size=size)
        except READ_ERRORS:
            return None


def _normalized(name: str) -> PureWindowsPath:
    return PureWindowsPath(unicodedata.normalize("NFC", name).casefold())


def _names(info: zipfile.ZipInfo):
    yield _normalized(info.filename)
    if not info.flag_bits & 0x800 and not info.filename.isascii():
        # Some FL archives have UTF-8 member names but lack the ZIP UTF-8 flag.
        try:
            yield _normalized(info.filename.encode("cp437").decode("utf8"))
        except UnicodeError:
            pass


class Previews:
    """Only random URLs issued to the current view can be used by the local player."""
    def __init__(self, project: str):
        self.project = Path(project).absolute()
        self.home = str(self.project.parent)
        self.urls: dict[str, Audio] = {}
        self.prefix = PREFIX + secrets.token_urlsafe(24) + "/"
        self.members: dict[str, list[tuple[PureWindowsPath, zipfile.ZipInfo]]] = {}
        self.zipped = zipfile.is_zipfile(self.project)
        if self.zipped:
            with zipfile.ZipFile(self.project) as archive:
                for info in archive.infolist():
                    if info.is_dir():
                        continue
                    for path in set(_names(info)):
                        if path.suffix in TYPES:
                            self.members.setdefault(path.name, []).append((path, info))

    def resolve(self, key: str, raw: str) -> tuple[str, str]:
        name = _normalized(raw)
        mime = TYPES.get(name.suffix)
        if not mime:
            return "", "此格式暂不支持试听。"
        url = self.prefix + key
        self.urls.pop(url, None)
        matches = self.members.get(name.name, [])
        for depth, part in enumerate(reversed(name.parts[:-1]), 2):
            if len(matches) < 2:
                break
            closer = [(p, i) for p, i in matches if len(p.parts) >= depth and p.parts[-depth] == part]
            if not closer:
                break
            matches = closer
        candidates = {entry for _, entry in matches}
        if len(candidates) > 1:
            return "", "ZIP 中有多份同名采样，无法确定工程使用的是哪一份。请在 FL 中重新定位采样并保存。"
        if candidates:
            member = candidates.pop()
            if member.flag_bits & 1:
                return "", "ZIP 中的采样已加密，请先解压后再打开工程。"
            if not member.file_size:
                return "", "ZIP 中的采样文件是空的，请重新打包原始音频。"
            self.urls[url] = Audio(self.project, mime, member)
            return url, ""

        path = Path(export.sample_path(self.home, raw))
        try:
            if name.drive.startswith("\\\\"):
                # A project file cannot initiate a connection to an arbitrary network share.
                reason = "原路径指向网络共享，未自动连接。"
            elif path.is_file():
                return self._local(url, path, mime)
            elif raw.startswith("%") and "%" in str(path):
                reason = "本机无法解析工程记录的 FL 素材目录。"
            elif re.search(r"[/\\](?:temp|tmp|var[/\\]folders)[/\\]", raw, re.I):
                reason = "工程记录的是临时路径，本机找不到该文件。"
            elif (os.name == "nt" and raw.startswith(("/Users/", "/Volumes/"))) or (os.name != "nt" and name.drive):
                reason = "工程记录的是其他系统上的路径，本机找不到该文件。"
            elif not path.parent.is_dir():
                reason = "本机找不到工程记录的采样目录。"
            else:
                reason = "原位置没有这个文件，可能已移动或改名。"
            nearby = export._find_nearby(self.home, raw, reject_ambiguous=True)
            if nearby:
                return self._local(url, nearby, mime)
        except TransferError:
            return "", "工程目录中有多份同名采样，无法确定使用哪一份。请在 FL 中重新定位采样并保存。"
        except PermissionError:
            return "", "没有权限读取采样，请检查文件和目录的访问权限。"
        except OSError:
            return "", "无法读取采样，请检查文件路径和磁盘连接。"
        where = "ZIP 和工程目录" if self.zipped else "工程目录"
        return "", reason + where + "中也未匹配到。请将采样放到工程旁边，再重新打开。"

    def _local(self, url: str, path: Path, mime: str) -> tuple[str, str]:
        if not path.stat().st_size:
            return "", "采样文件是空的，请用完整的音频文件替换。"
        self.urls[url] = Audio(path, mime)
        return url, ""


def _range(header: str, size: int) -> tuple[int, int] | None:
    """Inclusive HTTP byte range, including suffixes and WebKit's initial 0-1 probe."""
    if not header:
        return 0, size - 1
    match = re.fullmatch(r"bytes=(\d{0,20})-(\d{0,20})", header.strip())
    if not match or not any(match.groups()):
        return None
    first, last = match.groups()
    start = int(first) if first else max(0, size - int(last))
    end = min(size - 1, int(last)) if first and last else size - 1
    return (start, end) if start <= end else None


def serve_audio(handler, audio: Audio | None) -> None:
    if not audio:
        handler.send_error(404)
        return
    sent = False
    try:
        with audio.open() as (stream, size):
            header = handler.headers.get("Range", "")
            requested = _range(header, size)
            if requested is None:
                handler.send_response(416)
                handler.send_header("Content-Range", f"bytes */{size}")
                handler.send_header("Content-Length", "0")
                handler.end_headers()
                return
            start, end = requested
            if start:
                stream.seek(start)
            remaining = end - start + 1
            handler.send_response(206 if header else 200)
            handler.send_header("Content-Type", audio.mime)
            handler.send_header("X-Content-Type-Options", "nosniff")
            handler.send_header("Cache-Control", "no-store")
            handler.send_header("Accept-Ranges", "bytes")
            handler.send_header("Content-Length", str(remaining))
            if header:
                handler.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            handler.end_headers()
            sent = True
            if handler.command != "HEAD":
                while remaining:
                    chunk = stream.read(min(remaining, 65536))
                    if not chunk:
                        break
                    handler.wfile.write(chunk)
                    remaining -= len(chunk)
    except READ_ERRORS:
        if not sent:
            handler.send_error(404)
