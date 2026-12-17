"""Música del vídeo del boletín.

Toca la sintonía MIDI que eligió el usuario (assets/sintonia_cronicas.mid,
«boardgame news upbeat lofi»: 16 compases a 118 pulsaciones, unos 32 s). Si hay
FluidSynth y un soundfont General MIDI (en Actions, los paquetes fluidsynth y
fluid-soundfont-gm), suena con instrumentos grabados, como en un reproductor de
MIDI. Si no, con instrumentos sintéticos de tabla de onda según el programa
General MIDI de cada pista: batería (canal 10), bajo, piano eléctrico, solo de
sierra y caja de música.

Genera un bucle WAV mono que ffmpeg repite durante todo el vídeo: las colas de
las últimas notas se suman al principio para que el empalme no se note.
Cada bucle se calcula en pocos segundos.
"""

from __future__ import annotations

import math
import os
import random
import shutil
import struct
import subprocess
import wave
from array import array
from dataclasses import dataclass
from pathlib import Path

RATE = 22050
TABLE_SIZE = 4096
MIDI_FILE = Path(__file__).resolve().parent / "assets" / "sintonia_cronicas.mid"
TAIL = 1.0  # segundos de cola que se pliegan al principio del bucle
SOUNDFONTS = (
    "/usr/share/sounds/sf2/FluidR3_GM.sf2",  # fluid-soundfont-gm (Ubuntu, Actions)
    "/opt/homebrew/share/soundfonts/default.sf2",
    "/usr/local/share/soundfonts/default.sf2",
)
FLUID_RATE = 44100
FLUID_TIMEOUT = 120


def frequency(note: int) -> float:
    return 440.0 * 2 ** ((note - 69) / 12)


def wavetable(harmonics: tuple[float, ...]) -> list[float]:
    values = [sum(amp * math.sin(2 * math.pi * (k + 1) * i / TABLE_SIZE) for k, amp in enumerate(harmonics))
              for i in range(TABLE_SIZE)]
    peak = max(abs(v) for v in values)
    return [v / peak for v in values]


# Armónicos limitados para no pasar de la frecuencia de Nyquist (11 kHz) en las notas agudas.
SAW = wavetable(tuple(1 / k for k in range(1, 15)))
# Bajo brillante: sus notas (35-100 Hz) apenas suenan en un móvil, así que se oyen por los armónicos.
BASS = wavetable((1.0, 0.85, 0.65, 0.5, 0.38, 0.28, 0.2, 0.14, 0.1, 0.07))
BELL = wavetable((1.0, 0.15, 0.0, 0.35))
EPIANO = wavetable((1.0, 0.35, 0.12, 0.06, 0.03))


def add_note(buffer: array, start: float, seconds: float, freq: float, table: list[float], amp: float,
             attack: float, release: float, decay: float = 0.0) -> None:
    """Suma una nota a la mezcla; decay > 0 da un ataque pulsado que se apaga."""
    begin = int(start * RATE)
    count = min(int((seconds + release) * RATE), len(buffer) - begin)
    step = freq * TABLE_SIZE / RATE
    attack_n, hold_n, release_n = max(1, int(attack * RATE)), int(seconds * RATE), max(1, int(release * RATE))
    fall = math.exp(-1 / (decay * RATE)) if decay else 1.0
    level, phase = 1.0, 0.0
    for i in range(count):
        envelope = i / attack_n if i < attack_n else 1.0
        if i >= hold_n:
            envelope *= max(0.0, 1 - (i - hold_n) / release_n)
        buffer[begin + i] += amp * envelope * level * table[int(phase) % TABLE_SIZE]
        phase += step
        level *= fall


HIT_LENGTH = {"kick": 0.3, "snare": 0.2, "clap": 0.18, "hat": 0.05, "open_hat": 0.3}


