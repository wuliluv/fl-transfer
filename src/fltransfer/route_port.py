"""Prepare a dedicated Windows MIDI input, without borrowing a keyboard or another script."""
from __future__ import annotations

import ctypes
import hashlib
import io
import os
import subprocess
import tempfile
import zipfile
from pathlib import Path
from urllib.request import Request, urlopen

from . import diagnostics, live, route_bridge, storage
from .transfer import TransferError

PORT = "FL Transfer"
SCRIPT = "FL Transfer Routes"
LOOP_KEY = r"Software\Tobias Erichsen\loopMIDI\Ports"
LOOP_URL = "https://www.tobias-erichsen.de/wp-content/uploads/2020/01/loopMIDISetup_1_0_16_27.zip"
# ZIP hash published in Microsoft's winget manifest for TobiasErichsen.loopMIDI 1.0.16.27.
LOOP_SHA256 = "975399eb76e2c5a1d553ecd8975ab361261ccab8fd9412b8060b19877cb4e0d5"


def inputs() -> list[str]:
    """Names as seen by FL's WinMM input list, without opening any device."""
    winmm = ctypes.WinDLL("winmm", winmode=0x800)
    found = []
    # MIDIINCAPSW: WORD, WORD, DWORD, WCHAR[32], DWORD.
    caps = ctypes.create_string_buffer(76)
    for index in range(winmm.midiInGetNumDevs()):
        if not winmm.midiInGetDevCapsW(index, caps, ctypes.sizeof(caps)):
            found.append(ctypes.wstring_at(ctypes.addressof(caps) + 8, 32).split("\0")[0])
    return found


def major_version(pid: int) -> int:
    """Only configure the release owning the actual target window."""
    path = live._process_image(pid)
    if not live.is_fl_exe(path):
        raise TransferError("无法确认 FL Studio 的程序路径。请让两个程序以相同的用户权限运行。")
    version = ctypes.WinDLL("version", winmode=0x800)
    size = version.GetFileVersionInfoSizeW(path, None)
    data = ctypes.create_string_buffer(size)
    ptr = ctypes.POINTER(ctypes.c_uint32)()
    length = ctypes.c_uint()
    if (size and version.GetFileVersionInfoW(path, 0, size, data)
            and version.VerQueryValueW(data, "\\", ctypes.byref(ptr), ctypes.byref(length))
            and length.value >= 16 and ptr[0] == 0xFEEF04BD):
        major = ptr[2] >> 16
        if 20 <= major <= 99:
            return major
    raise TransferError("无法读取 FL Studio 版本，未改动 MIDI 设置。")


def _settings(key) -> dict[str, str]:
    import winreg
    return {name: str(value) for name, value, _ in
            (winreg.EnumValue(key, n) for n in range(winreg.QueryInfoKey(key)[1]))}


def _all_devices(base: str) -> dict[tuple[str, str], dict[str, str]]:
    import winreg
    devices = {}
    for side in ("input", "output"):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base + "\\MIDI " + side) as root:
                for index in range(winreg.QueryInfoKey(root)[0]):
                    name = winreg.EnumKey(root, index)
                    with winreg.OpenKey(root, name) as key:
                        devices[side, name.casefold()] = _settings(key)
        except FileNotFoundError:
            continue
    return devices


def assignment(devices: dict[tuple[str, str], dict[str, str]], owned: str = "") -> dict[str, str]:
    """FL 26 may list an enabled input but never call OnIdle when Port is '---'."""
    name = PORT.casefold()
    current = devices.get(("input", name), {})
    script = current.get("ScriptFolder", "")
    if script not in ("", SCRIPT) or current.get("Type", "0") not in ("0", "-3"):
        raise TransferError("名为 FL Transfer 的输入已分配给其他控制器，未修改。请为它改名后再试。")
    if not script and current.get("Enabled") == "1" and current.get("Port", "-1") not in ("-1", owned):
        raise TransferError("同名 MIDI 输入已有其他用途，未接管。请将该输入改名或手动选择 FL Transfer Routes。")
    used = {dev.get("Port") for (_, device), dev in devices.items() if device != name}
    preferred = current.get("Port", "-1")
    candidates = [preferred, *(str(i) for i in range(237, 0, -1)), *(str(i) for i in range(238, 256))]
    port = next((v for v in candidates if v.isdecimal() and 0 < int(v) <= 255 and v not in used), None)
    if not port:
        raise TransferError("FL 已没有空闲的 MIDI 端口号。请释放一个端口后重试。")
    return {"Type": "-3", "ScriptFolder": SCRIPT, "Enabled": "1", "Port": port, "IDString": "-"}


def configure(pid: int) -> str:
    """Set only the named input. Keep all other device mappings and master MIDI options intact."""
    import winreg
    base = rf"Software\Image-Line\FL Studio {major_version(pid)}"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base) as root:
        try:
            with winreg.OpenKey(root, "General") as general:
                if _settings(general).get("Enable MIDI input") == "0":
                    raise TransferError("FL 已关闭 MIDI 输入。请在 FL 的选项中启用 MIDI 输入后重试。")
        except FileNotFoundError:
            pass
    devices = _all_devices(base + r"\Devices")
    marker = route_bridge.hardware() / "FLTransfer" / (base.rsplit(" ", 1)[-1] + ".port")
    values = assignment(devices, marker.read_text("ascii") if marker.is_file() else "")
    before = devices.get(("input", PORT.casefold()), {})
    if any(before.get(k) != v for k, v in values.items()):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base + "\\Devices\\MIDI input\\" + PORT) as key:
            # Never replace a mapping changed after enumeration.
            if _settings(key) != before:
                raise TransferError("FL 正在刷新 MIDI 输入，稍后自动重试。")
            for k, v in values.items():
                if before.get(k) != v:
                    winreg.SetValueEx(key, k, 0, winreg.REG_SZ, v)
        storage.atomic_write(marker, values["Port"].encode("ascii"))
        diagnostics.write("路由", f"已配置专用输入 {PORT} · Port {values['Port']} · {SCRIPT}")
    return values["Port"]


