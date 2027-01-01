"""Live mixer bundles. FL imports the strips, its MIDI script remaps the sends."""
from __future__ import annotations

import json
import os
import secrets
import time
from contextlib import contextmanager
from pathlib import Path

from . import export, flp, mixer, routing, storage
from .transfer import TransferError

DEVICE = "device_FLTransfer.py"
SIGNATURE = b"# name=FL Transfer Routes\n# supportedDevices=FL Transfer\n# Installed by FL Transfer."
OFFLINE = "路由助手未连接。请查看「混音台 → 路由组合」中的连接状态，等助手就绪后再拖。"


def hardware() -> Path:
    roots = []
    for _, path in export.fl_registry_paths("Shared data"):
        base = Path(path)
        roots.append(base if base.name.casefold() == "fl studio" else base / "FL Studio")
    if os.name == "nt":
        import ctypes
        # The shell's Documents can be on OneDrive, another drive or a localized path.
        documents = ctypes.create_unicode_buffer(32768)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, documents) == 0 and documents.value:
            roots.append(Path(documents.value) / "Image-Line" / "FL Studio")
    roots.append(Path.home() / "Documents" / "Image-Line" / "FL Studio")
    root = next((p for p in roots if (p / "Settings").is_dir()), None)
    if not root:
        raise TransferError("找不到 FL 用户数据目录。请先启动 FL Studio，并检查文件设置。")
    return root / "Settings" / "Hardware"


def controller_source(folder: Path) -> bytes:
    source = Path(__file__).with_name(DEVICE).read_text(encoding="utf-8")
    return source.replace('"__FL_TRANSFER_CONTROLLER_DIR__"', ascii(folder.as_posix())).encode("utf-8")


def install() -> Path:
    folder = hardware() / "FLTransfer"
    path = folder / DEVICE
    body = controller_source(folder)
    if path.exists():
        previous = path.read_bytes()
        if previous == body:
            return path
        if not previous.replace(b"\r\n", b"\n").startswith(SIGNATURE):
            raise TransferError("同名控制器已存在，未覆盖。请先备份并移走它。")
        storage.atomic_write(path.with_suffix(".py.bak"), previous)
    storage.atomic_write(path, body)
    return path


def installed() -> list[Path]:
    root = hardware()
    folders = []
    # Also recognize an explicitly integrated host. Installation never modifies
    # an existing MIDI script or changes the user's MIDI input assignments.
    for file in (root / "FLStudioMCP" / "device_FLStudioMCP.py", root / "FLTransfer" / DEVICE):
        if file.is_file() and SIGNATURE in file.read_bytes().replace(b"\r\n", b"\n"):
            folders.append(file.parent)
    return folders


def upgrade_available(folders: list[Path]) -> bool:
    """Offer an update only for our own standalone controller."""
    if len(folders) != 1 or folders[0].name != "FLTransfer":
        return False
    current = (folders[0] / DEVICE).read_bytes().replace(b"\r\n", b"\n")
    return current.startswith(SIGNATURE) and current != controller_source(folders[0])


def saved_count(path: Path) -> int | None:
    """Read only the fixed mixer header of snapshots created by routing._blank."""
    try:
        with path.open("rb") as saved:
            header = saved.read(512)
    except OSError:
        return None
    head = bytes((100, 0, 0, 29, 1, 39, 1, 40, 0, 31, 0, 38, 1, mixer.INSERTS_USED))
    _, found, rest = header.partition(head)
    count = int.from_bytes(rest[:2], "little") - 2
    return count if found and 2 <= count <= routing.CAPACITY else None


