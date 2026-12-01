"""Importar una canción: enlace (YouTube, SoundCloud, Spotify) o archivo de audio
→ audio WAV → MIDI con Muscriptor (proceso aparte) → listo para abrir en Musamy."""
from __future__ import annotations

import hashlib
import html as html_lib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
from dataclasses import dataclass

HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
SUPPORT = os.path.expanduser("~/Library/Application Support/Musamy")
MUSCRIPTOR_PY = os.path.join(SUPPORT, "muscriptor-env", "bin", "python")
WORKER = os.path.join(HERE, "muscriptor_worker.py")
CACHE = os.path.expanduser("~/Library/Caches/Musamy/transcripciones")
OUT_DIR = os.path.expanduser("~/Music/Musamy/Transcripciones")

AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".aif", ".aiff", ".wma",
             ".mp4", ".mov", ".webm", ".mkv"}
MIDI_EXT = {".mid", ".midi"}
MODELS = [("small", "Rápido"), ("medium", "Equilibrado"), ("large", "Máxima calidad")]
SOURCE_LABEL = {
    "youtube": "YouTube", "soundcloud": "SoundCloud", "spotify": "Spotify",
    "file": "Archivo de audio", "midi": "Archivo MIDI", "url": "Enlace web",
}


@dataclass(frozen=True)
class Source:
    kind: str     # youtube | soundcloud | spotify | file | midi | url | unsupported
    value: str    # URL o ruta


def classify(text: str) -> Source | None:
    """Detecta qué ha pegado o arrastrado el usuario."""
    t = text.strip().strip("'\"").strip()
    if not t:
        return None
    if t.startswith("file://"):
        t = urllib.parse.unquote(urllib.parse.urlparse(t).path)
    if t.startswith("spotify:"):
        parts = t.split(":")
        if len(parts) == 3 and parts[1] == "track":
            return Source("spotify", f"https://open.spotify.com/track/{parts[2]}")
        return Source("unsupported", t)
    if t.startswith(("/", "~")):
        path = os.path.expanduser(t)
        ext = os.path.splitext(path)[1].lower()
        if os.path.isfile(path):
            if ext in MIDI_EXT:
                return Source("midi", path)
            if ext in AUDIO_EXT:
                return Source("file", path)
        return None
    if " " in t or "." not in t:
        return None
    url = t if re.match(r"^https?://", t) else "https://" + t
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    host = host[4:] if host.startswith("www.") else host
    if host in ("youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be",
                "youtube-nocookie.com"):
        return Source("youtube", url)
    if host == "soundcloud.com" or host.endswith(".soundcloud.com"):
        return Source("soundcloud", url)
    if host == "open.spotify.com":
        if re.search(r"/track/[A-Za-z0-9]+", url):
            return Source("spotify", url)
        return Source("unsupported", url)
    if host:
        return Source("url", url)
    return None


def spotify_query_from_html(page: str) -> str | None:
    """«Título Artista» a partir de la página pública de una canción de Spotify."""
    def meta(prop):
        m = re.search(rf'<meta[^>]+property="{prop}"[^>]+content="([^"]*)"', page)
        return html_lib.unescape(m.group(1)).strip() if m else None

    title, desc = meta("og:title"), meta("og:description")
    if title and desc:
        artist = desc.split("·")[0].strip()
        return f"{title} {artist}".strip()
    m = re.search(r"<title>(.*?) - song(?: and lyrics)? by (.*?) \| Spotify</title>", page)
    if m:
        return f"{html_lib.unescape(m.group(1))} {html_lib.unescape(m.group(2))}".strip()
    return None


def find_ffmpeg() -> str | None:
    for p in (shutil.which("ffmpeg"), "/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"):
        if p and os.path.exists(p):
            return p
    return None


def safe_name(title: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\n\r\t]+', " ", title).strip()[:80]
    return name or "Transcripcion"


class Cancelled(Exception):
    pass


class _SilentLogger:
    def debug(self, msg):
        pass

    info = warning = debug

    def error(self, msg):
        pass


