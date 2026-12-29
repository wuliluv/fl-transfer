"""Favorites and reusable local snapshots of clips, individual tracks and routed groups."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from . import storage

CHANNEL, PATTERN = "channel", "pattern"


@dataclass(frozen=True)
class Favorite:
    path: str       # 工程文件的绝对路径，原样保存（不做 normcase，便于展示）
    key: str        # "c58" 或 "p3"，与 model.Clip.key 一致
    name: str       # 人类可读名字，例如 "Soul Lead - Filter frequency"
    kind: str       # "channel" 或 "pattern"
    project: str    # 工程文件名，例如 "glo.flp"，只用于展示

    asset: str = ""
    saved_key: str = ""

    @property
    def saved(self) -> Path | None:
        if not self.asset or self.asset != Path(self.asset).name or self.asset in (".", ".."):
            return None
        if Path(self.asset).suffix.lower() not in {".flp", ".fst"}:
            return None
        return _store().parent / "收藏" / self.asset

    @property
    def is_pattern(self) -> bool:
        return self.kind == PATTERN

    @property
    def label(self) -> str:
        return f"{self.name} · {self.project}"


def _store() -> Path:
    return storage.persistent("favorites.json")


def _same(a: str, b: str) -> bool:
    """两个工程路径是否同一个文件：大小写与斜杠方向都不计较。"""
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _same_key(a: str, b: str) -> bool:
    """比较键（"c58" / "p3"）：原样比，只是不区分大小写。"""
    return a.lower() == b.lower()


def _entry(obj) -> Favorite | None:
    """把 JSON 里的一条记录还原成 Favorite，字段不对劲就返回 None（该条静默跳过）。"""
    if not isinstance(obj, dict):
        return None
    path, key, name, kind = obj.get("path"), obj.get("key"), obj.get("name"), obj.get("kind")
    if not all(isinstance(v, str) and v for v in (path, key, name, kind)):
        return None
    project = obj.get("project")
    if not isinstance(project, str) or not project:
        project = Path(path).name            # 老文件没写 project 时从 path 推出来
    asset, saved_key = obj.get("asset"), obj.get("savedKey")
    return Favorite(path, key, name, kind, project, asset if isinstance(asset, str) else "",
                    saved_key if isinstance(saved_key, str) else "")


def load() -> list[Favorite]:
    """读收藏列表；文件不在、坏了、格式不对，都只返回能读出来的那部分。"""
    try:
        data = json.loads(_store().read_text(encoding="utf-8"))
    except Exception:                       # 收藏只是便利功能：读不出来就当没有
        return []
    if not isinstance(data, list):
        return []
    out = []
    for obj in data:
        item = _entry(obj)
        if item is not None:
            out.append(item)
    return out


def save(items: Iterable[Favorite]) -> None:
    """原子写回收藏文件（同目录临时文件 + os.replace）；失败时只让 OSError 出去。"""
    target = _store()
    target.parent.mkdir(parents=True, exist_ok=True)
    data = [{"path": f.path, "key": f.key, "name": f.name, "kind": f.kind, "project": f.project,
             **({"asset": f.asset, "savedKey": f.saved_key} if f.asset else {})}
            for f in items]
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    fd, tmp = tempfile.mkstemp(dir=str(target.parent), prefix=".favorites-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _index(items: list[Favorite], path: str, key: str) -> int:
    """返回同 path + key 的那条在列表里的下标，没有就返回 -1。"""
    for i, item in enumerate(items):
        if _same(item.path, path) and _same_key(item.key, key):
            return i
    return -1


def find(path: str, key: str) -> Favorite | None:
    items = load()
    at = _index(items, path, key)
    return items[at] if at >= 0 else None


def store_copy(path: str, key: str, name: str, kind: str, raw: bytes, saved_key: str = "") -> Favorite:
    """Persist the reusable part only, with no copy of the source project or its arrangement."""
    from .export import safe_name

    suffix = ".fst" if kind == "mixer" else ".flp"
    digest = hashlib.sha256(raw).hexdigest()[:20]
    asset = f"{safe_name(name, key)} - {digest}{suffix}"
    item = Favorite(path, key, name, kind, Path(path).name, asset, saved_key)
    output = item.saved
    if not output:
        raise ValueError("无效的收藏文件名。")
    if not output.is_file():
        storage.atomic_write(output, raw)
    elif output.read_bytes() != raw:
        raise OSError("本地收藏已被修改，请先将修改过的文件移出收藏目录。")
    items = load()
    at = _index(items, path, key)
    if at < 0:
        items.append(item)
    else:
        items[at] = item
    save(items)
    return item


def add(path: str, key: str, name: str, kind: str) -> Favorite:
    """收藏一条；已经有同 path + key 的就地更新名字和类型，不新增一条。"""
    item = Favorite(path, key, name, kind, Path(path).name)
    items = load()
    at = _index(items, path, key)
    if at < 0:
        items.append(item)
    else:
        items[at] = item
    save(items)
    return item


def remove(path: str, key: str) -> bool:
    """取消收藏，返回是否真的删掉了一条。"""
    items = load()
    at = _index(items, path, key)
    if at < 0:
        return False
    previous = items.pop(at)
    save(items)
    asset = previous.saved
    if asset and not any(item.saved == asset for item in items):
        # Retain hand-edited files and anything not written by store_copy.
        try:
            if asset.is_file() and not asset.is_symlink():
                digest = hashlib.sha256(asset.read_bytes()).hexdigest()[:20]
                if asset.stem.endswith(" - " + digest):
                    asset.unlink()
        except OSError:
            pass
    return True


def has(path: str, key: str) -> bool:
    return _index(load(), path, key) >= 0


def toggle(path: str, key: str, name: str, kind: str) -> bool:
    """没收藏就加上（返回 True），已收藏就去掉（返回 False）。"""
    if remove(path, key):
        return False
    add(path, key, name, kind)
    return True


def for_project(path: str) -> list[Favorite]:
    """同一个工程下的收藏，保持文件里的原顺序。"""
    return [item for item in load() if _same(item.path, path)]


def clear() -> None:
    save([])
