"""Musamy — piano roll vertical: abre un .mid, muestra las notas cayendo sobre un teclado,
suena con FluidSynth, recibe tu piano MIDI en tiempo real, graba y edita notas.

Uso:  python piano_roll.py [archivo.mid]
"""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import time

import pygame

from editor import Editor
from engine import LIVE_CHANNEL, Player, make_synth
from gm import FAMILIES, GM_NAMES
from importer import MODELS, SOURCE_LABEL, ImportJob, classify, save_hf_token
from live import SUSTAIN, DualChannelFilter, MidiInput, Recorder
from midi_parser import Part, empty_song, load_midi, save_midi
from roll import KEYBOARD_H, Roll

APP_NAME = "Musamy"
LOG_PATH = os.path.expanduser(f"~/Library/Logs/{APP_NAME}/midi_input.log")
SAVE_DIR = os.path.expanduser(f"~/Music/{APP_NAME}")
LOG_MAX_LINES = 200_000
PANEL_W = 280
LEAD_IN = 2.0
EXPORT_MAX_H = 20000
TEXT = (220, 222, 230)
TEXT_DIM = (130, 134, 150)
PANEL_BG = (26, 27, 34)
ROW_HI = (38, 40, 52)
ACCENT = (94, 186, 255)
RECORD = (235, 70, 70)
LIVE_PEDAL = (255, 176, 64)
SNAPS = [(0, "libre"), (1, "1 pulso"), (2, "1/2 pulso"), (4, "1/4 pulso")]
HELP = ("ESPACIO play/pausa · Flechas/rueda mover · +/- zoom · [ ] velocidad · R grabar · "
        "I importar canción · N nuevo · S guardar · P silencio · G rejilla · Tab panel · O abrir")


def load_font(size, bold=False):
    for name in ("Helvetica Neue", "Helvetica", "Arial", "DejaVu Sans"):
        path = pygame.font.match_font(name, bold=bold)
        if path:
            return pygame.font.Font(path, size)
    return pygame.font.Font(None, size + 4)


def fit(font, text, width):
    if font.size(text)[0] <= width:
        return text
    while text and font.size(text + "…")[0] > width:
        text = text[:-1]
    return text + "…"


def ask_file() -> str | None:
    """Selector de archivos nativo (macOS: osascript, Linux: zenity)."""
    try:
        if sys.platform == "darwin":
            script = ('POSIX path of (choose file with prompt "Elige un MIDI o un audio (mp3, wav…)" '
                      'of type {"public.midi-audio", "public.audio", "public.movie", "mid", "midi"})')
            r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
        else:
            r = subprocess.run(["zenity", "--file-selection", "--file-filter=*.mid *.midi"],
                               capture_output=True, text=True)
    except FileNotFoundError:
        return None
    return r.stdout.strip() or None


def read_clipboard() -> str:
    try:
        return subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=2).stdout
    except Exception:
        return ""


def open_url(url):
    subprocess.Popen(["open", url])


def export_png(roll: Roll, midi_path: str | None) -> str:
    width = 52 * 24
    dur = roll.song.duration + 1
    pps = min(120.0, (EXPORT_MAX_H - KEYBOARD_H) / dur)
    surf = pygame.Surface((width, int(dur * pps) + KEYBOARD_H))
    roll.draw(surf, 0.0, pps, active=False)
    base = os.path.splitext(midi_path)[0] if midi_path else os.path.join(os.getcwd(), "piano_roll")
    out = base + "_pianoroll.png"
    pygame.image.save(surf, out)
    return out


