import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from editor import Editor  # noqa: E402
from engine import LIVE_CHANNEL, Player  # noqa: E402
from live import DualChannelFilter, Recorder  # noqa: E402
from midi_parser import Note, Part, empty_song  # noqa: E402


class FakeSynth:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        return lambda *a: self.calls.append((name, *a))


def song_with(*notes, parts=((0, 0, 0),)):
    s = empty_song()
    for tr, ch, prog in parts:
        s.parts[(tr, ch)] = Part(tr, ch, f"P{tr}", prog)
    s.notes = list(notes)
    s.refresh()
    return s


class RecorderTests(unittest.TestCase):
    def test_records_notes_controls_and_closes_held_notes(self):
        r = Recorder()
        r.start()
        r.note_on(1.0, 60, 100)
        r.note_on(1.2, 64, 90)
        r.control(1.3, "cc", 1, 50)    # modulación: se guarda tal cual
        r.note_off(1.5, 60)
        r.note_on(1.6, 60, 0)          # velocity 0 with nothing open: ignored
        notes, controls = r.stop(2.0, track=3, channel=4)
        self.assertEqual([(n.pitch, n.start, n.end, n.velocity, n.track, n.channel) for n in notes],
                         [(60, 1.0, 1.5, 100, 3, 4), (64, 1.2, 2.0, 90, 3, 4)])
        self.assertEqual([(c.time, c.a, c.b, c.track, c.channel) for c in controls],
                         [(1.3, 1, 50, 3, 4)])
        self.assertFalse(r.active)

    def test_sustain_pedal_becomes_note_length(self):
        r = Recorder()
        r.start()
        r.control(0.5, "cc", 64, 127)  # pedal abajo
        r.note_on(1.0, 60, 100)
        r.note_off(1.2, 60)            # tecla suelta, sigue sonando
        r.note_on(1.4, 64, 90)
        r.note_off(1.5, 64)
        r.control(2.0, "cc", 64, 0)    # pedal arriba: ambas terminan aquí
        r.note_on(2.5, 67, 80)
        r.note_off(2.7, 67)            # sin pedal: duración normal
        notes, controls = r.stop(3.0, track=0, channel=0)
        self.assertEqual([(n.pitch, n.start, n.end) for n in notes],
                         [(60, 1.0, 2.0), (64, 1.4, 2.0), (67, 2.5, 2.7)])
        self.assertEqual(controls, [])  # el pedal ya está en las duraciones

    def test_restrike_under_pedal_ends_previous_note(self):
        r = Recorder()
        r.start()
        r.control(0.0, "cc", 64, 127)
        r.note_on(1.0, 60, 100)
        r.note_off(1.1, 60)
        r.note_on(1.5, 60, 100)        # misma tecla otra vez con el pedal pisado
        r.note_off(1.6, 60)
        notes, _ = r.stop(3.0, track=0, channel=0)   # pedal nunca soltado: hasta el final
        self.assertEqual([(n.start, n.end) for n in notes], [(1.0, 1.5), (1.5, 3.0)])


class DualChannelFilterTests(unittest.TestCase):
    """El Clavinova CLP-820 manda cada nota y pedal por los canales 1 y 2."""

    def msg(self, kind, ch, **kw):
        import mido
        return mido.Message(kind, channel=ch, **kw)

    def test_drops_copy_on_other_channel(self):
        f = DualChannelFilter()
        self.assertTrue(f.accept(self.msg("note_on", 0, note=60, velocity=90), 10.000))
        self.assertFalse(f.accept(self.msg("note_on", 1, note=60, velocity=90), 10.001))
        self.assertTrue(f.accept(self.msg("control_change", 0, control=64, value=127), 10.002))
        self.assertFalse(f.accept(self.msg("control_change", 1, control=64, value=127), 10.003))
        self.assertTrue(f.accept(self.msg("note_on", 0, note=60, velocity=0), 10.5))
        self.assertFalse(f.accept(self.msg("note_on", 1, note=60, velocity=0), 10.501))

    def test_keeps_real_repeats_and_different_notes(self):
        f = DualChannelFilter()
        self.assertTrue(f.accept(self.msg("note_on", 0, note=60, velocity=90), 1.0))
        self.assertTrue(f.accept(self.msg("note_on", 1, note=48, velocity=90), 1.001))  # otra nota
        self.assertTrue(f.accept(self.msg("note_on", 0, note=60, velocity=90), 1.002))  # mismo canal
        self.assertTrue(f.accept(self.msg("note_on", 1, note=60, velocity=90), 1.2))    # mucho después


