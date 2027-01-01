"""A process-owned CoreMIDI source for FL Studio's dedicated routing script."""
from __future__ import annotations

import ctypes as ct

from .transfer import TransferError


class MidiPort:
    """Expose an input in FL without writing the user's MIDI configuration or sending notes."""

    def __init__(self):
        self.client = ct.c_uint32()
        self.source = ct.c_uint32()
        self._midi = None

    def _bind(self):
        cf = ct.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        midi = ct.CDLL("/System/Library/Frameworks/CoreMIDI.framework/CoreMIDI")
        ref, ptr, integer = ct.c_uint32, ct.c_void_p, ct.c_int32
        cf.CFStringCreateWithCString.argtypes = [ptr, ct.c_char_p, ref]
        cf.CFStringCreateWithCString.restype = ptr
        cf.CFRelease.argtypes = [ptr]
        cf.CFRelease.restype = None
        midi.MIDIClientCreate.argtypes = [ptr, ptr, ptr, ct.POINTER(ref)]
        midi.MIDISourceCreateWithProtocol.argtypes = [ref, ptr, integer, ct.POINTER(ref)]
        midi.MIDIObjectSetIntegerProperty.argtypes = [ref, ptr, integer]
        midi.MIDIEndpointDispose.argtypes = [ref]
        midi.MIDIClientDispose.argtypes = [ref]
        midi.MIDIGetNumberOfSources.argtypes = []
        midi.MIDIGetNumberOfSources.restype = ct.c_ulong
        midi.MIDIGetSource.argtypes = [ct.c_ulong]
        midi.MIDIGetSource.restype = ref
        self._cf, self._midi = cf, midi

    def visible(self):
        if not self.source.value:
            return False
        return any(self._midi.MIDIGetSource(n) == self.source.value
                   for n in range(self._midi.MIDIGetNumberOfSources()))

    def open(self):
        if self.visible():
            return "available"
        if self.client.value:
            self.close()
        if self._midi is None:
            self._bind()
        name = self._cf.CFStringCreateWithCString(None, b"FL Transfer", 0x08000100)  # UTF-8
        if not name:
            raise TransferError("无法创建 CoreMIDI 端口名称。")
        try:
            status = self._midi.MIDIClientCreate(name, None, None, ct.byref(self.client))
            if not status:
                status = self._midi.MIDISourceCreateWithProtocol(self.client, name, 1, ct.byref(self.source))
            if status:
                raise TransferError(f"无法创建 FL Transfer 的 CoreMIDI 输入（{status}）。")
            # Only set the ID on our own endpoint. Never take over another device on collision.
            key = ct.c_void_p.in_dll(self._midi, "kMIDIPropertyUniqueID")
            if self._midi.MIDIObjectSetIntegerProperty(self.source, key, 0x46544C52):
                raise TransferError("FL Transfer 的 MIDI 标识已被占用，请关闭其他实例后重新连接。")
        except Exception:
            self.close()
            raise
        finally:
            self._cf.CFRelease(name)
        return "available"

    def close(self):
        if self.source.value:
            self._midi.MIDIEndpointDispose(self.source)
            self.source.value = 0
        if self.client.value:
            self._midi.MIDIClientDispose(self.client)
            self.client.value = 0
