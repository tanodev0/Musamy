import os
import sys
import tempfile
import unittest

import mido

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from keyboard import build_keys, is_black  # noqa: E402
from midi_parser import TempoMap, empty_song, load_midi, save_midi  # noqa: E402


def write_midi(tracks, tpb=480):
    """tracks: list of lists of mido messages (with delta ticks)."""
    mid = mido.MidiFile(ticks_per_beat=tpb, type=1)
    for msgs in tracks:
        mid.tracks.append(mido.MidiTrack(msgs))
    return save_tmp(mid)


def save_tmp(mid):
    fd, path = tempfile.mkstemp(suffix=".mid")
    os.close(fd)
    mid.save(path)
    return path


class ParserTests(unittest.TestCase):
    def test_tempo_change_converts_ticks_to_seconds(self):
        conductor = [
            mido.MetaMessage("set_tempo", tempo=500000, time=0),
            mido.MetaMessage("set_tempo", tempo=1000000, time=480),
        ]
        notes = [
            mido.Message("note_on", note=60, velocity=100, time=0),
            mido.Message("note_off", note=60, velocity=0, time=480),   # 0 -> 0.5 s
            mido.Message("note_on", note=62, velocity=90, time=0),
            mido.Message("note_on", note=62, velocity=0, time=480),    # 0.5 -> 1.5 s (vel 0 = off)
        ]
        song = load_midi(write_midi([conductor, notes]))
        a, b = song.notes
        self.assertEqual((a.pitch, a.velocity, a.track), (60, 100, 1))
        self.assertAlmostEqual(a.end, 0.5)
        self.assertAlmostEqual(b.start, 0.5)
        self.assertAlmostEqual(b.end, 1.5)
        self.assertAlmostEqual(song.duration, 1.5)
        bars = song.beats_between(0, 1.6)
        self.assertEqual([round(t, 3) for t, _ in bars], [0.0, 0.5, 1.5])

    def test_overlapping_same_pitch_and_dangling_note(self):
        msgs = [
            mido.Message("note_on", note=64, velocity=80, time=0),
            mido.Message("note_on", note=64, velocity=70, time=240),
            mido.Message("note_off", note=64, time=240),   # closes first (FIFO)
            mido.Message("note_off", note=64, time=240),   # closes second
            mido.Message("note_on", note=67, velocity=50, time=0),  # never closed
            mido.MetaMessage("end_of_track", time=480),
        ]
        song = load_midi(write_midi([msgs]))
        got = sorted((n.pitch, n.start, n.end, n.velocity) for n in song.notes)
        self.assertEqual(got, [(64, 0.0, 0.5, 80), (64, 0.25, 0.75, 70), (67, 0.75, 1.25, 50)])

    def test_parts_are_instruments_per_track_and_channel(self):
        cello = [mido.MetaMessage("track_name", name="Cello"),
                 mido.Message("program_change", channel=1, program=42),
                 mido.Message("note_on", channel=1, note=48, velocity=90),
                 mido.Message("control_change", channel=1, control=64, value=127, time=10),
                 mido.Message("note_off", channel=1, note=48, time=470)]
        # type-0 style: one track, two channels
        mixed = [mido.Message("program_change", channel=0, program=40),
                 mido.Message("note_on", channel=0, note=76, velocity=90),
                 mido.Message("note_on", channel=9, note=38, velocity=90),
                 mido.Message("note_off", channel=0, note=76, time=480),
                 mido.Message("note_off", channel=9, note=38)]
        song = load_midi(write_midi([cello, mixed]))
        parts = list(song.parts.values())
        self.assertEqual([p.key for p in parts], [(0, 1), (1, 0), (1, 9)])
        self.assertEqual([p.program for p in parts], [42, 40, 0])
        self.assertEqual(parts[0].name, "Cello")
        self.assertTrue(parts[2].drum)
        (c,) = song.controls
        self.assertEqual((c.track, c.channel, c.kind, c.a, c.b), (0, 1, "cc", 64, 127))

    def test_tempo_map_inverse(self):
        tm = TempoMap(480, [(0, 500000), (480, 1000000)])
        for tick in (0, 100, 480, 900, 2000):
            self.assertAlmostEqual(tm.ticks(tm.seconds(tick)), tick)


class SaveTests(unittest.TestCase):
    def test_round_trip_keeps_notes_programs_controls_and_tempo(self):
        conductor = [mido.MetaMessage("set_tempo", tempo=600000)]
        tr = [mido.MetaMessage("track_name", name="Viola"),
              mido.Message("program_change", channel=2, program=41),
              mido.Message("note_on", channel=2, note=60, velocity=77, time=240),
              mido.Message("control_change", channel=2, control=64, value=127, time=0),
              mido.Message("note_off", channel=2, note=60, time=480)]
        src = load_midi(write_midi([conductor, tr]))
        fd, out = tempfile.mkstemp(suffix=".mid")
        os.close(fd)
        save_midi(src, out)
        back = load_midi(out)
        key = lambda n: (n.pitch, round(n.start, 4), round(n.end, 4), n.velocity, n.channel)
        self.assertEqual(list(map(key, back.notes)), list(map(key, src.notes)))
        self.assertEqual([(p.name, p.program) for p in back.parts.values()], [("Viola", 41)])
        self.assertEqual([(round(c.time, 4), c.a, c.b) for c in back.controls],
                         [(round(c.time, 4), c.a, c.b) for c in src.controls])

    def test_empty_song_saves(self):
        fd, out = tempfile.mkstemp(suffix=".mid")
        os.close(fd)
        save_midi(empty_song(), out)
        self.assertEqual(load_midi(out).notes, [])


class KeyboardTests(unittest.TestCase):
    def test_is_black(self):
        self.assertFalse(is_black(60))
        self.assertTrue(is_black(61))
        self.assertFalse(is_black(64))
        self.assertTrue(is_black(70))

    def test_white_keys_tile_width_and_black_keys_sit_on_boundaries(self):
        keys = build_keys(21, 108, 1040)
        whites = [k for k in keys.values() if not k.black]
        self.assertEqual(len(keys), 88)
        self.assertEqual(len(whites), 52)
        self.assertAlmostEqual(whites[0].x, 0)
        self.assertAlmostEqual(whites[-1].x + whites[-1].w, 1040)
        cs = keys[61]
        self.assertAlmostEqual(cs.x + cs.w / 2, keys[62].x)


if __name__ == "__main__":
    unittest.main()