def loop_path() -> Path | None:
    for var in ("ProgramFiles(x86)", "ProgramW6432", "ProgramFiles"):
        root = os.environ.get(var)
        if root and os.path.isabs(root):
            exe = Path(root) / "Tobias Erichsen" / "loopMIDI" / "loopMIDI.exe"
            if exe.is_file():
                return exe
    return None


def loop_running() -> bool:
    """Toolhelp enumeration avoids a tasklist process and console on every retry."""
    from ctypes import wintypes as wt

    class Entry(ctypes.Structure):
        _fields_ = [("size", wt.DWORD), ("usage", wt.DWORD), ("pid", wt.DWORD), ("heap", ctypes.c_size_t),
                    ("module", wt.DWORD), ("threads", wt.DWORD), ("parent", wt.DWORD), ("priority", wt.LONG),
                    ("flags", wt.DWORD), ("exe", wt.WCHAR * 260)]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.restype = wt.HANDLE
    k.CloseHandle.argtypes = (wt.HANDLE,)
    k.Process32FirstW.argtypes = k.Process32NextW.argtypes = (wt.HANDLE, ctypes.POINTER(Entry))
    handle = k.CreateToolhelp32Snapshot(2, 0)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = Entry()
        entry.size = ctypes.sizeof(entry)
        more = k.Process32FirstW(handle, ctypes.byref(entry))
        while more:
            if entry.exe.casefold() == "loopmidi.exe":
                return True
            more = k.Process32NextW(handle, ctypes.byref(entry))
        return False
    finally:
        k.CloseHandle(handle)


def _loop_ports() -> dict[str, str]:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, LOOP_KEY) as key:
            return _settings(key)
    except FileNotFoundError:
        return {}


def prepare_loop() -> bool:
    """Provision the one named port before opening loopMIDI. Don't replace anyone's port table."""
    import winreg
    existing = _loop_ports()
    if PORT not in existing.values():
        if any(k.casefold() == PORT.casefold() for k in existing):
            raise TransferError("loopMIDI 中已有同名配置，未修改。请检查 FL Transfer 端口。")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, LOOP_KEY) as key:
            winreg.SetValueEx(key, PORT, 0, winreg.REG_SZ, PORT)
    return not existing or existing == {PORT: PORT}


def setup_binary(archive: bytes) -> bytes:
    if hashlib.sha256(archive).hexdigest() != LOOP_SHA256:
        raise TransferError("loopMIDI 安装包校验失败，已取消运行。")
    with zipfile.ZipFile(io.BytesIO(archive)) as files:
        info = files.getinfo("loopMIDISetup.exe")
        if not 0 < info.file_size < 16_000_000:
            raise TransferError("loopMIDI 安装程序大小异常。")
        return files.read(info)


def install_loop(cancelled) -> None:
    """Only from the user's setup button. No bundled third-party driver or unattended elevation."""
    request = Request(LOOP_URL, headers={"User-Agent": "FL-Transfer"})
    with urlopen(request, timeout=15) as response:
        body = setup_binary(response.read(12_000_000))
    if cancelled.is_set():
        return
    with tempfile.TemporaryDirectory(prefix="FLTransfer-MIDI-", ignore_cleanup_errors=True) as folder:
        setup = Path(folder) / "loopMIDISetup.exe"
        setup.write_bytes(body)
        # The installer may offer to launch the program on completion.
        if not loop_running():
            prepare_loop()
        if cancelled.is_set():
            return
        proc = subprocess.Popen([str(setup)], cwd=folder)
        if proc.wait() and not loop_path():
            raise TransferError("未完成 loopMIDI 安装。可稍后重试。")


class MidiPort:
    """The process handle is held only for a loopMIDI instance started exclusively for Transfer."""

    def __init__(self):
        self.process: subprocess.Popen | None = None
        self.tried = False
        self.other_inputs: set[str] = set()
        self.released = False

    def open(self) -> str:
        ports = inputs()
        matches = [p for p in ports if p.casefold() == PORT.casefold()]
        if len(matches) > 1:
            raise TransferError("发现多个名为 FL Transfer 的输入。请只保留一个专用端口。")
        # WinMM may keep a stale name in this process after an owned device disappears.
        if self.process and self.process.poll() is not None:
            self.process = None
            self.tried = False
            self.released = True
        if matches and (not self.released or loop_running()):
            self.released = False
            return "available"
        exe = loop_path()
        if not exe:
            return "missing"
        if loop_running():
            return "opening" if self.process or PORT in _loop_ports().values() else "shared"
        if self.tried:
            return "failed"
        self.tried = True
        exclusive = prepare_loop()
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = 0
        child = subprocess.Popen([str(exe)], cwd=exe.parent, startupinfo=startup, creationflags=0x08000000)
        if exclusive:
            self.other_inputs = set(ports) - {PORT}
            self.process = child
        return "opening"

    def close(self):
        proc, self.process = self.process, None
        self.tried = False
        if not proc or proc.poll() is not None:
            return
        # Never close a pre-existing process or a loopMIDI session now serving another port.
        if _loop_ports() == {PORT: PORT} and set(inputs()) <= (self.other_inputs | {PORT}):
            proc.terminate()
            proc.wait(timeout=2)
            self.released = True
