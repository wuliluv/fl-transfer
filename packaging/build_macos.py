"""Build, ad-hoc sign and exercise the WKWebView app on a native macOS runner."""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import plistlib
import shutil
import struct
import subprocess
import sys
import tempfile

from build import HERE, NAME, RELEASE, ROOT, WEBUI, __version__, build_webui

ARCH = platform.machine()
BUNDLE_ID = "com.wuliluv.fltransfer"


def run(*args, **kwargs):
    subprocess.run(list(map(str, args)), check=True, **kwargs)


def notices(path: Path):
    texts = [(HERE / "THIRD_PARTY_MAC.txt").read_text(encoding="utf-8")]
    for file in (ROOT / "LICENSE", WEBUI / "public" / "liquid-glass.LICENSE.txt",
                 WEBUI / "node_modules" / "react" / "LICENSE", Path(os.__file__).parent / "LICENSE.txt"):
        texts.extend([file.name, file.read_text(encoding="utf-8")])
    for dist in importlib.metadata.distributions():
        name = dist.metadata["Name"]
        if name.lower().replace("_", "-").startswith(("pyobjc", "pywebview", "bottle", "typing-extensions",
                                                      "proxy-tools", "pyinstaller")):
            for entry in dist.files or ():
                if entry.name.lower() in ("license", "license.txt", "license.md", "copying.txt"):
                    texts.extend([f"{name} {dist.version}", entry.locate().read_text(encoding="utf-8")])
    path.write_text("\n\n".join(dict.fromkeys(texts)), encoding="utf-8")


def build(stage: Path) -> Path:
    license_file = stage / "Third-party licenses.txt"
    notices(license_file)
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--onedir",
        "--name", NAME, "--log-level", "WARN", "--target-architecture", ARCH,
        "--icon", HERE / "icon.icns", "--osx-bundle-identifier", BUNDLE_ID,
        "--paths", ROOT / "src", "--distpath", stage / "dist", "--workpath", stage / "work",
        "--specpath", stage, "--add-data", f"{WEBUI / 'dist'}:webui",
        "--add-data", f"{ROOT / 'src/fltransfer/device_FLTransfer.py'}:fltransfer",
        "--add-data", f"{license_file}:.", "--hidden-import", "webview.platforms.cocoa",
        "--hidden-import", "ApplicationServices", "--hidden-import", "Quartz",
        "--hidden-import", "UniformTypeIdentifiers", "--exclude-module", "tkinter", HERE / "mac_app.py")
    app = stage / "dist" / f"{NAME}.app"
    plist = app / "Contents" / "Info.plist"
    info = plistlib.loads(plist.read_bytes())
    info.update(CFBundleShortVersionString=__version__, CFBundleVersion=__version__.replace(".", "") + "00",
                CFBundleDisplayName=NAME, LSMinimumSystemVersion="14.0", NSHighResolutionCapable=True,
                NSDocumentsFolderUsageDescription="读取所选工程和关联采样，并在 FL Studio 用户目录中准备路由助手。")
    plist.write_bytes(plistlib.dumps(info))
    # PyInstaller signs the native dependencies during collection. Reseal the updated bundle.
    run("codesign", "--force", "--sign", "-", "--timestamp=none", app)
    run("codesign", "--verify", "--deep", "--strict", "--verbose=2", app)
    return app