def add_hit(buffer: array, start: float, amp: float, kind: str, noise: random.Random) -> None:
    """Percusión sintética: bombo, caja, palmada y charles (cerrado o abierto)."""
    begin = int(start * RATE)
    phase, previous = 0.0, 0.0
    for i in range(min(int(HIT_LENGTH[kind] * RATE), len(buffer) - begin)):
        t = i / RATE
        white = noise.random() * 2 - 1
        if kind == "kick":
            phase += 2 * math.pi * (48 + 110 * math.exp(-t / 0.025)) / RATE
            value = math.sin(phase) * math.exp(-t / 0.1)
        elif kind == "snare":
            phase += 2 * math.pi * 185 / RATE
            value = white * 0.7 * math.exp(-t / 0.06) + math.sin(phase) * 0.5 * math.exp(-t / 0.03)
        elif kind == "clap":
            # Tres golpes muy seguidos y una cola: la palmada «abierta» de la música pop.
            burst = max((math.exp(-(t - offset) / 0.006) for offset in (0, 0.011, 0.022) if t >= offset), default=0.0)
            value = white * (0.8 * burst + 0.35 * math.exp(-t / 0.05))
        else:
            # Derivada del ruido: quita graves y deja el brillo del platillo.
            value = (white - previous) * 0.5 * math.exp(-t / (0.09 if kind == "open_hat" else 0.012))
        previous = white
        buffer[begin + i] += amp * value


@dataclass
class Note:
    start: float    # segundos
    length: float
    key: int
    velocity: int
    channel: int
    program: int


def read_varlen(data: bytes, index: int) -> tuple[int, int]:
    value = 0
    while True:
        byte = data[index]
        index += 1
        value = (value << 7) | (byte & 0x7F)
        if byte < 0x80:
            return value, index


def read_midi(path: Path) -> tuple[list[Note], float]:
    """Notas de un MIDI de formato 0 o 1 con un solo tempo; devuelve también la duración en compases enteros."""
    data = path.read_bytes()
    if data[:4] != b"MThd":
        raise ValueError(f"{path} no es un archivo MIDI")
    tracks, division = struct.unpack(">HH", data[10:14])
    tempo, numerator, events = 500_000, 4, []  # (tic, canal, programa, nota, velocidad o None al soltar)
    position = 8 + struct.unpack(">I", data[4:8])[0]
    last_tick = 0
    for _ in range(tracks):
        size = struct.unpack(">I", data[position + 4:position + 8])[0]
        chunk, position = data[position + 8:position + 8 + size], position + 8 + size
        index, tick, status, programs = 0, 0, 0, {}
        while index < len(chunk):
            delta, index = read_varlen(chunk, index)
            tick += delta
            if chunk[index] == 0xFF:
                kind = chunk[index + 1]
                length, index = read_varlen(chunk, index + 2)
                if kind == 0x51:
                    tempo = int.from_bytes(chunk[index:index + 3], "big")
                elif kind == 0x58:
                    numerator = chunk[index]
                index += length
                continue
            if chunk[index] in (0xF0, 0xF7):
                length, index = read_varlen(chunk, index + 1)
                index += length
                continue
            if chunk[index] & 0x80:
                status, index = chunk[index], index + 1
            kind, channel = status >> 4, status & 0x0F
            if kind in (0xC, 0xD):
                if kind == 0xC:
                    programs[channel] = chunk[index]
                index += 1
                continue
            key, velocity = chunk[index], chunk[index + 1]
            index += 2
            if kind == 0x9 and velocity:
                events.append((tick, channel, programs.get(channel, 0), key, velocity))
            elif kind in (0x8, 0x9):
                events.append((tick, channel, programs.get(channel, 0), key, None))
        last_tick = max(last_tick, tick)
    seconds_per_tick = tempo / 1_000_000 / division
    open_notes: dict[tuple[int, int], tuple[int, int, int]] = {}
    notes = []
    for tick, channel, program, key, velocity in sorted(events, key=lambda e: (e[0], e[4] is not None)):
        if velocity is not None:
            open_notes[(channel, key)] = (tick, velocity, program)
        elif (channel, key) in open_notes:
            begin, level, program = open_notes.pop((channel, key))
            notes.append(Note(begin * seconds_per_tick, (tick - begin) * seconds_per_tick, key, level, channel, program))
    bar_ticks = division * numerator
    bars = max(1, math.ceil(last_tick / bar_ticks - 0.01))  # el final de pista suele ir unos tics más allá
    return notes, bars * bar_ticks * seconds_per_tick


DRUMS = {35: "kick", 36: "kick", 37: "snare", 38: "snare", 40: "snare", 39: "clap",
         42: "hat", 44: "hat", 46: "open_hat"}
DRUM_LEVEL = {"kick": 0.55, "snare": 0.32, "clap": 0.24, "hat": 0.12, "open_hat": 0.1}


