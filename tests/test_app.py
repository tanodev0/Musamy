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
        self._orig = (piano_roll.ImportJob, piano_roll.read_clipboard)
        piano_roll.read_clipboard = lambda: ""
        self.app = piano_roll.App(one_note_midi())
        self.app.player.seek(0.5)
        self.app.draw()
        pygame.key.set_mods(0)

    def tearDown(self):
        piano_roll.ImportJob, piano_roll.read_clipboard = self._orig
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

    # --- importar canción ------------------------------------------------------------
    def fake_jobs(self):
        started = []

        class FakeJob:
            def __init__(s, source, model="medium", piano_only=False):
                s.source, s.model, s.piano_only = source, model, piano_only
                s.stage, s.progress, s.detail, s.title = "x", 0.0, "", ""
                s.error = s.error_kind = s.result = None
                s.finished = False
                s.cancelled = False
                started.append(s)

            def start(s):
                pass

            def cancel(s):
                s.cancelled = True

        piano_roll.ImportJob = FakeJob
        return started

    def test_import_dialog_prefills_link_from_clipboard_and_starts(self):
        started = self.fake_jobs()
        piano_roll.read_clipboard = lambda: "https://youtu.be/dQw4w9WgXcQ"
        self.key(pygame.K_i)
        self.assertEqual(self.app.importing["text"], "https://youtu.be/dQw4w9WgXcQ")
        self.app.draw()
        self.key(pygame.K_RETURN)
        self.assertEqual(len(started), 1)
        self.assertEqual(started[0].source.kind, "youtube")
        self.assertIsNone(self.app.importing)

    def click(self, pos):
        self.app.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=pos))
        self.app.handle(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=pos))
        self.app.draw()

    def test_dialog_buttons_respond_to_clicks(self):
        started = self.fake_jobs()
        piano_roll.read_clipboard = lambda: "https://youtu.be/dQw4w9WgXcQ"
        self.key(pygame.K_i)
        self.app.draw()
        self.click(self.app.labels["Rápido"].center)
        self.assertEqual(self.app.import_model_i, 0)
        self.click(self.app.labels["No · Solo piano (para tocarla)"].center)
        self.assertTrue(self.app.import_piano_only)
        self.click(self.app.labels["Convertir a MIDI (Enter)"].center)
        self.assertEqual([(j.source.kind, j.model, j.piano_only) for j in started],
                         [("youtube", "small", True)])

    def test_panel_buttons_behind_the_dialog_do_not_react(self):
        self.fake_jobs()
        self.key(pygame.K_i)
        self.app.draw()
        rec = self.app.panel_labels["●  Grabar (R)"]
        self.click(rec.center)                 # el clic cae fuera del cuadro: lo cierra
        self.assertFalse(self.app.recorder.active)

    def test_typing_in_dialog_does_not_trigger_shortcuts(self):
        self.fake_jobs()
        piano_roll.read_clipboard = lambda: "nada útil"
        self.key(pygame.K_i)
        self.assertEqual(self.app.importing["text"], "")
        self.app.handle(pygame.event.Event(pygame.TEXTINPUT, text="soundcloud.com/a/b"))
        self.key(pygame.K_n)                       # la N no debe crear un proyecto nuevo
        self.assertEqual(len(self.app.song.notes), 1)
        self.assertEqual(self.app.importing["text"], "soundcloud.com/a/b")
        self.key(pygame.K_BACKSPACE)
        self.assertEqual(self.app.importing["text"], "soundcloud.com/a/")
        self.assertTrue(self.key(pygame.K_ESCAPE))   # Esc cierra el cuadro, no la app
        self.assertIsNone(self.app.importing)

    def test_dropping_an_mp3_converts_it_automatically(self):
        started = self.fake_jobs()
        d = tempfile.mkdtemp()
        mp3 = os.path.join(d, "cancion.mp3")
        open(mp3, "wb").close()
        self.app.handle(pygame.event.Event(pygame.DROPFILE, file=mp3))
        self.assertEqual([(j.source.kind, j.source.value) for j in started], [("file", mp3)])

    def test_finished_job_opens_the_midi_and_escape_cancels(self):
        started = self.fake_jobs()
        self.app.start_import(piano_roll.classify("https://youtu.be/x"))
        job = started[0]
        self.key(pygame.K_ESCAPE)
        self.assertTrue(job.cancelled)
        job.finished, job.result = True, one_note_midi()
        self.app.tick()
        self.assertIsNone(self.app.job)
        self.assertEqual(self.app.song.path, job.result)

    def test_auth_error_asks_for_token_and_keeps_the_song(self):
        started = self.fake_jobs()
        self.app.start_import(piano_roll.classify("https://youtu.be/x"))
        job = started[0]
        job.finished, job.error, job.error_kind = True, "sin acceso", "auth"
        self.app.tick()
        self.assertEqual(self.app.importing["mode"], "token")
        self.assertEqual(self.app.pending_source.kind, "youtube")
        self.app.draw()

    # --- colores -------------------------------------------------------------------
    def test_black_key_notes_use_the_fixed_dark_blue(self):
        from midi_parser import Note
        roll = self.app.roll
        for part in ((0, 0), (5, 3)):                       # da igual el instrumento
            for vel in (25, 127):                           # y la fuerza
                n = Note(61, 0, 1, vel, part[1], part[0])   # Do#
                self.assertEqual(roll.note_color(n), (21, 21, 176))
        white = Note(60, 0, 1, 127, 0, 0)
        self.assertEqual(roll.note_color(white), roll.part_color((0, 0)))  # blancas: color del instrumento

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
