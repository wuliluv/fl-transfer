# name=FL Transfer Routes
# supportedDevices=FL Transfer
# Installed by FL Transfer. Runs in FL Studio's MIDI scripting interpreter.
import json as _ft_json
import os as _ft_os
import time as _ft_time

import general as _ft_general
import mixer as _ft_mixer

_ft_dir = "__FL_TRANSFER_CONTROLLER_DIR__"
_ft_pid = _ft_os.getpid()
_ft_previous_idle = globals().get("OnIdle")
_ft_next = 0
_ft_done = ""
_ft_pending = None
_ft_running = False
_ft_awake = 0
_ft_managed = False
_ft_seen = ""


def _ft_watch(now):
    """Answer only the app's renewable session. No mixer writes from a heartbeat."""
    global _ft_seen, _ft_awake, _ft_managed
    try:
        # FL owns OnIdle. Without the app, leave the script dormant, including
        # after an interrupted session. Old clients can still issue a direct probe.
        signal = _ft_dir + "/ft-session.json"
        stamp = _ft_os.stat(signal).st_mtime_ns
        if stamp == _ft_seen:
            return
        with open(signal, "r", encoding="utf-8") as stream:
            signal = _ft_json.load(stream)
        if signal.get("pid") != _ft_pid or not 0 < signal.get("until", 0) - _ft_time.time() <= 30:
            _ft_awake = 0
            return
        _ft_seen = stamp
        _ft_managed = True
        _ft_awake = now + 18
        error = _ft_capability_error()
        reply = {"token": signal["token"], "pid": _ft_pid, "error": error}
        with open(_ft_dir + "/ft-online.json", "w", encoding="utf-8") as stream:
            _ft_json.dump(reply, stream)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        _ft_awake = 0
        _ft_seen = ""


def _ft_reply(data):
    with open(_ft_dir + "/ft-result.json", "w", encoding="utf-8") as stream:
        _ft_json.dump(data, stream)


def _ft_check(tracks):
    if not isinstance(tracks, list) or not 2 <= len(tracks) <= 500:
        raise ValueError("Invalid number of tracks")
    for n, track in enumerate(tracks, 1):
        if not isinstance(track["name"], str) or len(track["name"]) > 1024:
            raise ValueError("Invalid name")
        knobs = track["knobs"]
        if len(knobs) != 32 or not all(type(x) is int for x in knobs):
            raise ValueError("Invalid controls")
        seen = set()
        for dest, level in track["sends"]:
            if type(dest) is not int or not 0 <= dest <= len(tracks) or dest in seen or dest == n:
                raise ValueError("Invalid destination")
            if type(level) is not int or not 0 <= level <= 16000:
                raise ValueError("Invalid send level")
            seen.add(dest)


def _ft_controls(index, k):
    m = _ft_mixer
    m.setTrackVolume(index, k[20] / 16000)
    m.setTrackPan(index, k[21] / 6400)
    m.setTrackStereoSep(index, k[22] / 64)
    for slot in range(10):
        enabled = bool(k[slot * 2])
        if bool(m.getPluginMuteState(index, slot)) != enabled:
            m.setPluginMuteState(index, slot, -1)
            if bool(m.getPluginMuteState(index, slot)) != enabled:
                raise ValueError("Slot switch %d/%d" % (index, slot + 1))
        m.setPluginMixLevel(index, slot, k[slot * 2 + 1] / 12800)
    for band in range(3):
        m.setEqGain(index, band, 0.5 + k[23 + band] / 3600)
        m.setEqFrequency(index, band, k[26 + band] / 65536)
        m.setEqBandwidth(index, band, k[29 + band] / 65536)


def _ft_apply(first, tracks, limit):
    m = _ft_mixer
    if first < 1 or first + len(tracks) - 1 > limit:
        raise ValueError("Drop on consecutive numbered inserts")
    edges = []
    for offset, track in enumerate(tracks):
        index = first + offset
        wanted = {(first + dest - 1 if dest else 0): level for dest, level in track["sends"]}
        edges.append((index, wanted))
    # Clear old outputs before making any new connections. Never edit an outside
    # strip, the Master, Current or other strips feeding a shared return.
    for index, wanted in edges:
        for dest in range(limit + 1):
            if dest != index and dest not in wanted and m.getRouteSendActive(index, dest):
                m.setRouteTo(index, dest, 0, False)
    for index, wanted in edges:
        for dest in wanted:
            m.setRouteTo(index, dest, 1, False)
    m.afterRoutingChanged()
    for index, wanted in edges:
        for dest, level in wanted.items():
            m.setRouteToLevel(index, dest, level / 16000)
        _ft_controls(index, tracks[index - first]["knobs"])
    return edges


def _ft_mismatch(edges, limit):
    m = _ft_mixer
    for index, wanted in edges:
        for dest in range(limit + 1):
            if dest == index:
                continue
            active = bool(m.getRouteSendActive(index, dest))
            if active != (dest in wanted):
                return "轨道 %d → %d %s" % (index, dest, "未接通" if not active else "未断开")
            if active:
                actual = round(m.getRouteToLevel(index, dest) * 16000)
                if actual != wanted[dest]:
                    return "轨道 %d → %d 发送量应为 %d，实际为 %d" % (index, dest, wanted[dest], actual)
    return ""


