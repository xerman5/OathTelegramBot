"""Música sintética para el vídeo del boletín, solo con la biblioteca estándar.

Genera dos bucles WAV mono que ffmpeg repite, mezcla y reverbera:

- base: pad de cuerdas, arpa en arpegios y bajo sobre una progresión en re
  menor (Dm, B♭, F, C, Gm, B♭, Dm, A), con aire de fantasía tranquila;
- tambor: un compás de tambor de marco, para dar pulso a la galería.

Se sintetiza con tablas de onda (una vuelta de cada timbre precalculada), así
que un bucle de unos 50 segundos se calcula en pocos segundos.
"""

from __future__ import annotations

import math
import random
import wave
from array import array
from pathlib import Path

RATE = 22050
TEMPO = 76
BEAT = 60 / TEMPO
BAR = 4 * BEAT
TABLE_SIZE = 4096

# Acordes de la progresión (notas MIDI), dos compases cada uno.
PROGRESSION = (
    (50, 57, 62, 65),  # Dm
    (46, 53, 62, 65),  # B♭
    (53, 57, 60, 65),  # F
    (48, 55, 60, 64),  # C
    (55, 58, 62, 67),  # Gm
    (46, 53, 62, 65),  # B♭
    (50, 57, 62, 65),  # Dm
    (57, 61, 64, 69),  # A
)
ARPEGGIO = (0, 1, 2, 3, 2, 1, 2, 3)  # índices del acorde, en corcheas


def frequency(note: int) -> float:
    return 440.0 * 2 ** ((note - 69) / 12)


def wavetable(harmonics: tuple[float, ...]) -> list[float]:
    values = [sum(amp * math.sin(2 * math.pi * (k + 1) * i / TABLE_SIZE) for k, amp in enumerate(harmonics))
              for i in range(TABLE_SIZE)]
    peak = max(abs(v) for v in values)
    return [v / peak for v in values]


PAD = wavetable((1.0, 0.35, 0.18, 0.08, 0.04))
HARP = wavetable((1.0, 0.45, 0.2, 0.0, 0.08))
BASS = wavetable((1.0, 0.25, 0.05))


def add_note(buffer: array, start: float, seconds: float, freq: float, table: list[float], amp: float,
             attack: float, release: float, decay: float = 0.0) -> None:
    """Suma una nota a la mezcla; decay > 0 da un ataque pulsado (arpa) que se apaga."""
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


def base_loop() -> array:
    seconds = len(PROGRESSION) * 2 * BAR
    buffer = array("f", bytes(4 * int(seconds * RATE)))
    for index, chord in enumerate(PROGRESSION):
        start = index * 2 * BAR
        for note in chord:
            # Dos osciladores algo desafinados entre sí: efecto coro.
            for detune in (0.998, 1.002):
                add_note(buffer, start, 2 * BAR, frequency(note) * detune, PAD, 0.045, attack=1.4, release=1.2)
        for bar in range(2):
            add_note(buffer, start + bar * BAR, BAR * 0.9, frequency(chord[0] - 12), BASS, 0.16,
                     attack=0.05, release=0.5)
            for eighth, position in enumerate(ARPEGGIO):
                note = chord[position] + 12
                add_note(buffer, start + bar * BAR + eighth * BEAT / 2, 0.9, frequency(note), HARP, 0.09,
                         attack=0.004, release=0.3, decay=0.35)
    return buffer


def drum_loop() -> array:
    """Un compás de tambor de marco: golpe grave en 1, medio en 3 y uno suave a contratiempo."""
    buffer = array("f", bytes(4 * int(BAR * RATE)))
    noise = random.Random(7)
    for beat, amp in ((0, 0.55), (2, 0.35), (3.5, 0.2)):
        begin = int(beat * BEAT * RATE)
        phase = 0.0
        for i in range(min(int(0.45 * RATE), len(buffer) - begin)):
            t = i / RATE
            freq = 55 + 70 * math.exp(-t / 0.04)  # el tono cae al golpear
            phase += 2 * math.pi * freq / RATE
            body = math.sin(phase) * math.exp(-t / 0.16)
            skin = (noise.random() * 2 - 1) * math.exp(-t / 0.012) * 0.25
            buffer[begin + i] += amp * (body + skin)
    return buffer


def write_wav(buffer: array, target: Path) -> None:
    peak = max(1e-9, max(abs(v) for v in buffer))
    samples = array("h", (int(v / peak * 0.8 * 32767) for v in buffer))
    with wave.open(str(target), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(RATE)
        output.writeframes(samples.tobytes())


def make_music(folder: Path) -> tuple[Path, Path]:
    base, drums = folder / "musica_base.wav", folder / "musica_tambor.wav"
    write_wav(base_loop(), base)
    write_wav(drum_loop(), drums)
    return base, drums
