import struct
import unittest

from fltransfer import export, flp, mixer


def event(event_id, data=b""):
    return flp.Event(event_id, data)


def plugin(internal, shown=""):
    out = [event(mixer.PLUGIN_INTERNAL, internal.encode("utf-16-le") + b"\0\0")]
    if shown:
        out.append(event(mixer.PLUGIN_SHOWN, shown.encode("utf-16-le") + b"\0\0"))
    return out


def block(name="", chain=()):
    out = [event(mixer.INSERT, b"\x00")]
    if name:
        out.append(event(mixer.INSERT_NAME, name.encode("utf-16-le") + b"\0\0"))
    out.append(event(mixer.INSERT_FLAGS, b"\0" * 12))
    for index, (internal, shown) in enumerate(chain):
        out += plugin(internal, shown)
        out.append(event(mixer.PLUGIN_SLOT, struct.pack("<ii", 0, index)))
        out.append(event(155, b"\x00" * 4))
        out.append(event(128, b"\x00" * 4))
        out.append(event(41, b"\x01"))
        out.append(event(213, b"\x00" * 8))
        out.append(event(98, struct.pack("<H", index)))
    out.append(event(mixer.INSERT_VOLUME, b"\0" * 127))
    for tail in (165, 166, 154, 147):
        out.append(event(tail, bytes(4)))
    return out


def project(blocks, extra=()):
    events = [event(flp.FL_VERSION, b"26.1.0\0")]
    events += list(extra)
    if blocks:
        events.append(event(mixer.MIXER, b"\0\0"))
        events += [event(29, b"\0"), event(39, b"\0")]
        for one in blocks:
            events += one
        events.append(event(mixer.MIXER_TAIL, b"\0" * 8))
    return flp.Project(0, 1, 96, events)


class MixerTest(unittest.TestCase):
    def test_reads_name_chain_and_channel_counts(self):
        p = project([
            block("Master", [("Fruity Soft Clipper", ""), ("Fruity Limiter", "")]),
            block("Drums", [("Fruity Parametric EQ 2", "EQ")]),
            block(),
        ])
        inserts = mixer.read(p, {0: {"insert": 0}, 1: {"insert": 1}, 2: {"insert": 1}})
        self.assertEqual([i.number for i in inserts], [0, 1, 2])
        self.assertEqual([i.name for i in inserts], ["Master", "Drums", ""])
        self.assertEqual(inserts[0].label, "Master")
        self.assertEqual(inserts[0].channels, 1)
        self.assertEqual(inserts[1].channels, 2)
        self.assertEqual([s.label for s in inserts[1].slots], ["EQ"])
        self.assertEqual(inserts[1].detail, "1 个效果器 · EQ")
        self.assertEqual(inserts[2].detail, "没有效果器")

    def test_unnamed_insert_zero_is_still_master(self):
        inserts = mixer.read(project([block(), block("Bass")]))
        self.assertEqual(inserts[0].label, "Master")
        self.assertEqual(inserts[1].label, "Bass")

    def test_slot_index_comes_from_the_plugin_event(self):
        data = [event(mixer.INSERT), event(mixer.INSERT_FLAGS, b"\0" * 12)]
        for index in (4, 0):
            data += plugin("Fruity Reeverb 2")
            data.append(event(mixer.PLUGIN_SLOT, struct.pack("<ii", 7, index)))
        inserts = mixer.read(project([data]))
        self.assertEqual([s.index for s in inserts[0].slots], [4, 0])

    def test_project_without_mixer_reads_nothing(self):
        self.assertEqual(mixer.read(project([])), ())

    def test_stops_at_the_packed_tail(self):
        events = project([block("A")])
        events.events.append(event(mixer.INSERT))
        events.events.append(event(mixer.INSERT_NAME, "B".encode("utf-16-le")))
        events.events.append(event(mixer.INSERT_FLAGS, b"\0" * 12))
        self.assertEqual([i.name for i in mixer.read(events)], ["A"])


