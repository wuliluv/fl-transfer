"""One routing worker per real desktop window, never a resident service."""
from __future__ import annotations

import json
import os
import secrets
import sys
import threading
import time
from pathlib import Path

from . import diagnostics, live, route_bridge as bridge, route_port, storage
from .transfer import TransferError


class RouteSession:
    def __init__(self):
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.gate = threading.Lock()
        self.worker = threading.Thread(target=self._run, name="FL-Transfer-Routes", daemon=True)
        self.setup: threading.Thread | None = None
        self.mac = sys.platform == "darwin"
        if self.mac:
            from .macos_midi import MidiPort
            self.port = MidiPort()
        else:
            self.port = route_port.MidiPort()
        self.state: dict = {"stage": "starting", "installed": False, "connected": False}
        self.folder: Path | None = None
        self.peer: Path | None = None
        self.pid = 0
        self.began = 0.0
        self.next_ping = 0.0
        self.next_legacy = 0.0
        self.token = ""
        self.acked = 0.0
        self.compatible = False
        self._lease = None
        self.number = ""
        self.last_mode = ""
        self.setup_error = ""
        self.reset = False

    def start(self):
        self.worker.start()

    def close(self):
        self.stop.set()
        self.wake.set()
        if self.worker.is_alive():
            self.worker.join(timeout=4)
        else:
            self._disconnect()

    def status(self) -> dict:
        if self.setup and self.setup.is_alive():
            return {**self.state, "stage": "setup", "error": "正在准备 loopMIDI，请按安装窗口的提示完成安装。"}
        if self.setup_error and self.state["stage"] == "missing":
            return {**self.state, "error": self.setup_error}
        return self.state.copy()

    def retry(self):
        self.reset = True
        self.wake.set()

    def install_driver(self) -> dict:
        """Setup needs an explicit click and local approval in the original vendor's installer."""
        if self.state["stage"] != "missing" or self.stop.is_set():
            return {"ok": False, "error": "当前无需安装，请刷新连接状态。"}
        if self.setup and self.setup.is_alive():
            return {"ok": True}

        def run():
            try:
                route_port.install_loop(self.stop)
            except Exception as exc:
                self.setup_error = f"安装未完成。{exc}"
                diagnostics.write("路由", self.setup_error, "error")
            finally:
                self.retry()

        self.setup_error = ""
        self.setup = threading.Thread(target=run, name="FL-Transfer-MIDI-Setup", daemon=True)
        self.setup.start()
        return {"ok": True}

    def _show(self, stage: str, message: str = ""):
        state = {"stage": stage, "installed": self.folder is not None, "connected": stage == "ready",
                 "error": message, "port": self.number, "pid": self.pid}
        if state != self.state:
            self.state = state
            diagnostics.write("路由", f"助手 {stage} · FL {self.pid or '未启动'} · "
                              f"{self.peer.name if self.peer else ''} {self.number} {message}".strip(),
                              "error" if stage == "error" else "info")

    def _claim(self) -> bool:
        """Don't let a second app overwrite the first one's live handshake or own its port."""
        if self._lease or (os.name != "nt" and not self.mac):
            return True
        handle = (self.folder / "route.lock").open("a+b")
        try:
            if self.mac:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            handle.close()
            return False
        self._lease = handle
        return True

    def _disconnect(self):
        if self.folder and self.token:
            for name in ("ft-session.json", "ft-online.json"):
                path = self.folder / name
                if bridge._read(path).get("token") == self.token:
                    try:
                        path.unlink(missing_ok=True)
                    except OSError as exc:
                        diagnostics.write("路由", f"清理助手会话时遇到占用。{exc}", "warning")
        try:
            self.port.close()
        except Exception as exc:
            diagnostics.write("路由", f"释放专用端口失败。{exc}", "warning")
        if self._lease:
            self._lease.close()
            self._lease = None
        self.compatible = False
        self.pid = 0
        self.token = self.number = self.last_mode = ""
        self.peer = None
        self.next_legacy = self.next_ping = self.acked = 0

    def _heartbeat(self, now: float) -> bool:
        assert self.folder
        if now >= self.next_ping:
            self.token = secrets.token_hex(12)
            data = {"token": self.token, "app": os.getpid(), "pid": self.pid, "until": time.time() + 18}
            storage.atomic_write(self.folder / "ft-session.json", json.dumps(data).encode("ascii"))
            self.next_ping = now + 6
        status = bridge._read(self.folder / "ft-online.json")
        if status.get("pid") == self.pid and status.get("token") == self.token:
            if status.get("error"):
                raise TransferError(str(status["error"]))
            # Count this nonce only once. Cached replies must not keep a stopped device green.
            self.acked = self.next_ping - 6
        return bool(self.acked and now - self.acked < 9)

    def _legacy(self, now: float) -> bool:
        """A previous version may already be loaded in this FL process, including opt-in MCP."""
        if now < self.next_legacy:
            return self.peer is not None and self.compatible
        self.next_legacy = now + 5
        self.compatible = False
        for candidate in bridge.installed():
            if candidate == self.folder and (now - self.began < 3 or self.acked):
                continue
            if self.stop.is_set():
                break
            try:
                if bridge.connected(self.pid, candidate):
                    self.peer = candidate
                    self.compatible = True
                    self.next_legacy = now + 15
                    return True
            except TransferError as exc:
                if str(exc) != bridge.OFFLINE:
                    raise
        return False

    def _step(self):
        windows = live.fl_windows()
        if self.reset:
            self.reset = False
            self.next_legacy = self.next_ping = self.acked = 0
            self.compatible = False
            self.began = time.monotonic()
            if not self.mac:
                self.port.tried = False
            self.number = ""
            self.last_mode = ""
            self.peer = None
            self.folder = bridge.install().parent
        # Install the script before FL's initial scan, even when no project has been opened.
        if not self.folder or not (self.folder / bridge.DEVICE).is_file():
            if not windows:
                try:
                    bridge.hardware()
                except TransferError:
                    # FL creates the settings folder on first launch.
                    self._show("waiting")
                    return
            self.folder = bridge.install().parent
            diagnostics.write("路由", f"独立助手就绪 · {self.folder}")
        pid = windows[0][1] if len(windows) == 1 else 0
        if self.pid and pid != self.pid:
            self._disconnect()
        if not pid:
            if windows:
                self._show("multiple", "检测到多个 FL Studio 窗口。只保留目标工程所在的窗口后会自动连接。")
            else:
                self._show("waiting")
            return
        now = time.monotonic()
        if not self._claim():
            self._show("in_use", "另一个 FL Transfer 窗口正在管理路由。关闭那个窗口后会自动接管。")
            return
        if not self.pid:
            self.pid = pid
            self.began = now
            self._show("connecting")
        if live.fl_blocked(windows[0][0]):
            self._show("blocked", "FL 正在显示对话框，操作完成后会自动重连。")
            return
        if self._heartbeat(now):
            self.compatible = False
            self.peer = self.folder
            self._show("ready")
            return
        if self._legacy(now):
            self._show("ready")
            return
        self.peer = None
        if self.stop.is_set():
            return
        if self.mac:
            self.port.open()
            if now - self.began > 7:
                self._show("rescan", "在 FL 的 MIDI 设置里刷新设备，启用输入「FL Transfer」，"
                           "控制器类型选「FL Transfer Routes」。若列表里没有该脚本，请保存工程并重启 FL。")
            else:
                self._show("connecting")
            return
        if not self.number:
            self.number = route_port.configure(pid)
        if self.stop.is_set() or (self.setup and self.setup.is_alive()):
            return
        mode = self.port.open()
        if mode != self.last_mode:
            self.last_mode = mode
            self.began = time.monotonic()
        if mode == "missing":
            self._show("missing", "系统没有专用 MIDI 输入。安装一次 loopMIDI 后，软件会自动准备端口。无需 MCP。")
        elif mode == "shared":
            self._show("shared", "loopMIDI 已在运行。可在其中新建 FL Transfer 端口，或在空闲时从托盘退出一次，"
                       "让助手自动配置并重新打开它。")
        elif mode == "failed" or (mode == "opening" and now - self.began > 10):
            self._show("error", "loopMIDI 未创建输入。请检查驱动是否安装完成，或在 loopMIDI 新建 FL Transfer 端口。")
        elif mode == "available" and now - self.began > 7:
            self._show("rescan", f"已找到 FL Transfer 输入，端口号 {self.number}。请在 FL 中刷新 MIDI 设备列表。"
                       "首次安装或更新后仍未连接时，请保存工程并重启 FL Studio，助手会自动重连。")
        else:
            self._show("connecting")

    def _run(self):
        try:
            while not self.stop.is_set():
                self.wake.clear()
                if self.gate.acquire(False):
                    try:
                        self._step()
                    except Exception as exc:
                        self.peer = None
                        self._show("error", str(exc))
                    finally:
                        self.gate.release()
                elif self.pid and self.peer == self.folder and not self.compatible:
                    # A deliberate drag or a large plugin load may outlast a lease.
                    # Only renew the heartbeat. Never probe the request file mid-drop.
                    try:
                        self._heartbeat(time.monotonic())
                    except (OSError, TransferError) as exc:
                        diagnostics.write("路由", f"续期失败。{exc}", "warning")
                self.wake.wait({"connecting": .35, "error": 3, "missing": 2}.get(self.state["stage"], 1))
        finally:
            self._disconnect()
            self._show("stopped")

    def require(self, pid: int) -> Path:
        if (not self.stop.is_set() and pid == self.pid and self.peer
                and self.state["connected"] and self.state["pid"] == pid):
            return self.peer
        self.wake.set()
        raise TransferError(self.status().get("error") or bridge.OFFLINE)