def bundle(raw: bytes, token: str) -> tuple[bytes, list[dict]]:
    """Use temporary names to locate the actual destination, even after scrolling."""
    project = flp.Project.parse(raw)
    graph = routing.Graph(project)
    if not 2 <= graph.current - 1 <= routing.CAPACITY:
        raise TransferError("这份收藏没有可拖动的多轨路由。")
    inserts = mixer.read(project)
    events = [e for e in export._preamble(project) if e.id != flp.FL_VERSION_BANNER]
    tracks = []
    mapping = {n: n for n in range(graph.current)}
    for n in range(1, graph.current):
        strip, _ = graph._strip(n, mapping, graph.base)
        strip = [e for e in strip if e.id != mixer.INSERT_NAME]
        pos = next((i for i, e in enumerate(strip) if e.id == mixer.INSERT_FLAGS), None)
        if pos is None:
            raise TransferError(f"轨道 {n} 缺少混音台标记。")
        strip.insert(pos, flp.Event(mixer.INSERT_NAME, routing._text(f"FT{token}-{n}")))
        # The source's absolute output numbers could connect to unrelated tracks.
        # Silence them until the helper has located the complete group.
        for e in strip:
            if e.id == routing.ROUTING:
                e.data = b"\0"
        if n == graph.current - 1:
            strip.pop()  # 147 moves the FL preset reader to the NEXT insert
        events.extend(strip)
        local = graph.params[n][:routing.LOCAL]
        controls = {(kind, address % routing.STRIDE): value for _, kind, address, value in local}
        try:
            knobs = [controls[kind, slot] for slot in range(10) for kind in (7936, 7937)]
            knobs += [controls[kind, 0] for kind in (8128, 8129, 8130, 8144, 8145, 8146,
                                                    8152, 8153, 8154, 8160, 8161, 8162)]
        except KeyError as exc:
            raise TransferError("无法识别混音台旋钮参数，请在新版 FL 中另存来源工程。") from exc
        tracks.append({"name": inserts[n].name, "knobs": knobs,
                       "sends": [[dest, 12800 if level is None else level]
                                 for dest, level in graph.edges[n].items()]})
    # FL reads a single trailer, which belongs to the final strip only.
    events.append(flp.Event(mixer.MIXER_TAIL, b"".join(routing.PARAM.pack(*row) for row in local)))
    return flp.Project(export.FORMAT_MIXER, 1, project.ppq, events).dump(), tracks


def _read(path: Path) -> dict:
    try:
        value = json.loads(path.read_bytes())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def wait(folder: Path, pid: int, token: str, timeout: float, *, armed=False) -> dict:
    end = time.monotonic() + timeout
    while True:
        reply = _read(folder / "ft-result.json")
        if reply.get("token") == token and reply.get("pid") == pid:
            if reply.get("armed") and armed:
                return reply
            if "ok" in reply:
                if not reply["ok"]:
                    error = reply.get("error")
                    if error == "Master":
                        raise TransferError("落在了 Master，未接线。请撤销后拖到连续的空轨。")
                    raise TransferError(f"FL 未确认路由，请检查混音台。{error}")
                return reply
        if time.monotonic() >= end:
            return {}
        time.sleep(0.025)


def _post(path: Path, pid: int, token: str, tracks: list[dict] | None) -> None:
    data = {"protocol": 1, "token": token, "pid": pid, "expires": time.time() + 150,
            "tracks": tracks, "probe": tracks is None}
    storage.atomic_write(path, json.dumps(data, ensure_ascii=True).encode("ascii"))


@contextmanager
def request(pid: int, token: str, tracks: list[dict] | None = None, *, folder: Path | None = None):
    """Reserve the controller, then publish the real job only after the native drag returns.

    FL can call OnIdle inside a plugin's loader. At that point all strip names
    may already be visible, but mixer setters can still be ignored or undone.
    A separate probe token also keeps older controllers idle during the drop.
    """
    folders = [folder] if folder else installed()
    if not folders:
        raise TransferError(OFFLINE)
    probe = secrets.token_hex(6) if tracks is not None else token
    for folder in folders:
        path = folder / "ft-request.json"
        pending = _read(path)
        if pending.get("pid") == pid and pending.get("expires", 0) > time.time():
            raise TransferError("正在处理另一次路由拖放，请稍后再试。")
        _post(path, pid, probe, None)
        try:
            reply = wait(folder, pid, probe, 0.85, armed=True)
            if not reply:
                continue
            if tracks and "limit" in reply and len(tracks) > reply["limit"]:
                raise TransferError(f"请先在 FL 混音台中准备至少 {len(tracks)} 条连续空轨。")

            def finish() -> dict:
                current = _read(path)
                if tracks is None or current.get("token") != probe or current.get("pid") != pid:
                    raise TransferError("路由请求已变更，未接线。请检查混音台。")
                _post(path, pid, token, tracks)
                return wait(folder, pid, token, 20)

            yield finish
            return
        finally:
            for name in ("ft-request.json", "ft-result.json"):
                current = folder / name
                state = _read(current)
                if state.get("token") in (probe, token) and state.get("pid") == pid:
                    current.unlink(missing_ok=True)
    raise TransferError(OFFLINE)


def connected(pid: int, folder: Path | None = None) -> bool:
    with request(pid, secrets.token_hex(6), folder=folder):
        return True