class PlayerTests(unittest.TestCase):
    def setUp(self):
        self.synth = FakeSynth()
        self.song = song_with(Note(60, 0.0, 1.0, 100, 0, 0), Note(72, 0.5, 0.8, 90, 1, 1),
                              parts=((0, 0, 40), (1, 1, 42)))
        self.player = Player(self.synth, threaded=False)
        self.player.load(self.song)

    def sent(self, kind):
        return [c[1:] for c in self.synth.calls if c[0] == kind]

    def test_programs_set_on_load_and_live_channel_reserved(self):
        progs = self.sent("program")
        chans = {c[0] for c in progs}
        self.assertNotIn(LIVE_CHANNEL, chans)
        self.assertEqual(sorted(p[1] for p in progs), [40, 42])

    def test_advance_dispatches_in_order_and_skips_hidden_parts(self):
        self.player.set_visible((1, 1), False)
        self.player.advance(0.9)
        ons = self.sent("noteon")
        self.assertEqual([o[1] for o in ons], [60])
        self.player.advance(1.1)
        self.assertEqual([o[1] for o in self.sent("noteoff")], [60])

    def test_seek_silences_and_resumes_from_new_position(self):
        self.player.advance(0.6)
        self.synth.calls.clear()
        self.player.seek(0.7)
        self.assertTrue(self.sent("all_off"))
        self.player.advance(0.75)
        self.assertEqual(self.sent("noteon"), [])     # 72 started at 0.5: not retriggered
        self.player.advance(1.0)
        self.assertEqual(sorted(o[1] for o in self.sent("noteoff")), [60, 72])

    def test_set_program_overrides_instrument(self):
        self.player.set_program((0, 0), 73)
        ch = self.player.channel_of[(0, 0)]
        self.assertIn((ch, 73, False), self.sent("program"))


class EditorTests(unittest.TestCase):
    def setUp(self):
        self.song = song_with(Note(60, 0.0, 0.5, 100, 0, 0))
        self.ed = Editor(self.song)

    def test_move_resize_add_delete_and_undo(self):
        n = self.song.notes[0]
        self.ed.begin()
        n = self.ed.move(n, start=1.0, pitch=62)
        self.assertEqual((n.pitch, n.start, n.end), (62, 1.0, 1.5))
        n = self.ed.resize(n, end=2.0)
        self.assertEqual(n.end, 2.0)
        self.ed.begin()
        m = self.ed.add(self.song.parts[(0, 0)], 64, 0.25, 0.5)
        self.assertEqual(len(self.song.notes), 2)
        self.ed.begin()
        self.ed.delete(m)
        self.assertEqual(len(self.song.notes), 1)
        self.ed.undo()
        self.assertEqual(len(self.song.notes), 2)
        self.ed.undo()
        self.ed.undo()
        self.assertEqual([(x.pitch, x.start, x.end) for x in self.song.notes], [(60, 0.0, 0.5)])

    def test_resize_keeps_minimum_length_and_snap_uses_grid(self):
        n = self.song.notes[0]
        n = self.ed.resize(n, end=-5)
        self.assertGreater(n.end, n.start)
        # 120 bpm, 1/4 de pulso = 0.125 s
        self.assertAlmostEqual(self.ed.snap(0.30, 4), 0.25)
        self.assertAlmostEqual(self.ed.snap(0.30, 0), 0.30)


if __name__ == "__main__":
    unittest.main()