class App:
    def __init__(self, path=None):
        pygame.display.init()
        pygame.font.init()
        pygame.display.set_caption(APP_NAME)
        self.screen = pygame.display.set_mode((1400, 860), pygame.RESIZABLE)
        self.font = load_font(15)
        self.bold = load_font(15, bold=True)
        self.small = load_font(12)
        self.tiny = load_font(11)
        self.clock = pygame.time.Clock()

        self.synth, warning = make_synth()
        if sys.stdout:  # en la app empaquetada puede no haber consola
            print(f"{APP_NAME}: audio =", warning or (f"FluidSynth + {self.synth.name}" if self.synth.name else "sin sonido"), flush=True)
        self.player = Player(self.synth)
        self.song = empty_song()
        self.roll = Roll(self.song)
        self.editor = Editor(self.song)
        self.player.load(self.song)

        self.live_program = 0
        self.synth.program(LIVE_CHANNEL, self.live_program, False)
        self.midi_queue: queue.Queue = queue.Queue()
        self.midi_in = MidiInput(self.on_midi)
        self.recorder = Recorder()
        self.recordings = 0
        self.saved_at = 0
        self.confirm_new_at = -10_000
        self.live_held: dict[int, float] = {}            # tecla -> instante (reloj real)
        self.live_sustained: dict[int, float] = {}       # soltadas pero sostenidas por el pedal
        self.live_pedal = False
        self.midi_filter = DualChannelFilter()
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        self.midi_log = open(LOG_PATH, "w", buffering=1)   # se vacía en cada arranque
        self.midi_log_lines = 0
        self.live_trail: list[tuple[int, float, float]] = []

        self.pps = 140.0
        self.snap_i = 3
        self.selected = None
        self.target_part = None
        self.drag = None
        self.last_click = (0, (0, 0))
        self.picker = None              # ("part", key) | ("live",)
        self.job = None                 # ImportJob en marcha
        self.importing = None           # cuadro de importar: {"mode", "text", "msg"}
        self.pending_source = None      # se reintenta tras dar acceso a Hugging Face
        self.import_model_i = 1         # medium
        self.import_piano_only = False
        self.panel_scroll = 0
        self.show_panel = True
        self.show_help = True
        self.areas: list[tuple[pygame.Rect, callable]] = []
        self._target = self.areas
        self.labels: dict = {}
        self.panel_labels: dict = {}
        self.modal: list[tuple[pygame.Rect, callable]] = []   # zonas del selector
        self.auditions: list[tuple[float, int, int]] = []
        self.message, self.message_until = "", 0

        ports = MidiInput.available()
        if ports:
            self.connect(ports[0])
        if warning:
            self.flash(warning, 6000)
        if path:
            self.open_any(path)      # .mid, audio o enlace (también «Abrir con > Musamy»)

    # --- utilidades ------------------------------------------------------------------
    def flash(self, text, ms=3000):
        self.message = text
        self.message_until = pygame.time.get_ticks() + ms

    @staticmethod
    def fmt(s):
        s = max(0, s)
        return f"{int(s // 60)}:{int(s % 60):02d}"

    @property
    def snap_div(self):
        return SNAPS[self.snap_i][0]

    def roll_rect(self):
        w, h = self.screen.get_size()
        x = PANEL_W if self.show_panel else 0
        return pygame.Rect(x, 0, w - x, h)

    def reload(self):
        self.roll.rebuild()
        self.player.load(self.song)

    # --- archivos ----------------------------------------------------------------------
    def set_song(self, song, start=-LEAD_IN):
        self.stop_recording()
        self.player.pause()
        self.song = song
        self.roll = Roll(song)
        self.editor.set_song(song)
        self.saved_at = 0
        self.selected = self.target_part = self.drag = None
        self.recordings = 0
        self.player.load(song)
        self.player.seek(start)
        name = os.path.basename(song.path) if song.path else "Sin título"
        pygame.display.set_caption(f"{APP_NAME} — {name}")

    def open(self, path):
        try:
            song = load_midi(path)
        except Exception as e:
            self.flash(f"No se pudo abrir: {e}", 5000)
            return
        self.set_song(song)
        self.flash(f"{len(song.notes)} notas · {len(song.parts)} instrumentos · "
                   f"{self.fmt(song.duration)}")

    def unsaved(self):
        return len(self.editor.history) != self.saved_at

    def new_song(self):
        """Sale de la canción actual y deja un lienzo vacío para tus notas."""
        now = pygame.time.get_ticks()
        if self.unsaved() and now - self.confirm_new_at > 3000:
            self.confirm_new_at = now
            self.flash("Hay cambios sin guardar: pulsa N otra vez para descartarlos (S guarda)", 3000)
            return
        self.confirm_new_at = -10_000
        self.set_song(empty_song(), start=0.0)
        self.flash("Proyecto nuevo: toca tu piano y pulsa R, o Cmd+arrastra para dibujar notas", 4000)

    def save(self):
        if self.song.path:
            out = os.path.splitext(self.song.path)[0] + "_editado.mid"
        else:
            os.makedirs(SAVE_DIR, exist_ok=True)
            out = os.path.join(SAVE_DIR, time.strftime("grabacion_%Y%m%d_%H%M%S.mid"))
        try:
            save_midi(self.song, out)
            self.saved_at = len(self.editor.history)
            self.flash(f"Guardado: {out}", 6000)
        except Exception as e:
            self.flash(f"No se pudo guardar: {e}", 6000)

    # --- piano MIDI ----------------------------------------------------------------------
    def connect(self, name):
        try:
            self.midi_in.open(name) if name else self.midi_in.close()
            self.flash(f"Piano conectado: {name}" if name else "Entrada MIDI desconectada")
        except Exception as e:
            self.flash(f"No se pudo abrir {name}: {e}", 5000)

    def next_port(self):
        ports = [None] + MidiInput.available()
        cur = ports.index(self.midi_in.name) if self.midi_in.name in ports else 0
        if len(ports) == 1:
            self.flash("No se detecta ningún dispositivo MIDI. Conecta tu piano por USB.", 4000)
            return
        self.connect(ports[(cur + 1) % len(ports)])

    def on_midi(self, msg):
        """Hilo de rtmidi: suena ya mismo; la parte visual/grabación va por la cola."""
        ok = self.midi_filter.accept(msg, time.perf_counter())
        self.log_midi(msg, ok)
        if not ok:
            return                       # copia del mismo mensaje por otro canal
        s = self.synth
        if msg.type == "note_on" and msg.velocity > 0:
            s.noteon(LIVE_CHANNEL, msg.note, msg.velocity)
        elif msg.type in ("note_off", "note_on"):
            s.noteoff(LIVE_CHANNEL, msg.note)
        elif msg.type == "control_change":
            s.cc(LIVE_CHANNEL, msg.control, msg.value)
        elif msg.type == "pitchwheel":
            s.pitch(LIVE_CHANNEL, msg.pitch)
        else:
            return
        self.midi_queue.put((self.player.now(), time.perf_counter(), msg))

    def log_midi(self, msg, accepted):
        """Registro de todo lo que llega por el cable (para diagnosticar notas colgadas)."""
        if self.midi_log_lines >= LOG_MAX_LINES:
            self.midi_log.seek(0)
            self.midi_log.truncate()
            self.midi_log_lines = 0
        now = time.time()
        stamp = time.strftime("%H:%M:%S", time.localtime(now)) + f".{int(now * 1000) % 1000:03d}"
        self.midi_log.write(f"{stamp} {'' if accepted else 'DUP '}{msg}\n")
        self.midi_log_lines += 1

    def panic(self):
        """Corta cualquier nota colgada (tecla P)."""
        self.synth.all_off(LIVE_CHANNEL)
        if not self.player.playing:
            for ch in set(self.player.channel_of.values()):
                self.synth.all_off(ch)
        wall, t = time.perf_counter(), self.player.now()
        stuck = {**self.live_sustained, **self.live_held}
        self.live_trail += [(p, st, wall) for p, st in stuck.items()]
        for p in stuck:
            self.recorder.note_off(t, p)
        self.recorder.control(t, "cc", SUSTAIN, 0)
        self.live_held.clear()
        self.live_sustained.clear()
        self.live_pedal = False
        self.midi_log.write(f"--- PANICO (tecla P): {sorted(stuck) or 'ninguna nota colgada'}\n")
        self.flash("Silencio: notas colgadas cortadas", 1500)

    def process_midi(self):
        rec = self.recorder
        while True:
            try:
                t, wall, msg = self.midi_queue.get_nowait()
            except queue.Empty:
                break
            if msg.type == "note_on" and msg.velocity > 0:
                old = self.live_sustained.pop(msg.note, None)
                if old is not None:
                    self.live_trail.append((msg.note, old, wall))
                self.live_held[msg.note] = wall
                rec.note_on(t, msg.note, msg.velocity)
            elif msg.type in ("note_off", "note_on"):
                start = self.live_held.pop(msg.note, None)
                if start is not None:
                    if self.live_pedal:      # sigue sonando: la nota sigue creciendo
                        self.live_sustained[msg.note] = start
                    else:
                        self.live_trail.append((msg.note, start, wall))
                rec.note_off(t, msg.note)
            elif msg.type == "control_change":
                if msg.control == SUSTAIN:
                    down = msg.value >= 64
                    if self.live_pedal and not down:
                        self.live_trail += [(p, st, wall) for p, st in self.live_sustained.items()]
                        self.live_sustained.clear()
                    self.live_pedal = down
                rec.control(t, "cc", msg.control, msg.value)
            elif msg.type == "pitchwheel":
                rec.control(t, "pitch", msg.pitch)

    def live_notes(self):
        now = time.perf_counter()
        roll_h = self.screen.get_height() - KEYBOARD_H
        max_age = roll_h / self.pps + 0.5
        self.live_trail = [x for x in self.live_trail if now - x[2] < max_age]
        out = [(p, now - s, now - e) for p, s, e in self.live_trail]
        out += [(p, now - s, 0) for p, s in self.live_held.items()]
        out += [(p, now - s, 0) for p, s in self.live_sustained.items()]
        return out

    # --- grabación -----------------------------------------------------------------------
    def toggle_record(self):
        if self.recorder.active:
            self.stop_recording()
            return
        if not self.midi_in.name:
            self.flash("Primero conecta tu piano (Entrada MIDI en el panel)", 4000)
            return
        self.recorder.start()
        self.player.play()
        self.flash("Grabando… toca tu piano. R para terminar.", 2500)

    def stop_recording(self):
        if not self.recorder.active:
            return
        self.process_midi()
        song = self.song
        track = max((p.track for p in song.parts.values()), default=-1) + 1
        ch = song.free_channel()
        notes, controls = self.recorder.stop(self.player.now(), track, ch)
        if not notes:
            self.flash("No se grabó ninguna nota")
            return
        self.editor.begin()
        self.recordings += 1
        part = Part(track, ch, f"Grabación {self.recordings}", self.live_program)
        song.parts[part.key] = part
        song.notes += notes
        song.controls += controls
        song.refresh()
        self.target_part = part.key
        self.reload()
        self.flash(f"{len(notes)} notas grabadas en «{part.name}» ({part.instrument})", 4000)

    # --- instrumentos ----------------------------------------------------------------------
    def toggle_part(self, key):
        part = self.song.parts[key]
        self.player.set_visible(key, not part.visible)
        if self.selected is not None and self.selected.part == key:
            self.selected = None

    def choose_program(self, program):
        kind = self.picker[0]
        if kind == "live":
            self.live_program = program
            self.synth.program(LIVE_CHANNEL, program, False)
            self.flash(f"Tu piano suena como: {GM_NAMES[program]}")
        else:
            key = self.picker[1]
            self.player.set_program(key, program)
            self.flash(f"{self.song.parts[key].name}: {GM_NAMES[program]}")
        self.picker = None

    # --- edición ---------------------------------------------------------------------------
    def audition(self, part_key, pitch, vel=100):
        ch = self.player.channel_of.get(part_key)
        if ch is not None and not self.player.playing:
            self.synth.noteon(ch, pitch, vel)
            self.auditions.append((time.perf_counter() + 0.35, ch, pitch))

    def edit_target(self):
        parts = self.song.parts
        if self.target_part in parts and parts[self.target_part].visible:
            return parts[self.target_part]
        for p in parts.values():
            if p.visible and not p.drum:
                return p
        part = Part(max((p.track for p in parts.values()), default=-1) + 1,
                    self.song.free_channel(), "Notas nuevas", self.live_program)
        parts[part.key] = part
        self.roll.rebuild()
        self.player.load(self.song)
        return part

    def roll_mouse_down(self, lx, ly, now_ms):
        if ly >= self.roll.geo[1]:        # clic en el teclado: toca la nota
            pitch = self.roll.pitch_at(lx)
            self.synth.noteon(LIVE_CHANNEL, pitch, 100)
            self.auditions.append((time.perf_counter() + 0.4, LIVE_CHANNEL, pitch))
            return
        if self.player.playing:
            self.flash("Pausa la reproducción (Espacio) para editar notas", 2000)
            return
        double = now_ms - self.last_click[0] < 350 and \
            abs(lx - self.last_click[1][0]) + abs(ly - self.last_click[1][1]) < 8
        self.last_click = (now_ms, (lx, ly))
        cmd = bool(pygame.key.get_mods() & (pygame.KMOD_META | pygame.KMOD_CTRL))
        note = self.roll.hit(lx, ly)
        if note is None and cmd:          # Cmd + arrastrar en vacío: dibujar nota
            part = self.edit_target()
            start = self.editor.snap(self.roll.time_at(ly), self.snap_div)
            self.editor.begin()
            self.selected = self.editor.add(part, self.roll.pitch_at(lx), start, self.min_length(start))
            self.target_part = part.key
            self.roll.rebuild()
            self.drag = {"mode": "draw", "orig": self.selected, "y0": ly, "p0": None,
                         "changed": True}
            self.audition(part.key, self.selected.pitch)
            return
        if note is None:
            self.selected = None
            if double and ly < self.roll.geo[1]:
                part = self.edit_target()
                start = self.editor.snap(self.roll.time_at(ly), self.snap_div)
                length = self.editor.beat_length(start) / max(1, self.snap_div or 1)
                self.editor.begin()
                self.selected = self.editor.add(part, self.roll.pitch_at(lx), start, length)
                self.target_part = part.key
                self.reload()
                self.audition(part.key, self.selected.pitch)
            return
        self.selected = note
        self.target_part = note.part
        rect = self.roll.note_rect(note)
        on_edge = ly - rect.top <= max(3, min(6, rect.height // 3))
        mode = "resize" if cmd or on_edge else "move"   # Cmd + arrastrar nota: alargar
        self.editor.begin()
        self.drag = {"mode": mode, "orig": note, "y0": ly, "p0": self.roll.pitch_at(lx),
                     "changed": False}
        self.audition(note.part, note.pitch, note.velocity)

    def roll_mouse_drag(self, lx, ly):
        d = self.drag
        orig, cur = d["orig"], self.selected
        dt = (d["y0"] - ly) / self.pps
        if d["mode"] == "move":
            start = self.editor.snap(orig.start + dt, self.snap_div)
            pitch = orig.pitch + self.roll.pitch_at(lx) - d["p0"]
            pitch = max(self.roll.low, min(self.roll.high, pitch))  # no salir del teclado
            if (start, pitch) == (cur.start, cur.pitch):
                return
            new = self.editor.move(cur, start, pitch)
            if new.pitch != cur.pitch:
                self.audition(new.part, new.pitch, new.velocity)
        else:
            if d["mode"] == "draw":   # el final sigue al ratón
                end = self.editor.snap(self.roll.time_at(ly), self.snap_div)
                end = max(end, orig.start + self.min_length(orig.start))
            else:
                end = self.editor.snap(orig.end + dt, self.snap_div)
            if end == cur.end:
                return
            new = self.editor.resize(cur, end)
        self.selected = new
        d["changed"] = True
        self.roll.rebuild()

    def min_length(self, start):
        """Duración mínima de una nota dibujada: un paso de la rejilla."""
        return self.editor.beat_length(start) / (self.snap_div or 4)

    def roll_mouse_up(self):
        if self.drag:
            if self.drag["changed"]:
                self.player.load(self.song)
            else:
                self.editor.discard()
        self.drag = None

    def delete_selected(self):
        if self.selected is None:
            return
        self.editor.begin()
        self.editor.delete(self.selected)
        self.selected = None
        self.reload()

    def undo(self):
        if self.editor.undo():
            self.selected = None
            self.reload()
            self.flash("Deshecho", 1200)

    # --- transporte ------------------------------------------------------------------------
    def end_time(self):
        return max(self.song.duration, self.player.now() if self.recorder.active else 0)

    def seek(self, t):
        self.player.seek(max(-LEAD_IN, min(self.end_time(), t)))

    def toggle_play(self):
        if self.player.playing:
            self.stop_recording()
            self.player.pause()
        else:
            if self.player.now() >= self.song.duration:
                self.player.seek(-LEAD_IN)
            self.player.play()

    # --- importar canción (enlace / audio → MIDI con Muscriptor) -------------------------
    def open_any(self, path_or_text):
        """Abre un .mid, o convierte un audio/enlace."""
        src = classify(path_or_text)
        if src and src.kind == "midi":
            self.open(src.value)
        elif src and src.kind in ("file", "youtube", "soundcloud", "spotify", "url"):
            self.start_import(src)
        else:
            self.flash("No reconozco ese archivo: usa un .mid o un audio (mp3, wav, m4a…)", 3500)

    def open_import(self, mode="link", msg=""):
        clip = read_clipboard().strip() if mode == "link" else ""
        src = classify(clip) if clip and len(clip) < 2000 else None
        text = clip if src and src.kind not in ("midi", "unsupported") else ""
        self.importing = {"mode": mode, "text": text, "msg": msg}

    def start_import(self, src):
        if src is None:
            self.flash("Pega un enlace de YouTube, Spotify o SoundCloud, o la ruta de un audio", 3500)
            return
        if src.kind == "unsupported":
            self.flash("De Spotify solo vale el enlace de una canción (no listas ni álbumes)", 4000)
            return
        if src.kind == "midi":
            self.importing = None
            self.open(src.value)
            return
        if self.job:
            self.flash("Ya hay una conversión en marcha (Esc la cancela)", 3000)
            return
        self.importing = None
        self.pending_source = src
        self.job = ImportJob(src, MODELS[self.import_model_i][0], self.import_piano_only)
        self.job.start()

    def check_job(self):
        job = self.job
        if not job or not job.finished:
            return
        self.job = None
        if sys.stdout:
            print(f"{APP_NAME}: importación -> {job.result or f'error [{job.error_kind}] {job.error}'}", flush=True)
        if job.result:
            self.pending_source = None
            self.open(job.result)
            self.flash(f"Transcripción lista: {os.path.basename(job.result)}", 5000)
        elif job.error_kind == "auth":
            self.open_import("token", job.error or "")
        elif job.error_kind == "cancelled":
            self.flash("Conversión cancelada", 2000)
        else:
            self.flash(f"No se pudo convertir: {job.error}", 9000)

    def submit_token(self):
        token = self.importing["text"].strip()
        if not token:
            return
        self.importing["msg"] = "Comprobando el token…"
        self.draw()
        ok, msg = save_hf_token(token)
        if ok:
            self.importing = None
            self.flash("Acceso a Muscriptor listo", 3000)
            if self.pending_source:
                self.start_import(self.pending_source)
        else:
            self.importing["msg"] = msg
            self.importing["text"] = ""

    def import_key(self, k, cmd):
        imp = self.importing
        if k == pygame.K_ESCAPE:
            self.importing = None
        elif k in (pygame.K_RETURN, pygame.K_KP_ENTER):
            if imp["mode"] == "token":
                self.submit_token()
            else:
                self.start_import(classify(imp["text"]))
        elif k == pygame.K_BACKSPACE:
            imp["text"] = "" if cmd else imp["text"][:-1]
        elif cmd and k == pygame.K_v:
            imp["text"] += read_clipboard().strip()
        return True

    def pick_audio_file(self):
        path = ask_file()
        if path:
            self.open_any(path)

    def draw_import(self):
        scr, imp = self.screen, self.importing
        w, h = scr.get_size()
        veil = pygame.Surface((w, h), pygame.SRCALPHA)
        veil.fill((0, 0, 0, 170))
        scr.blit(veil, (0, 0))
        box = pygame.Rect(0, 0, min(w - 40, 760), 330)
        box.center = (w / 2, h / 2)
        pygame.draw.rect(scr, PANEL_BG, box, border_radius=12)
        self.modal.append((box, lambda: None))
        self._target = self.modal
        x, y = box.x + 24, box.y + 20
        field = pygame.Rect(x, y + 70, box.w - 48, 34)

        if imp["mode"] == "token":
            self.text(self.bold, "Acceso a Muscriptor (una sola vez)", (x, y))
            lines = ["Los pesos de Muscriptor están en Hugging Face y piden aceptar su licencia (gratis, uso no comercial).",
                     "1. Acepta la licencia  ·  2. Crea un token de lectura  ·  3. Pégalo aquí (Cmd+V) y pulsa Enter"]
            for i, line in enumerate(lines):
                self.text(self.small, fit(self.small, line, box.w - 48), (x, y + 26 + i * 18), TEXT_DIM)
            shown = "•" * min(len(imp["text"]), 48)
        else:
            self.text(self.bold, "Importar canción a MIDI con Muscriptor", (x, y))
            self.text(self.small, "Pega un enlace de YouTube, Spotify o SoundCloud (Cmd+V), o elige / arrastra un audio.",
                      (x, y + 26), TEXT_DIM)
            shown = imp["text"]
        pygame.draw.rect(scr, (16, 17, 22), field, border_radius=8)
        pygame.draw.rect(scr, ACCENT, field, width=1, border_radius=8)
        caret = "|" if (pygame.time.get_ticks() // 500) % 2 == 0 else ""
        self.text(self.font, fit(self.font, shown, field.w - 24) + caret, (field.x + 10, field.y + 8))

        y = field.bottom + 14
        if imp["mode"] == "token":
            self.button(pygame.Rect(x, y, 230, 30), "1. Aceptar la licencia",
                        lambda: open_url("https://huggingface.co/MuScriptor/muscriptor-medium"))
            self.button(pygame.Rect(x + 240, y, 230, 30), "2. Crear token",
                        lambda: open_url("https://huggingface.co/settings/tokens"))
            if imp["msg"]:
                self.text(self.small, fit(self.small, imp["msg"], box.w - 48), (x, y + 44), RECORD)
        else:
            src = classify(imp["text"]) if imp["text"].strip() else None
            if src and src.kind == "unsupported":
                label, col = "Spotify: pega el enlace de una canción, no de una lista o álbum", RECORD
            elif src:
                label = "Detectado: " + SOURCE_LABEL[src.kind] + (" (se busca la misma canción en YouTube)" if src.kind == "spotify" else "")
                col = (126, 224, 129)
            else:
                label, col = ("Esperando un enlace o archivo…" if not imp["text"].strip() else "No reconozco esto"), TEXT_DIM
            self.text(self.small, label, (x, y), col)
            y += 30
            self.text(self.small, "Calidad", (x, y + 6), TEXT_DIM)
            for i, (_, name) in enumerate(MODELS):
                r = pygame.Rect(x + 70 + i * 140, y, 132, 28)
                sel = i == self.import_model_i
                self.button(r, name, lambda i=i: setattr(self, "import_model_i", i),
                            color=(52, 80, 110) if sel else ROW_HI)
            y += 38
            self.button(pygame.Rect(x + 70, y, 270, 28),
                        ("Sí" if self.import_piano_only else "No") + " · Solo piano (para tocarla)",
                        lambda: setattr(self, "import_piano_only", not self.import_piano_only),
                        color=(52, 80, 110) if self.import_piano_only else ROW_HI)
            y += 44
            self.button(pygame.Rect(x, y, 190, 32), "Elegir audio…", self.pick_audio_file)
            self.button(pygame.Rect(box.right - 24 - 210, y, 210, 32), "Convertir a MIDI (Enter)",
                        lambda: self.start_import(classify(self.importing["text"])), color=(46, 70, 104))
        self._target = self.areas
        self.text(self.tiny, "Esc para cerrar · Usa solo música que tengas derecho a transcribir.",
                  (x, box.bottom - 22), TEXT_DIM)

    def draw_job(self, sub):
        job = self.job
        box = pygame.Rect(12, 58, min(sub.get_width() - 24, 560), 62)
        pygame.draw.rect(sub, (30, 32, 44), box, border_radius=10)
        pygame.draw.rect(sub, (52, 80, 110), box, width=1, border_radius=10)
        title = job.title or SOURCE_LABEL.get(job.source.kind, "")
        head = f"{job.stage}…" + (f"  {title}" if title else "")
        sub.blit(self.bold.render(fit(self.bold, head, box.w - 24), True, TEXT), (box.x + 12, box.y + 8))
        bar = pygame.Rect(box.x + 12, box.y + 34, box.w - 24, 8)
        pygame.draw.rect(sub, (50, 52, 66), bar, border_radius=4)
        if job.progress > 0:
            done = bar.copy()
            done.w = max(8, int(bar.w * job.progress))
            pygame.draw.rect(sub, ACCENT, done, border_radius=4)
        else:   # sin porcentaje: barra que se mueve
            pos = (pygame.time.get_ticks() // 8) % (bar.w + 80) - 80
            pygame.draw.rect(sub, ACCENT, pygame.Rect(bar.x + max(0, pos), bar.y, 80, 8).clip(bar), border_radius=4)
        info = (job.detail + "  ·  " if job.detail else "") + "Esc cancela"
        sub.blit(self.tiny.render(fit(self.tiny, info, box.w - 24), True, TEXT_DIM), (box.x + 12, box.y + 45))

    # --- eventos -----------------------------------------------------------------------------
    def handle(self, ev):
        if ev.type == pygame.QUIT:
            return False
        if ev.type == pygame.DROPFILE:
            self.open_any(ev.file)
        elif ev.type == pygame.TEXTINPUT and self.importing:
            self.importing["text"] += ev.text
        elif ev.type == pygame.MOUSEWHEEL:
            mx, my = pygame.mouse.get_pos()
            if self.picker or self.importing:
                pass
            elif self.show_panel and mx < PANEL_W:
                self.panel_scroll = max(0, self.panel_scroll - ev.y * 30)
            else:
                self.seek(self.player.now() + ev.y * 60 / self.pps)
        elif ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
            modal = self.picker or self.importing
            for rect, action in reversed(self.modal if modal else self.areas):
                if rect.collidepoint(ev.pos):
                    action()
                    return True
            if modal:
                self.picker = self.importing = None
                return True
            rr = self.roll_rect()
            if rr.collidepoint(ev.pos):
                if ev.pos[1] < 8:
                    self.seek((ev.pos[0] - rr.x) / rr.w * self.end_time())
                else:
                    self.roll_mouse_down(ev.pos[0] - rr.x, ev.pos[1], pygame.time.get_ticks())
        elif ev.type == pygame.MOUSEMOTION and self.drag:
            rr = self.roll_rect()
            self.roll_mouse_drag(ev.pos[0] - rr.x, ev.pos[1])
        elif ev.type == pygame.MOUSEBUTTONUP and ev.button == 1:
            self.roll_mouse_up()
        elif ev.type == pygame.KEYDOWN:
            return self.key(ev)
        return True

    def key(self, ev):
        k = ev.key
        cmd = ev.mod & (pygame.KMOD_META | pygame.KMOD_CTRL)
        if self.importing:
            return self.import_key(k, cmd)
        if k == pygame.K_ESCAPE:
            if self.job:
                self.job.cancel()
                self.flash("Cancelando la conversión…", 1500)
                return True
            if self.picker:
                self.picker = None
                return True
            if self.selected is not None:
                self.selected = None
                return True
            return False
        if cmd and k == pygame.K_z:
            self.undo()
        elif k == pygame.K_s:
            self.save()
        elif k == pygame.K_n:
            self.new_song()
        elif k == pygame.K_p:
            self.panic()
        elif k == pygame.K_i:
            self.open_import()
        elif k == pygame.K_o:
            path = ask_file()
            if path:
                self.open_any(path)
        elif k == pygame.K_h:
            self.show_help = not self.show_help
        elif k == pygame.K_TAB:
            self.show_panel = not self.show_panel
        elif k == pygame.K_SPACE:
            self.toggle_play()
        elif k == pygame.K_r:
            self.toggle_record()
        elif k == pygame.K_g:
            self.snap_i = (self.snap_i + 1) % len(SNAPS)
            self.flash(f"Rejilla: {SNAPS[self.snap_i][1]}", 1500)
        elif k in (pygame.K_DELETE, pygame.K_BACKSPACE):
            self.delete_selected()
        elif k == pygame.K_HOME:
            self.seek(-LEAD_IN)
        elif k == pygame.K_UP:
            self.seek(self.player.now() + 2)
        elif k == pygame.K_DOWN:
            self.seek(self.player.now() - 2)
        elif k in (pygame.K_PLUS, pygame.K_EQUALS, pygame.K_KP_PLUS):
            self.pps = min(800, self.pps * 1.2)
        elif k in (pygame.K_MINUS, pygame.K_KP_MINUS):
            self.pps = max(20, self.pps / 1.2)
        elif k == pygame.K_RIGHTBRACKET:
            self.player.set_speed(min(4.0, round(self.player.speed + 0.25, 2)))
        elif k == pygame.K_LEFTBRACKET:
            self.player.set_speed(max(0.25, round(self.player.speed - 0.25, 2)))
        elif k == pygame.K_e and self.song.notes:
            self.flash("Exportando…", 60000)
            self.draw()
            self.flash(f"Guardado: {export_png(self.roll, self.song.path)}", 6000)
        return True

    # --- dibujo ------------------------------------------------------------------------------
    def text(self, font, s, pos, color=TEXT):
        self.screen.blit(font.render(s, True, color), pos)

    def button(self, rect, label, action, color=ROW_HI, fg=TEXT):
        hover = rect.collidepoint(pygame.mouse.get_pos())
        pygame.draw.rect(self.screen, shade_up(color) if hover else color, rect, border_radius=6)
        txt = self.font.render(label, True, fg)
        self.screen.blit(txt, txt.get_rect(center=rect.center))
        self._target.append((rect, action))   # panel o cuadro abierto, según quién dibuje
        (self.labels if self._target is self.modal else self.panel_labels)[label] = rect

    def draw_panel(self):
        scr = self.screen
        h = scr.get_height()
        scr.fill(PANEL_BG, (0, 0, PANEL_W, h))
        bottom_h = 340
        list_h = h - bottom_h
        mouse = pygame.mouse.get_pos()

        self.text(self.tiny, "INSTRUMENTOS  (clic en el cuadro = mostrar/ocultar)", (14, 14), TEXT_DIM)
        parts = list(self.song.parts.values())
        row_h = 46
        max_scroll = max(0, len(parts) * row_h - (list_h - 40))
        self.panel_scroll = min(self.panel_scroll, max_scroll)
        clip = pygame.Rect(0, 36, PANEL_W, list_h - 40)
        scr.set_clip(clip)
        if not parts:
            self.text(self.small, "Abre un .mid (O) o graba tu piano (R)", (14, 46), TEXT_DIM)
        for i, part in enumerate(parts):
            y = 38 + i * row_h - self.panel_scroll
            if y + row_h < clip.top or y > clip.bottom:
                continue
            row = pygame.Rect(6, y, PANEL_W - 12, row_h - 4)
            if part.key == self.target_part:
                pygame.draw.rect(scr, ROW_HI, row, border_radius=6)
            col = self.roll.part_color(part.key)
            box = pygame.Rect(14, y + 12, 18, 18)
            if part.visible:
                pygame.draw.rect(scr, col, box, border_radius=4)
                pygame.draw.lines(scr, (20, 20, 24), False,
                                  [(box.x + 4, box.y + 9), (box.x + 8, box.y + 13), (box.x + 14, box.y + 5)], 2)
            else:
                pygame.draw.rect(scr, col, box, width=2, border_radius=4)
            name_col = TEXT if part.visible else TEXT_DIM
            self.text(self.bold, fit(self.bold, part.name, PANEL_W - 60), (42, y + 4), name_col)
            inst = pygame.Rect(42, y + 23, PANEL_W - 56, 18)
            hov = inst.collidepoint(mouse) and clip.collidepoint(mouse) and not part.drum
            label = part.instrument + ("" if part.drum else "  ›")
            self.text(self.small, fit(self.small, label, inst.w), (inst.x, inst.y + 1),
                      ACCENT if hov else TEXT_DIM)
            key = part.key
            self.areas.append((row.clip(clip), lambda k=key: setattr(self, "target_part", k)))
            self.areas.append((box.inflate(8, 8).clip(clip), lambda k=key: self.toggle_part(k)))
            if not part.drum:
                self.areas.append((inst.clip(clip), lambda k=key: self.open_picker(("part", k))))
        scr.set_clip(None)

        # --- Piano MIDI ---
        y = h - bottom_h
        scr.fill((34, 35, 44), (0, y, PANEL_W, 1))
        y += 12
        self.text(self.tiny, "TU PIANO (MIDI)", (14, y), TEXT_DIM)
        pill = pygame.Rect(PANEL_W - 78, y - 3, 64, 17)
        pygame.draw.rect(scr, LIVE_PEDAL if self.live_pedal else ROW_HI, pill, border_radius=8)
        lbl = self.tiny.render("PEDAL", True, (20, 20, 24) if self.live_pedal else TEXT_DIM)
        scr.blit(lbl, lbl.get_rect(center=pill.center))
        y += 20
        port = self.midi_in.name or "Ninguna (clic para buscar)"
        self.text(self.small, "Entrada", (14, y), TEXT_DIM)
        r = pygame.Rect(80, y - 3, PANEL_W - 94, 22)
        self.button(r, fit(self.small, port, r.w - 12), self.next_port)
        y += 28
        self.text(self.small, "Sonido", (14, y), TEXT_DIM)
        r = pygame.Rect(80, y - 3, PANEL_W - 94, 22)
        self.button(r, fit(self.small, GM_NAMES[self.live_program] + "  ›", r.w - 12),
                    lambda: self.open_picker(("live",)))
        y += 34
        rec = self.recorder.active
        blink = rec and (pygame.time.get_ticks() // 500) % 2 == 0
        self.button(pygame.Rect(14, y, PANEL_W - 28, 32),
                    "●  Parar grabación (R)" if rec else "●  Grabar (R)", self.toggle_record,
                    color=RECORD if blink else (120, 40, 44) if rec else ROW_HI)
        y += 40
        self.button(pygame.Rect(14, y, PANEL_W - 28, 28), "♪  Importar canción (I)", self.open_import,
                    color=(46, 70, 104))
        y += 36
        half = (PANEL_W - 36) // 2
        self.button(pygame.Rect(14, y, half, 28), "Nuevo (N)", self.new_song)
        self.button(pygame.Rect(22 + half, y, half, 28), "Guardar (S)", self.save)
        y += 40
        for line in ("EDITAR (en pausa)",
                     "Arrastrar nota: mover tiempo/tono",
                     "Cmd+arrastrar nota: alargar/acortar",
                     "Cmd+arrastrar en vacío: dibujar nota",
                     "Doble clic en vacío: nota nueva",
                     "Supr: borrar · Cmd+Z: deshacer",
                     f"G rejilla: {SNAPS[self.snap_i][1]}"):
            self.text(self.tiny, line, (14, y), TEXT_DIM if line[0] != "E" else TEXT)
            y += 16

    def open_picker(self, target):
        self.picker = target

    def draw_picker(self):
        scr = self.screen
        w, h = scr.get_size()
        shade_s = pygame.Surface((w, h), pygame.SRCALPHA)
        shade_s.fill((0, 0, 0, 170))
        scr.blit(shade_s, (0, 0))
        box = pygame.Rect(0, 0, min(w - 40, 1120), min(h - 40, 760))
        box.center = (w / 2, h / 2)
        pygame.draw.rect(scr, PANEL_BG, box, border_radius=10)
        self.modal.append((box, lambda: None))   # clic dentro del cuadro no lo cierra
        if self.picker[0] == "live":
            title, current = "Sonido de tu piano", self.live_program
        else:
            part = self.song.parts[self.picker[1]]
            title, current = f"Instrumento para «{part.name}»", part.program
        self.text(self.bold, title + "   (Esc para cerrar)", (box.x + 20, box.y + 14))
        col_w = (box.w - 40) / 4
        line = min(18, (box.h - 60) / 36)
        mouse = pygame.mouse.get_pos()
        for f, family in enumerate(FAMILIES):
            cx = box.x + 20 + (f // 4) * col_w
            cy = box.y + 48 + (f % 4) * 9 * line
            self.text(self.tiny, family.upper(), (cx, cy + 3), ACCENT)
            for j in range(8):
                prog = f * 8 + j
                r = pygame.Rect(cx, cy + (j + 1) * line, col_w - 10, line)
                if prog == current:
                    pygame.draw.rect(scr, (52, 80, 110), r, border_radius=4)
                elif r.collidepoint(mouse):
                    pygame.draw.rect(scr, ROW_HI, r, border_radius=4)
                self.text(self.small, fit(self.small, f"{prog + 1}. {GM_NAMES[prog]}", r.w - 8),
                          (r.x + 6, r.y + 2))
                self.modal.append((r, lambda p=prog: self.choose_program(p)))

    def draw(self):
        scr = self.screen
        self.areas, self.modal = [], []
        self._target = self.areas
        self.labels, self.panel_labels = {}, {}
        w, h = scr.get_size()
        rr = self.roll_rect()
        t = self.player.now()
        sub = scr.subsurface(rr)
        self.roll.draw(sub, t, self.pps, selected=self.selected, live=self.live_notes())

        if not self.song.notes and not self.live_held and not self.live_trail:
            for i, line in enumerate(("Arrastra un .mid o un mp3 a esta ventana, o pulsa I para pegar un enlace",
                                      "…o toca tu piano (R graba) · Cmd+arrastra para dibujar notas")):
                txt = self.font.render(line, True, TEXT if i == 0 else TEXT_DIM)
                sub.blit(txt, ((rr.w - txt.get_width()) / 2, (h - KEYBOARD_H) / 2 - 20 + i * 28))

        end = self.end_time()
        sub.fill((40, 42, 54), (0, 0, rr.w, 6))
        if end > 0:
            sub.fill(RECORD if self.recorder.active else ACCENT,
                     (0, 0, rr.w * max(0.0, min(1.0, t / end)), 6))
        name = os.path.basename(self.song.path) if self.song.path else "Sin título"
        state = "● GRABANDO" if self.recorder.active else ("" if self.player.playing else "[pausa]")
        info = (f"{name}   {self.fmt(t)} / {self.fmt(end)}   vel x{self.player.speed:g}   "
                f"zoom {self.pps:.0f}px/s   {state}")
        sub.blit(self.font.render(info, True, RECORD if self.recorder.active else TEXT), (12, 14))
        if self.show_help:
            sub.blit(self.tiny.render(HELP, True, TEXT_DIM), (12, 36))

        if self.show_panel:
            self.draw_panel()
        if self.job:
            self.draw_job(sub)
        if self.picker:
            self.draw_picker()
        if self.importing:
            self.draw_import()
        if pygame.time.get_ticks() < self.message_until:
            txt = self.font.render(self.message, True, TEXT)
            box = txt.get_rect(center=(rr.centerx, 78)).inflate(28, 16)
            pygame.draw.rect(scr, (44, 46, 60), box, border_radius=8)
            scr.blit(txt, txt.get_rect(center=box.center))
        pygame.display.flip()

    # --- bucle -------------------------------------------------------------------------------
    def tick(self):
        self.process_midi()
        self.check_job()
        now = time.perf_counter()
        for item in [a for a in self.auditions if a[0] <= now]:
            self.synth.noteoff(item[1], item[2])
            self.auditions.remove(item)
        p = self.player
        if p.playing and not self.recorder.active and p.now() >= self.song.duration + 0.3:
            p.pause()
            p.seek(self.song.duration)

    def run(self):
        running = True
        while running:
            self.clock.tick(60)
            for ev in pygame.event.get():
                running = self.handle(ev) and running
            self.tick()
            self.draw()
        self.close()

    def close(self):
        if self.job:
            self.job.cancel()
        self.stop_recording()
        self.midi_in.close()
        self.midi_log.close()
        self.player.close()
        self.synth.close()
        pygame.quit()


def shade_up(color):
    return tuple(min(255, c + 18) for c in color)


if __name__ == "__main__":
    App(sys.argv[1] if len(sys.argv) > 1 else None).run()
