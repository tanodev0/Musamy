"""Tests del worker de Muscriptor. Necesitan numpy (están en el entorno de Muscriptor):

    "~/Library/Application Support/Musamy/muscriptor-env/bin/python" -m unittest tests.test_worker
"""
import io
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

try:
    import numpy as np
    import mido
    import muscriptor_worker as w
except ImportError:  # entorno de Musamy (sin numpy): se saltan
    np = None


def tone(sr, pitch, start, dur, amp, total):
    t = np.arange(int(dur * sr)) / sr
    f = 440 * 2 ** ((pitch - 69) / 12)
    wave = sum(np.sin(2 * np.pi * f * k * t) / k for k in (1, 2, 3)) * np.exp(-t * 3) * amp
    out = np.zeros(int(total * sr))
    i = int(start * sr)
    out[i:i + len(wave)] += wave
    return out


@unittest.skipIf(np is None, "requiere numpy (entorno de Muscriptor)")
class VelocityTests(unittest.TestCase):
    SR = 22050

    def test_louder_notes_get_higher_velocity(self):
        notes = [(60, 0.5), (64, 1.5), (67, 2.5), (72, 3.5), (55, 4.5)]
        amps = [0.02, 0.08, 0.3, 0.7, 0.15]
        audio = sum(tone(self.SR, p, s, 0.8, a, 6.0) for (p, s), a in zip(notes, amps))
        audio += np.random.default_rng(0).normal(0, 0.001, len(audio))
        vel = w.estimate_velocities(audio, self.SR, [(p, s, False) for p, s in notes])
        order = np.argsort(amps)
        self.assertEqual(list(np.argsort(vel)), list(order))
        self.assertTrue(all(25 <= v <= 120 for v in vel))

    def test_drums_and_tiny_sets_are_left_alone(self):
        audio = tone(self.SR, 60, 0.5, 0.5, 0.5, 2.0)
        self.assertEqual(w.estimate_velocities(audio, self.SR, [(38, 0.5, True)]), [w.DEFAULT_VELOCITY])

    def test_apply_velocities_rewrites_note_ons_only(self):
        mid = mido.MidiFile(ticks_per_beat=480)
        tr = mido.MidiTrack([mido.MetaMessage("set_tempo", tempo=500000),
                             mido.Message("note_on", note=60, velocity=100, time=0),
                             mido.Message("note_off", note=60, velocity=0, time=480),
                             mido.Message("note_on", note=64, velocity=100, time=480),
                             mido.Message("note_off", note=64, velocity=0, time=480)])
        mid.tracks.append(tr)
        buf = io.BytesIO()
        mid.save(file=buf)
        audio = tone(self.SR, 60, 0.0, 0.5, 0.05, 3.0) + tone(self.SR, 64, 1.0, 0.5, 0.6, 3.0)
        out, n = w.apply_velocities(buf.getvalue(), audio, self.SR)
        back = mido.MidiFile(file=io.BytesIO(out))
        ons = [m.velocity for m in back.tracks[0] if m.type == "note_on" and m.velocity > 0]
        self.assertEqual(n, 2)
        self.assertLess(ons[0], ons[1])
        notes = lambda t: [(m.type, m.note, m.time) for m in t if not m.is_meta]
        self.assertEqual(notes(back.tracks[0]), notes(tr))   # solo cambia la velocity


@unittest.skipIf(np is None, "requiere numpy (entorno de Muscriptor)")
class ModelChoiceTests(unittest.TestCase):
    def test_uses_requested_model_when_accessible(self):
        self.assertEqual(w.choose_model("medium", lambda s: True), "medium")

    def test_falls_back_to_the_closest_accessible_model(self):
        only_large = lambda s: s == "large"
        self.assertEqual(w.choose_model("medium", only_large), "large")
        self.assertEqual(w.choose_model("small", only_large), "large")
        self.assertEqual(w.choose_model("large", lambda s: s == "small"), "small")
        self.assertEqual(w.choose_model("small", lambda s: s in ("medium", "large")), "medium")

    def test_none_when_no_license_accepted(self):
        self.assertIsNone(w.choose_model("medium", lambda s: False))


if __name__ == "__main__":
    unittest.main()
