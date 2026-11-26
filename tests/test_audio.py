import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from engine import FluidSynth, find_soundfont  # noqa: E402


@unittest.skipUnless(find_soundfont(), "sin soundfont")
class RealAudioTests(unittest.TestCase):
    def test_audio_driver_actually_renders(self):
        """Si el driver no procesa audio, las voces nunca terminan (y no se oye nada)."""
        s = FluidSynth(find_soundfont())
        try:
            s.noteon(0, 60, 1)            # casi inaudible
            time.sleep(0.2)
            self.assertGreater(s.fs.get_active_voice_count(), 0)
            s.noteoff(0, 60)
            deadline = time.time() + 2.0
            while s.fs.get_active_voice_count() and time.time() < deadline:
                time.sleep(0.05)
            self.assertEqual(s.fs.get_active_voice_count(), 0, "el driver de audio no procesa")
        finally:
            s.close()


if __name__ == "__main__":
    unittest.main()