def _ft_confirmed(first, edges):
    return {"ok": True, "first": first, "count": len(edges),
            "links": sum(1 for _, outputs in edges for dest in outputs if dest),
            "sidechains": sum(1 for _, outputs in edges for dest in outputs if dest and not outputs[dest])}


def _ft_capability_error():
    for name in ("getRouteSendActive", "getRouteToLevel", "setRouteToLevel", "setRouteTo",
                 "afterRoutingChanged", "getPluginMuteState", "setPluginMuteState", "setPluginMixLevel",
                 "setEqGain", "setEqFrequency", "setEqBandwidth", "setTrackStereoSep", "getTrackCount"):
        if not hasattr(_ft_mixer, name):
            return "当前 FL Studio 缺少 MIDI 接口 " + name + "，请更新 FL Studio。"
    return ""


def _ft_poll():
    global _ft_pending, _ft_done
    try:
        path = _ft_dir + "/ft-request.json"
        if not _ft_os.path.exists(path):
            _ft_pending = None
            return
        with open(path, "r", encoding="utf-8") as stream:
            job = _ft_json.load(stream)
    except (OSError, ValueError):
        _ft_pending = None
        return
    token = job.get("token", "")
    if (job.get("protocol") != 1 or job.get("pid") != _ft_pid or len(token) != 12
            or any(c not in "0123456789abcdef" for c in token) or token == _ft_done
            or not 0 <= job.get("expires", 0) - _ft_time.time() <= 180):
        return
    try:
        m = _ft_mixer
        limit = m.getTrackCount()
        if not _ft_pending or _ft_pending["token"] != token:
            missing = _ft_capability_error()
            if missing:
                raise RuntimeError(missing)
            if job.get("probe") is True:
                _ft_done = token
                _ft_reply({"token": token, "ok": True, "pid": _ft_pid, "limit": limit})
                return
            _ft_check(job["tracks"])
            _ft_pending = {"token": token, "tracks": job["tracks"]}
            _ft_reply({"token": token, "armed": True, "pid": _ft_pid, "limit": limit})
            return
        # During a slow plugin import FL may pump OnIdle while mixer changes
        # are disabled. Never block the FL thread or consume the job then.
        if not _ft_general.safeToEdit():
            return
        tracks = _ft_pending["tracks"]
        prefix = "FT" + token + "-"
        names = [m.getTrackName(i) for i in range(limit + 1)]
        hits = [i for i, name in enumerate(names) if name and name.startswith(prefix)]
        if len(hits) < len(tracks) and "first" in _ft_pending:
            raise ValueError("路由轨道已改变，停止接线。")
        if not hits:
            return
        first = hits[0]
        if not first:
            raise ValueError("Master")
        if len(hits) < len(tracks):
            return
        expected = [prefix + str(i + 1) for i in range(len(tracks))]
        if len(hits) != len(tracks) or names[first:first + len(tracks)] != expected:
            raise ValueError("Incomplete mixer group")
        if _ft_pending.setdefault("first", first) != first:
            raise ValueError("路由落点已移动，停止接线。")
        # Keep the temporary names until a later idle tick confirms the
        # routing. Re-read all markers before each retry and never change
        # another strip if the user undoes the drop or switches projects.
        edges = _ft_pending.get("edges")
        mismatch = _ft_mismatch(edges, limit) if edges is not None else ""
        attempts = _ft_pending.get("attempts", 0)
        if (edges is None or mismatch) and attempts < 5:
            try:
                _ft_pending["edges"] = _ft_apply(first, tracks, limit)
                _ft_pending["attempts"] = attempts + 1
                return
            except Exception:
                for offset, track in enumerate(tracks):
                    m.setTrackName(first + offset, track["name"])
                raise
        for offset, track in enumerate(tracks):
            m.setTrackName(first + offset, track["name"])
        if mismatch:
            raise ValueError(mismatch)
        result = _ft_confirmed(first, edges)
    except Exception as exc:
        result = {"ok": False, "error": str(exc)}
    _ft_done = token
    _ft_pending = None
    result.update({"token": token, "pid": _ft_pid})
    _ft_reply(result)


def OnIdle():
    global _ft_next, _ft_running, _ft_pending
    if _ft_previous_idle:
        _ft_previous_idle()
    if _ft_running:
        return
    try:
        now = _ft_time.monotonic()
        if now >= _ft_next:
            _ft_running = True
            _ft_watch(now)
            if _ft_managed and now >= _ft_awake:
                # Our application closed, FL changed, or the lease expired.
                # Ignore even unfinished jobs until a new session starts.
                _ft_pending = None
                _ft_next = now + 0.6
                return
            _ft_next = now + (0.08 if now < _ft_awake or _ft_pending else 0.5)
            _ft_poll()
    except Exception:
        # An unreadable request must not stop the host controller's callbacks.
        pass
    finally:
        _ft_running = False
