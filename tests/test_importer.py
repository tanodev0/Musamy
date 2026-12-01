import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from importer import classify, spotify_query_from_html  # noqa: E402


class ClassifyTests(unittest.TestCase):
    def kind(self, text):
        s = classify(text)
        return s.kind if s else None

    def test_youtube_variants(self):
        for url in ("https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                    "https://youtu.be/dQw4w9WgXcQ?si=abc",
                    "https://music.youtube.com/watch?v=dQw4w9WgXcQ&list=RD",
                    "youtube.com/shorts/abc123",
                    "  https://m.youtube.com/watch?v=x  "):
            self.assertEqual(self.kind(url), "youtube", url)

    def test_soundcloud_and_spotify(self):
        self.assertEqual(self.kind("https://soundcloud.com/artist/track-name"), "soundcloud")
        self.assertEqual(self.kind("https://on.soundcloud.com/AbCd"), "soundcloud")
        self.assertEqual(self.kind("https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC?si=x"), "spotify")
        self.assertEqual(self.kind("https://open.spotify.com/intl-es/track/4uLU6hMCjMI75M1A2tKUQC"), "spotify")
        self.assertEqual(self.kind("spotify:track:4uLU6hMCjMI75M1A2tKUQC"), "spotify")
        s = classify("https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M")
        self.assertEqual(s.kind, "unsupported")      # listas/álbumes: una canción cada vez

    def test_local_files(self):
        d = tempfile.mkdtemp()
        mp3 = os.path.join(d, "mi canción.mp3")
        mid = os.path.join(d, "tema.mid")
        for p in (mp3, mid):
            open(p, "wb").close()
        self.assertEqual(self.kind(mp3), "file")
        self.assertEqual(self.kind(f"'{mp3}'"), "file")                       # pegado con comillas
        self.assertEqual(self.kind("file://" + mp3.replace(" ", "%20")), "file")
        self.assertEqual(classify("file://" + mp3.replace(" ", "%20")).value, mp3)
        self.assertEqual(self.kind(mid), "midi")
        self.assertIsNone(self.kind(os.path.join(d, "no-existe.mp3")))
        self.assertIsNone(self.kind("hola que tal"))
        self.assertEqual(self.kind("https://example.com/audio.mp3"), "url")


class SpotifyTests(unittest.TestCase):
    def test_title_and_artist_from_page(self):
        html = ('<html><head><meta property="og:title" content="Love Story"/>'
                '<meta property="og:description" content="Taylor Swift · Fearless · Song · 2008"/>'
                '<title>Love Story - song and lyrics by Taylor Swift | Spotify</title></head></html>')
        self.assertEqual(spotify_query_from_html(html), "Love Story Taylor Swift")

    def test_falls_back_to_title_tag(self):
        html = "<title>Clair de Lune - song and lyrics by Claude Debussy | Spotify</title>"
        self.assertEqual(spotify_query_from_html(html), "Clair de Lune Claude Debussy")
        self.assertIsNone(spotify_query_from_html("<html></html>"))


if __name__ == "__main__":
    unittest.main()