def play(buffer: array, note: Note, noise: random.Random) -> None:
    """Cada pista suena con el instrumento sintético más parecido a su programa General MIDI."""
    velocity = note.velocity / 127
    if note.channel == 9:
        if kind := DRUMS.get(note.key):
            add_hit(buffer, note.start, DRUM_LEVEL[kind] * velocity / 0.8, kind, noise)
        return
    freq = frequency(note.key)
    if 32 <= note.program <= 39:  # bajos
        add_note(buffer, note.start, note.length, freq, BASS, 0.34 * velocity, attack=0.004, release=0.06, decay=0.45)
        # Una octava arriba, flojita, para que se oiga en altavoces pequeños.
        add_note(buffer, note.start, note.length, freq * 2, BASS, 0.08 * velocity, attack=0.004, release=0.06, decay=0.3)
    elif 80 <= note.program <= 87:  # solos de sintetizador: sierra con dos voces desafinadas
        for detune in (0.996, 1.004):
            add_note(buffer, note.start, note.length, freq * detune, SAW, 0.035 * velocity,
                     attack=0.01, release=0.12, decay=0.6)
    elif 8 <= note.program <= 15:  # percusión afinada: caja de música, celesta…
        add_note(buffer, note.start, note.length, freq, BELL, 0.12 * velocity, attack=0.002, release=0.25, decay=0.35)
    else:  # pianos y el resto: piano eléctrico suave
        add_note(buffer, note.start, note.length, freq, EPIANO, 0.07 * velocity, attack=0.006, release=0.15, decay=0.5)


def base_loop(path: Path = MIDI_FILE) -> array:
    notes, seconds = read_midi(path)
    loop = int(seconds * RATE)
    buffer = array("f", bytes(4 * (loop + int(TAIL * RATE))))
    noise = random.Random(7)
    for note in notes:
        play(buffer, note, noise)
    # Las colas que pasan del final suenan al principio del siguiente bucle.
    for i in range(loop, len(buffer)):
        buffer[i - loop] += buffer[i]
    return buffer[:loop]


def write_wav(buffer: array, target: Path, peak_level: float) -> None:
    peak = max(1e-9, max(abs(v) for v in buffer))
    samples = array("h", (int(v / peak * peak_level * 32767) for v in buffer))
    with wave.open(str(target), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(RATE)
        output.writeframes(samples.tobytes())


def find_soundfont() -> str:
    for candidate in (os.environ.get("SOUNDFONT", ""), *SOUNDFONTS):
        if candidate and Path(candidate).exists():
            return candidate
    return ""


def fluid_loop(target: Path, path: Path = MIDI_FILE) -> bool:
    """Toca el MIDI con FluidSynth y lo deja como bucle exacto; False si no se puede."""
    soundfont, fluidsynth = find_soundfont(), shutil.which("fluidsynth")
    if not (soundfont and fluidsynth):
        return False
    raw = target.with_name("fluidsynth.wav")
    try:
        subprocess.run([fluidsynth, "-ni", "-q", "-g", "0.8", "-F", str(raw), "-r", str(FLUID_RATE),
                        soundfont, str(path)], check=True, capture_output=True, timeout=FLUID_TIMEOUT)
        with wave.open(str(raw), "rb") as source:
            channels, width = source.getnchannels(), source.getsampwidth()
            frames = array("h", source.readframes(source.getnframes()))
    except (OSError, subprocess.SubprocessError, wave.Error) as error:
        print(f"FluidSynth no pudo tocar la sintonía ({type(error).__name__}); uso el sintetizador.")
        return False
    if width != 2 or not frames:
        return False
    # La reverberación que pasa del último compás suena al principio del bucle siguiente.
    loop = int(read_midi(path)[1] * FLUID_RATE) * channels
    mixed = array("f", frames[:loop])
    mixed.extend([0.0] * (loop - len(mixed)))
    for i in range(loop, len(frames)):
        mixed[(i - loop) % loop] += frames[i]
    peak = max(1.0, max(abs(v) for v in mixed))
    scale = min(1.0, 0.9 * 32767 / peak)  # solo baja el volumen si el pliegue satura
    with wave.open(str(target), "wb") as output:
        output.setnchannels(channels)
        output.setsampwidth(2)
        output.setframerate(FLUID_RATE)
        output.writeframes(array("h", (int(v * scale) for v in mixed)).tobytes())
    raw.unlink(missing_ok=True)
    return True


def make_music(folder: Path) -> Path:
    target = folder / "musica.wav"
    if not fluid_loop(target):
        write_wav(base_loop(), target, 0.85)
    return target
