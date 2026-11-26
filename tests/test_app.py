import os
import sys
import tempfile
import unittest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import mido  # noqa: E402
import pygame  # noqa: E402

import piano_roll  # noqa: E402
from engine import NullSynth  # noqa: E402

piano_roll.make_synth = lambda: (NullSynth(), None)   # tests sin sonido
piano_roll.MidiInput.available = staticmethod(lambda: [])
piano_roll.LOG_PATH = os.path.join(tempfile.mkdtemp(), "midi_input.log")  # no pisar el log real


def one_note_midi():
    mid = mido.MidiFile(ticks_per_beat=480)
    mid.tracks.append(mido.MidiTrack([
        mido.MetaMessage("set_tempo", tempo=500000),
        mido.Message("note_on", note=60, velocity=100, time=960),   # 1.0 s
        mido.Message("note_off", note=60, time=480),                # 1.5 s
    ]))
    fd, path = tempfile.mkstemp(suffix=".mid")
    os.close(fd)
    mid.save(path)
    return path


class AppTests(unittest.TestCase):
    def setUp(self):
        self.app = piano_roll.App(one_note_midi())
        self.app.player.seek(0.5)
        self.app.draw()
        pygame.key.set_mods(0)

    def tearDown(self):
        pygame.key.set_mods(0)
        self.app.close()

    def mouse(self, kind, x, y):
        rr = self.app.roll_rect()
        etype = {"down": pygame.MOUSEBUTTONDOWN, "move": pygame.MOUSEMOTION,
                 "up": pygame.MOUSEBUTTONUP}[kind]
        extra = {"button": 1} if kind != "move" else {"rel": (0, 0), "buttons": (1, 0, 0)}
        self.app.handle(pygame.event.Event(etype, pos=(x + rr.x, y), **extra))

    def key(self, k):
        return self.app.handle(pygame.event.Event(pygame.KEYDOWN, key=k, mod=0, unicode=""))

    # --- salir de la canción actual ---------------------------------------------
    def test_new_song_stops_playback_and_clears(self):
        self.app.player.play()
        self.key(pygame.K_n)
        self.assertFalse(self.app.player.playing)
        self.assertEqual(self.app.song.notes, [])
        self.assertIsNone(self.app.song.path)

    def test_new_song_asks_twice_when_there_are_unsaved_changes(self):
        self.app.editor.begin()            # simula un cambio
        self.key(pygame.K_n)
        self.assertEqual(len(self.app.song.notes), 1)
        self.key(pygame.K_n)
        self.assertEqual(self.app.song.notes, [])

    # --- Cmd + arrastrar -----------------------------------------------------------
    def test_cmd_drag_on_note_extends_it_from_anywhere(self):
        note = self.app.song.notes[0]
        r = self.app.roll.note_rect(note)
        pygame.key.set_mods(pygame.KMOD_META)
        self.mouse("down", r.centerx, r.bottom - 5)       # parte baja: sin Cmd sería mover
        self.mouse("move", r.centerx, r.bottom - 5 - 70)  # 70 px = 0.5 s a 140 px/s
        self.mouse("up", r.centerx, r.bottom - 75)
        (n,) = self.app.song.notes
        self.assertEqual((n.pitch, n.start), (60, 1.0))
        self.assertAlmostEqual(n.end, 2.0)

    def test_cmd_drag_on_empty_space_draws_a_note(self):
        keys = self.app.roll.geo[0]
        x = keys[72].x + keys[72].w / 2
        y = self.app.roll.geo[1] - (1.0 - 0.5) * self.app.pps   # instante 1.0 s
        pygame.key.set_mods(pygame.KMOD_META)
        self.mouse("down", x, y)
        self.mouse("move", x, y - 105)                          # +0.75 s
        self.mouse("up", x, y - 105)
        new = [n for n in self.app.song.notes if n.pitch == 72]
        self.assertEqual(len(new), 1)
        self.assertAlmostEqual(new[0].start, 1.0)
        self.assertAlmostEqual(new[0].end, 1.75)
        self.app.undo()
        self.assertEqual([n.pitch for n in self.app.song.notes], [60])

    # --- notas colgadas ------------------------------------------------------------
    def test_panic_clears_stuck_live_notes(self):
        import mido
        calls = []
        self.app.synth = type("S", (), {"__getattr__": lambda s, n: lambda *a: calls.append((n, *a))})()
        self.app.midi_queue.put((0.0, 1.0, mido.Message("note_on", note=60, velocity=90)))
        self.app.midi_queue.put((0.0, 1.0, mido.Message("control_change", control=64, value=127)))
        self.app.midi_queue.put((0.0, 1.0, mido.Message("note_on", note=64, velocity=90)))
        self.app.midi_queue.put((0.0, 1.1, mido.Message("note_on", note=64, velocity=0)))
        self.app.process_midi()
        self.assertEqual((sorted(self.app.live_held), sorted(self.app.live_sustained)), ([60], [64]))
        self.key(pygame.K_p)
        self.assertEqual((self.app.live_held, self.app.live_sustained, self.app.live_pedal), ({}, {}, False))
        self.assertIn(("all_off", piano_roll.LIVE_CHANNEL), calls)

    def test_midi_input_is_logged_with_duplicates_marked(self):
        import mido
        self.app.on_midi(mido.Message("note_on", channel=0, note=60, velocity=90))
        self.app.on_midi(mido.Message("note_on", channel=1, note=60, velocity=90))
        self.app.midi_log.flush()
        with open(self.app.midi_log.name) as f:
            lines = f.read().splitlines()[-2:]
        self.assertIn("note_on", lines[0])
        self.assertNotIn("DUP", lines[0])
        self.assertIn("DUP", lines[1])

    def test_plain_drag_still_moves(self):
        note = self.app.song.notes[0]
        r = self.app.roll.note_rect(note)
        self.mouse("down", r.centerx, r.bottom - 5)
        self.mouse("move", r.centerx, r.bottom - 5 - 70)
        self.mouse("up", r.centerx, r.bottom - 75)
        (n,) = self.app.song.notes
        self.assertAlmostEqual(n.start, 1.5)
        self.assertAlmostEqual(n.end - n.start, 0.5)


if __name__ == "__main__":
    unittest.main()