def preset_source(chain, settings=b"", count=1):
    """A minimal project shaped like the ones FL writes: version head, mixer, one insert."""
    events = [event(flp.FL_VERSION, b"26.1.0\x00"), event(159, b"\x00" * 4), event(169, b"\x00" * 4),
              event(28, b"\x00"), event(37, b"\x00"), event(mixer.MIXER, b"\x00\x00"),
              event(29, b"\x00"), event(39, b"\x00")]
    events += [event(mixer.INSERT_COLOR, b"\x35\x96\xab\x00"), event(mixer.INSERT, b"\x01"),
               event(mixer.INSERT_ICON, b"\x05\x00")] + block("Lead", chain)[1:]
    for _ in range(count - 1):
        events += block("", ())
    events.append(event(mixer.MIXER_TAIL, settings))
    return flp.Project(0, 1, 96, events)


class PresetTest(unittest.TestCase):
    def test_missing_slot_markers_are_not_inferred_and_existing_empty_slots_survive(self):
        events = block("Stereo", [("Fruity PanOMatic", "")])
        flags = next(i for i, e in enumerate(events) if e.id == 236)
        events.insert(flags + 1, event(98, struct.pack("<H", 0)))
        slot = next(i for i, e in enumerate(events) if e.id == 212)
        events[slot] = event(212, struct.pack("<ii", 1, 1))
        events.insert(slot + 1, event(203, "Auto Pan\0".encode("utf-16-le")))
        markers = [e for e in events if e.id == 98]
        markers[-1].data = struct.pack("<H", 1)
        p = project([block("Master"), events])
        self.assertEqual(mixer.read(p)[1].slots[0].label, "Auto Pan")
        again = flp.Project.parse(export.insert_preset(p, 1))
        self.assertEqual([e.value for e in again.events if e.id == 98], [0, 1])
        self.assertNotIn(235, [e.id for e in again.events])

    def test_legacy_projects_without_event_42_split_at_each_track_end(self):
        p = project([block("Master"), block("Aux", [("Delay", "")])])
        p.events = [e for e in p.events if e.id != mixer.INSERT]
        self.assertEqual([t.label for t in mixer.read(p)], ["Master", "Aux"])
        self.assertFalse(mixer.read(p)[0].slots)
        self.assertEqual(mixer.read(p)[1].slots[0].label, "Delay")

    def test_extra_send_records_do_not_shift_other_tracks(self):
        def group(n):
            return b"".join(struct.pack("<IBBHI", 0, i % 2, 31, 0x7000 + n * 64 + i // 2, n * 50 + i)
                            for i in range(32))

        routing = struct.pack("<IBBHI", 0, 0, 32, 0x7040, 8006)
        p = preset_source([], bytes(12) + group(0) + routing + group(1) + routing + group(2), count=3)
        for n in range(3):
            again = flp.Project.parse(export.insert_preset(p, n))
            self.assertEqual(again.events[-1].data, group(n))

    def test_preset_looks_like_the_ones_fl_writes(self):
        p = preset_source([("Fruity Soft Clipper", "")])
        again = flp.Project.parse(export.insert_preset(p, 0))
        self.assertEqual(again.format, export.FORMAT_MIXER)
        self.assertEqual([e.id for e in again.events],
                         [flp.FL_VERSION, 159, 169, 28, 37, mixer.INSERT_COLOR, mixer.INSERT,
                          mixer.INSERT_ICON, mixer.INSERT_NAME, mixer.INSERT_FLAGS,
                          mixer.PLUGIN_INTERNAL, mixer.PLUGIN_SLOT, 155, 128, 41, 213, 98,
                          mixer.MIXER_TAIL])

    def test_preset_carries_the_settings_record_of_that_insert(self):
        records = bytes(mixer.TAIL_HEADER) + b"" * mixer.TAIL_RECORD + b"" * mixer.TAIL_RECORD
        p = preset_source([("Fruity Soft Clipper", "")], records, count=2)
        tail = next(e.data for e in flp.Project.parse(export.insert_preset(p, 1)).events
                    if e.id == mixer.MIXER_TAIL)
        self.assertEqual(len(tail), mixer.TAIL_RECORD)
        self.assertEqual(set(tail), {2})


if __name__ == "__main__":
    unittest.main()