def sample(path: Path):
    # Only synthetic test data. No source projects, settings or audio are packaged.
    sys.path.insert(0, str(ROOT / "tests"))
    from test_mixer import block
    from test_routing_library import make_project
    from test_transfer import Event, W, channel, note, project
    from fltransfer import mixer

    tracks = [
        ("Master", ["Fruity Limiter", "Parametric EQ 2"]), ("Drums", ["Fruity Soft Clipper", "Maximus"]),
        ("Bass", ["Fruity Blood Overdrive", "Fruity Balance"]), ("Keys", ["Fruity Chorus", "Fruity Reeverb 2"]),
        ("Guitar", ["Fruity Delay 3", "Fruity Parametric EQ 2"]), ("Lead", ["Fruity Flangus", "Fruity PanOMatic"]),
        ("Vocal", ["Pitcher", "Fruity Compressor"]), ("Reverb", ["Fruity Reeverb 2"]),
        ("Delay", ["Fruity Delay 3"]), ("Bus", ["Fruity Balance"]),
    ]
    channels = [channel(i, name, kind=2, insert=i+1) for i, (name, _) in enumerate(tracks[1:])]
    channels.append(channel(9, "Keys Layer", kind=3, extra=[Event(94, W(2)), Event(94, W(1))]))
    curve = bytes(9) + struct.pack("<III", 4, 2, 3) + b"".join(
        struct.pack("<ddfH2x", *row) for row in [(0, .2, 0, 0), (1, .95, .2, 0), (1, .1, 0, 9)])
    channels.append(channel(10, "Filter cutoff", kind=5, extra=[Event(234, curve)]))
    source = project(channels, {1: ("Keys", [note(0, 2)]), 2: ("Bass + Keys", [note(0, 1), note(96, 2)])})
    source_mixer = make_project([{7: 0, 9: None}, {9: None}, {7: 3200, 8: 5100}, {7: 9200},
                                 {8: 7700}, {7: 4900}, {9: None}, {9: None}, {0: None}])
    blocks = mixer.tracks(source_mixer)
    first = mixer._start(source_mixer.events)
    source.events.extend(source_mixer.events[first:source_mixer.events.index(blocks[0][0])])
    for n, (name, chain) in enumerate(tracks + [("", [])]):
        strip = block(name, [(fx, "") for fx in chain])
        for event in strip:
            if event.id == mixer.PLUGIN_SLOT:
                event.data = n.to_bytes(4, "little") + event.data[4:]
            elif event.id == 235:
                event.data = next(e.data for e in blocks[n] if e.id == 235)
        source.events.extend(strip)
    source.events.append(next(e for e in source_mixer.events if e.id == mixer.MIXER_TAIL))
    path.write_bytes(source.dump())


def verify_archive(archive: Path, stage: Path):
    unpacked = stage / "Extracted"
    run("ditto", "-x", "-k", archive, unpacked)
    app = unpacked / f"{NAME}.app"
    exe = app / "Contents" / "MacOS" / NAME
    run("codesign", "--verify", "--deep", "--strict", app)
    run("lipo", exe, "-verify_arch", ARCH)
    report = RELEASE / f"smoke-{ARCH}.json"
    fixture = stage / "Glass Session.flp"
    sample(fixture)
    try:
        run(exe, "--selftest", report, fixture, timeout=140)
    finally:
        if report.is_file():
            print(report.read_text(encoding="utf-8"), flush=True)
    data = json.loads(report.read_text(encoding="utf-8"))
    if not data["ok"] or data["arch"] != ARCH or data["tracks"] != 11:
        raise RuntimeError("The packaged app failed its integration check")
    run("codesign", "--verify", "--deep", "--strict", app)


def disk_image(stage: Path, payload: Path, name: str) -> Path:
    """The image and ZIP contain the same tested, sealed .app."""
    image = stage / (name + ".dmg")
    (payload / "Applications").symlink_to("/Applications", target_is_directory=True)
    run("hdiutil", "create", "-volname", NAME, "-srcfolder", payload, "-fs", "HFS+",
        "-format", "UDZO", "-ov", image)
    run("hdiutil", "verify", image)
    mount = stage / "Mounted"
    mount.mkdir()
    run("hdiutil", "attach", "-noautoopen", "-nobrowse", "-readonly", "-mountpoint", mount, image)
    try:
        app = mount / f"{NAME}.app"
        if os.readlink(mount / "Applications") != "/Applications" or not (mount / "macOS 使用说明.txt").is_file():
            raise RuntimeError("Disk image is missing its install shortcut or guide")
        run("codesign", "--verify", "--deep", "--strict", app)
        run("lipo", app / "Contents/MacOS" / NAME, "-verify_arch", ARCH)
    finally:
        run("hdiutil", "detach", mount)
    return image


def main():
    if sys.platform != "darwin" or ARCH not in ("arm64", "x86_64"):
        raise SystemExit("Run this build on an Apple Silicon or Intel Mac.")
    build_webui()
    RELEASE.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="fl-transfer-") as temp:
        stage = Path(temp)
        app = build(stage)
        payload = stage / "payload"
        payload.mkdir()
        app = app.rename(payload / app.name)
        shutil.copyfile(HERE / "USER_GUIDE_MAC.txt", payload / "macOS 使用说明.txt")
        name = f"FL-Transfer-{__version__}-macos-{ARCH}"
        archive = stage / (name + ".zip")
        run("ditto", "-c", "-k", "--sequesterRsrc", payload, archive)
        verify_archive(archive, stage)
        image = disk_image(stage, payload, name)
        for package in (archive, image):
            digest = hashlib.sha256(package.read_bytes()).hexdigest()
            (RELEASE / (package.name + ".sha256")).write_text(f"{digest}  {package.name}\n", encoding="utf-8")
            shutil.copyfile(package, RELEASE / package.name)


if __name__ == "__main__":
    main()
