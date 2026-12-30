"""Build the standalone Windows app, portable ZIP and Inno Setup installer."""
from __future__ import annotations

import hashlib
import importlib.metadata
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "src"))
from fltransfer import __version__

NAME = "FL Transfer"
ICON = HERE / "icon.ico"
RELEASE = ROOT / "release"
WORK = RELEASE / "work"
WEBUI = ROOT / "webui"

VERSION_FILE = """VSVersionInfo(
  ffi=FixedFileInfo(filevers=({v}, 0), prodvers=({v}, 0), mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1,
                    subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('080404B0', [
      StringStruct('FileDescription', 'FL Transfer'),
      StringStruct('ProductName', 'FL Transfer'),
      StringStruct('FileVersion', '{version}'),
      StringStruct('ProductVersion', '{version}'),
      StringStruct('InternalName', 'FL Transfer'),
      StringStruct('OriginalFilename', 'FL Transfer.exe'),
      StringStruct('Comments', '在 FL Studio 工程之间传输 Pattern、通道和混音台预设')])]),
    VarFileInfo([VarStruct('Translation', [0x0804, 1200])])])
"""


def find_iscc() -> Path:
    candidates = [os.environ.get("ISCC"), shutil.which("ISCC.exe")]
    for base in ("LOCALAPPDATA", "ProgramFiles(x86)", "ProgramFiles"):
        if os.environ.get(base):
            folder = Path(os.environ[base])
            if base == "LOCALAPPDATA":
                folder /= "Programs"
            candidates.append(folder / "Inno Setup 6" / "ISCC.exe")
    for item in candidates:
        if item and Path(item).is_file():
            return Path(item).resolve()
    raise SystemExit("未找到 Inno Setup 6。请设置环境变量 ISCC 为 ISCC.exe 的完整路径。")


def runtime_bootstrapper() -> None:
    # The official Evergreen bootstrapper is only run on a PC that lacks WebView2.
    target = WORK / "MicrosoftEdgeWebview2Setup.exe"
    check = r"""
$ErrorActionPreference = 'Stop'
$file = $env:FL_WEBVIEW_BOOTSTRAPPER
if (!(Test-Path -LiteralPath $file)) {
    Invoke-WebRequest -UseBasicParsing -Uri 'https://go.microsoft.com/fwlink/p/?LinkId=2124703' -OutFile $file
}
$sig = Get-AuthenticodeSignature -LiteralPath $file
if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch '^CN=Microsoft Corporation,') {
    throw 'WebView2 bootstrapper publisher check failed'
}
"""
    shell = shutil.which("pwsh.exe") or "powershell.exe"
    env = {**os.environ, "FL_WEBVIEW_BOOTSTRAPPER": str(target)}
    env.pop("PSMODULEPATH", None)  # let the selected PowerShell version load its own modules
    subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", check], check=True, env=env)


def build_webui() -> None:
    pnpm = shutil.which("pnpm.cmd") or shutil.which("pnpm")
    if not pnpm:
        raise SystemExit("请安装 Node.js 和 pnpm。")
    if not (WEBUI / "node_modules").is_dir():
        subprocess.run([pnpm, "install", "--frozen-lockfile"], cwd=WEBUI, check=True)
    for task in ("typecheck", "build"):
        subprocess.run([pnpm, "run", task], cwd=WEBUI, check=True)


def notices(folder: Path) -> None:
    texts = [(HERE / "THIRD_PARTY.txt").read_text(encoding="utf-8").strip()]
    for name, file in [
        ("FL Transfer", ROOT / "LICENSE"),
        ("liquid-glass", WEBUI / "public" / "liquid-glass.LICENSE.txt"),
        ("React, React DOM and Scheduler", WEBUI / "node_modules" / "react" / "LICENSE"),
    ]:
        texts.extend([name, file.read_text(encoding="utf-8").strip()])
    for name in ("pywebview", "pythonnet", "clr-loader", "bottle", "cffi", "pycparser", "typing_extensions"):
        dist = importlib.metadata.distribution(name)
        for entry in dist.files or []:
            if entry.name.lower() in ("license", "license.txt", "license.md"):
                texts.extend([f"{name} {dist.version}", entry.locate().read_text(encoding="utf-8").strip()])
    (folder / "第三方许可.txt").write_text("\n\n".join(texts) + "\n", encoding="utf-8-sig")


def build_program(stage: Path) -> Path:
    # tkinterdnd2 supplies its own PyInstaller hook for the current CPU and Tcl version.
    try:
        importlib.metadata.distribution("tkinterdnd2")
    except importlib.metadata.PackageNotFoundError as exc:
        raise SystemExit('请先运行 python -m pip install -e ".[web,dnd]" pyinstaller') from exc
    spec = stage / "spec"
    spec.mkdir()
    version = spec / "version.txt"
    version.write_text(VERSION_FILE.format(v=", ".join(__version__.split(".")), version=__version__), encoding="utf-8")
    args = [
        sys.executable, "-m", "PyInstaller", "--windowed", "--onedir", "--noupx", "--log-level", "WARN",
        "--name", NAME, "--icon", str(ICON), "--version-file", str(version),
        "--paths", str(ROOT / "src"),
        "--add-data", f"{ICON}{os.pathsep}.",
        "--add-data", f"{WEBUI / 'dist'}{os.pathsep}webui",
        "--add-data", f"{ROOT / 'src/fltransfer/device_FLTransfer.py'}{os.pathsep}fltransfer",
        "--distpath", str(stage), "--workpath", str(stage / "work"), "--specpath", str(spec),
    ]
    for module in ("numpy", "PIL", "pytest", "scipy", "torch", "IPython", "pandas", "matplotlib", "PyQt5",
                   "PyQt6", "PySide6", "setuptools", "pip", "cryptography", "bcrypt"):
        args += ["--exclude-module", module]
    subprocess.run(args + [str(HERE / "app.py")], check=True, cwd=ROOT)
    folder = stage / NAME
    if not any(folder.rglob("*tkdnd*.dll")):
        raise SystemExit("未打包 TkDND 拖放库，请检查 tkinterdnd2 和 PyInstaller 版本。")
    shutil.copyfile(HERE / "USER_GUIDE.txt", folder / "使用说明.txt")
    notices(folder)
    return folder


def build_zip(folder: Path) -> Path:
    out = RELEASE / f"FL-Transfer-{__version__}-win64.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                z.write(path, path.relative_to(folder.parent))
    return out


def build_installer(compiler: Path, folder: Path) -> Path:
    subprocess.run([str(compiler), "/Q", f"/DAppVersion={__version__}", f"/DAppFolder={folder}",
                    str(HERE / "installer.iss")], check=True, cwd=HERE)
    return RELEASE / f"FL-Transfer-Setup-{__version__}-x64.exe"


def main() -> int:
    if sys.platform != "win32" or sys.maxsize <= 2**32:
        raise SystemExit("请在 Windows x64 上使用 64 位 Python 构建。")
    compiler = find_iscc()
    WORK.mkdir(parents=True, exist_ok=True)
    runtime_bootstrapper()
    build_webui()
    # Build in a new directory so old exports or user files never enter a release.
    with tempfile.TemporaryDirectory(dir=WORK, prefix="stage-") as stage:
        folder = build_program(Path(stage))
        files = [build_zip(folder), build_installer(compiler, folder)]
        checksums = []
        for path in files:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            checksums.append(f"{digest}  {path.name}")
            print(f"{path}: {path.stat().st_size / 1e6:.1f} MB")
        (RELEASE / "SHA256SUMS.txt").write_text("\n".join(checksums) + "\n", encoding="ascii", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