class ImportJob(threading.Thread):
    """Descarga/convierte y transcribe en segundo plano. La UI lee `stage`,
    `progress` (0..1), `detail`, `error`, `error_kind` y `result`."""

    def __init__(self, source: Source, model: str = "medium", piano_only: bool = False):
        super().__init__(daemon=True)
        self.source = source
        self.model = model
        self.piano_only = piano_only
        self.stage = "Preparando"
        self.progress = 0.0
        self.detail = ""
        self.title = ""
        self.error: str | None = None
        self.error_kind: str | None = None
        self.result: str | None = None
        self._cancel = threading.Event()
        self._proc: subprocess.Popen | None = None

    # --- control ---------------------------------------------------------------
    def cancel(self):
        self._cancel.set()
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()

    @property
    def finished(self):
        return not self.is_alive()

    def _check(self):
        if self._cancel.is_set():
            raise Cancelled()

    # --- pasos -----------------------------------------------------------------
    def run(self):
        workdir = os.path.join(CACHE, "tmp")
        os.makedirs(workdir, exist_ok=True)
        try:
            wav = self._get_audio(workdir)
            self._check()
            self.result = self._transcribe(wav)
        except Cancelled:
            self.error, self.error_kind = "Cancelado", "cancelled"
        except Exception as e:  # el mensaje se muestra en la app
            if not self.error:
                self.error = str(e) or e.__class__.__name__
        finally:
            for f in os.listdir(workdir):
                try:
                    os.remove(os.path.join(workdir, f))
                except OSError:
                    pass

    def _get_audio(self, workdir) -> str:
        src = self.source
        if src.kind == "file":
            self.title = os.path.splitext(os.path.basename(src.value))[0]
            return self._to_wav(src.value, os.path.join(workdir, "audio.wav"))
        target = src.value
        if src.kind == "spotify":
            self.stage = "Buscando la canción de Spotify"
            target = "ytsearch1:" + self._spotify_query(src.value)
        return self._download(target, workdir)

    def _spotify_query(self, url) -> str:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "es"})
        with urllib.request.urlopen(req, timeout=15) as r:
            page = r.read().decode("utf-8", "replace")
        query = spotify_query_from_html(page)
        if not query:
            raise RuntimeError("No pude leer el título de esa canción de Spotify")
        self.detail = query
        return query + " audio"

    def _download(self, target, workdir) -> str:
        import yt_dlp

        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            raise RuntimeError("Falta ffmpeg (brew install ffmpeg)")
        self.stage = "Descargando audio"

        def hook(d):
            self._check()
            if d.get("status") == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                if total:
                    self.progress = min(1.0, d.get("downloaded_bytes", 0) / total)
            elif d.get("status") == "finished":
                self.stage, self.progress = "Convirtiendo audio", 1.0

        opts = {
            "format": "bestaudio/best",
            "outtmpl": os.path.join(workdir, "dl.%(ext)s"),
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,            # sin consola en la app empaquetada
            "logger": _SilentLogger(),
            "ffmpeg_location": ffmpeg,
            "progress_hooks": [hook],
            "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "wav"}],
            "postprocessor_args": {"extractaudio": ["-ar", "22050", "-ac", "1"]},
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(target, download=True)
        if info and info.get("entries"):
            info = info["entries"][0]
        self.title = (info or {}).get("title") or "Transcripcion"
        wav = os.path.join(workdir, "dl.wav")
        if not os.path.exists(wav):
            raise RuntimeError("La descarga no produjo audio")
        return wav

    def _to_wav(self, path, out) -> str:
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            raise RuntimeError("Falta ffmpeg (brew install ffmpeg)")
        self.stage = "Convirtiendo audio"
        self._proc = subprocess.Popen(
            [ffmpeg, "-y", "-loglevel", "error", "-i", path, "-vn", "-ar", "22050", "-ac", "1", out],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        _, err = self._proc.communicate()
        self._check()
        if self._proc.returncode != 0:
            raise RuntimeError("ffmpeg no pudo leer el audio: " + err.decode(errors="replace")[-200:])
        return out

    def _transcribe(self, wav) -> str:
        if not os.path.exists(MUSCRIPTOR_PY):
            self.error_kind = "missing"
            raise RuntimeError("Muscriptor no está instalado (packaging/install_muscriptor.sh)")
        h = hashlib.sha1()
        with open(wav, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        h.update(f"{self.model}|{self.piano_only}|v1".encode())
        cached = os.path.join(CACHE, h.hexdigest() + ".mid")

        if not os.path.exists(cached):
            self.stage, self.progress = "Cargando Muscriptor", 0.0
            cmd = [MUSCRIPTOR_PY, WORKER, "transcribe", wav, cached + ".part", "--model", self.model]
            if self.piano_only:
                cmd.append("--piano-only")
            self._run_worker(cmd)
            os.replace(cached + ".part", cached)

        os.makedirs(OUT_DIR, exist_ok=True)
        out = os.path.join(OUT_DIR, safe_name(self.title) + ".mid")
        shutil.copyfile(cached, out)
        return out

    def _run_worker(self, cmd):
        self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for line in self._proc.stdout:
            self._check()
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if "stage" in msg:
                self.stage = msg["stage"]
            if "progress" in msg:
                self.progress = msg["progress"]
            if "detail" in msg:
                self.detail = msg["detail"]
            if "error" in msg:
                self.error, self.error_kind = msg["error"], msg.get("kind")
        self._proc.wait()
        self._check()
        if self._proc.returncode != 0:
            if not self.error:
                self.error = (self._proc.stderr.read() or "Muscriptor falló")[-300:]
            raise RuntimeError(self.error)


def save_hf_token(token: str) -> tuple[bool, str]:
    """Guarda el token de Hugging Face (necesario para descargar los pesos)."""
    if not os.path.exists(MUSCRIPTOR_PY):
        return False, "Muscriptor no está instalado"
    r = subprocess.run([MUSCRIPTOR_PY, WORKER, "login", token.strip()],
                       capture_output=True, text=True, timeout=60)
    ok = r.returncode == 0
    return ok, (r.stdout.strip().splitlines() or [""])[-1] if ok else (r.stderr.strip()[-300:] or "Token no válido")
