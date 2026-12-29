"""Prepare mixer cards on project open. Only favorites outlive the open project."""
from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

from . import export, favorites, flp, routing
from .transfer import Transfer, TransferError


@dataclass
class Bundle:
    group: routing.Group
    raw: bytes
    labels: list[str]
    branches: dict[int, tuple[int, ...]]

    def view(self, starred: bool):
        group = self.group
        return {"key": group.key, "name": group.name, "tracks": self.labels, "numbers": list(group.numbers),
                "links": [list(link) for link in group.links], "starred": starred,
                "branches": {str(n): list(numbers) for n, numbers in self.branches.items()}}


class Prepared:
    """A shared bus and all the strips in its connected component are encoded just once."""

    def __init__(self, source):
        self.singles: dict[int, bytes] = {}
        self.groups: dict[str, Bundle] = {}
        self.members: dict[int, str] = {}
        self.warning = ""
        self.graph: routing.Graph | None = None
        if not source.mixer:
            return
        p = source.project
        try:
            graph = routing.Graph(p)
        except (flp.FLPError, struct.error) as exc:
            self.warning = f"FL {p.version} · {len(source.mixer)} 条轨道 · 路由读取失败。{exc}"
            return  # single-strip dragging can still use the legacy reader
        self.graph = graph
        for i, track in enumerate(graph.blocks):
            local = b"".join(routing.PARAM.pack(*row) for row in graph.params[i][:routing.LOCAL])
            self.singles[i] = export.pack_insert(p, track, local)
        for group in graph.groups(source.mixer):
            try:
                new, _ = graph.build(group.numbers)
                labels = [source.mixer[n].label for n in group.numbers]
                branches = {n: numbers for n in group.numbers
                            if 1 < len(numbers := graph.downstream(n)) < len(group.numbers)}
                self.groups[group.key] = Bundle(group, new.dump(), labels, branches)
                self.members.update(dict.fromkeys(group.numbers, group.key))
            except (flp.FLPError, struct.error) as exc:
                self.warning = f"「{group.name}」未生成路由组合。{exc}"

    def materialize(self, key: str) -> tuple[bytes, str]:
        if key in self.groups:
            bundle = self.groups[key]
            return bundle.raw, bundle.group.name
        if key.startswith("b") and key[1:].isdigit() and self.graph:
            n = int(key[1:])
            bundle = self.groups.get(self.members.get(n, ""))
            if bundle and n in bundle.branches:
                # References to shared returns stay in RAM only once. Flatten the selected
                # path when writing the user's snapshot, using the precomputed membership.
                project, _ = self.graph.build(bundle.branches[n])
                return project.dump(), bundle.labels[bundle.group.numbers.index(n)]
        raise TransferError("找不到这组混音台路由。")


def prepared(source) -> Prepared:
    if getattr(source, "_prepared", None) is None:
        source._prepared = Prepared(source)
    return source._prepared


def clip_snapshot(source, key: str) -> tuple[bytes, str]:
    """Keep only the chosen clip and its instruments, with paths resolved at the source."""
    p = source.project
    # Reuse the verified transfer engine; the saved clip needs no mixer, song or sample cache.
    blank = routing._blank(p)
    first = next(i for i, event in enumerate(blank.events) if event.id == flp.CH_NEW)
    end = next(i for i, event in enumerate(blank.events) if event.id == flp.ARR_NEW)
    del blank.events[first:end]
    blank.n_channels = 0
    transfer = Transfer(p, blank, src_path=source.path)
    if key.startswith("p"):
        saved_key = "p" + str(transfer.add_pattern(int(key[1:])))
    else:
        saved_key = "c" + str(transfer.add_channel(int(key[1:])))
    transfer.verify()
    return blank.dump(), saved_key


def favorite_asset(path: str, key: str, kind: str) -> Path:
    fav = favorites.find(path, key)
    if fav is None or fav.kind != kind or fav.saved is None or not fav.saved.is_file():
        raise TransferError("收藏文件已移动或不存在，请重新收藏。")
    return fav.saved


def toggle(source, key: str) -> bool:
    if favorites.remove(source.path, key):
        return False
    saved_key = ""
    if key.startswith(("r", "b")):
        raw, name = prepared(source).materialize(key)
        kind = "routes"
    elif key.startswith("i"):
        n = int(key[1:])
        if not 0 <= n < len(source.mixer):
            raise TransferError("找不到这条混音台轨道。")
        name, kind = source.mixer[n].label, "mixer"
        raw = prepared(source).singles.get(n) or export.insert_preset(source.project, n)
    else:
        clip = next((c for c in source.clips() if c.key == key), None)
        if not clip:
            raise TransferError("找不到这份素材。")
        name, kind = clip.name, "pattern" if clip.kind == "pattern" else "channel"
        raw, saved_key = clip_snapshot(source, key)
    favorites.store_copy(source.path, key, name, kind, raw, saved_key)
    return True
