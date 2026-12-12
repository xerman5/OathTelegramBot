"""Música sintética para el vídeo del boletín, solo con la biblioteca estándar.

Genera dos bucles WAV mono que ffmpeg repite, mezcla y reverbera:

- base (16 compases a 118 pulsaciones, re mayor, D-A-Bm-G): bajo en corcheas,
  arpa, pad suave, batería ligera (bombo, palmada y shaker) y una melodía tipo
  flauta en la primera mitad, con aire de folk alegre;
- galería: shaker en semicorcheas y bombo extra, que entran con la galería.

Se sintetiza con tablas de onda (una vuelta de cada timbre precalculada), así
que cada bucle se calcula en pocos segundos.
"""

from __future__ import annotations

import math
import random
import wave
from array import array
from pathlib import Path

RATE = 22050
TEMPO = 118
BEAT = 60 / TEMPO
BAR = 4 * BEAT
TABLE_SIZE = 4096

# Un acorde por compás (notas MIDI); la segunda vuelta cierra en La para volver a empezar.
PROGRESSION = (
    (50, 57, 62, 66),  # D
    (45, 57, 61, 64),  # A
    (47, 54, 59, 62),  # Bm
    (43, 55, 59, 62),  # G
    (50, 57, 62, 66),  # D
    (45, 57, 61, 64),  # A
    (43, 55, 59, 62),  # G
    (45, 57, 61, 64),  # A
) * 2
ARPEGGIO = (1, 2, 3, 2, 1, 2, 3, 2)  # índices del acorde, en corcheas
BASS_PATTERN = (0, 0, 12, 0, 0, 12, 0, 12)  # raíz y octava, en corcheas
# Melodía (compás, pulso, duración en pulsos, nota) para los ocho primeros compases.
MOTIF = ((0, 1), (1, 0.5), (1.5, 0.5), (2, 1.5), (3.5, 0.5))
MELODY_NOTES = (
    (69, 66, 69, 74, 71), (69, 64, 69, 73, 71), (71, 66, 71, 74, 73), None,
    (69, 66, 69, 74, 76), (76, 73, 76, 76, 73), None, None,
)
MELODY_EXTRA = {3: ((0, 2, 74), (2, 1, 71), (3, 1, 67)),
                6: ((0, 1, 74), (1, 1, 71), (2, 1, 67), (3, 1, 71)),
                7: ((0, 3, 69),)}


def frequency(note: int) -> float:
    return 440.0 * 2 ** ((note - 69) / 12)


def wavetable(harmonics: tuple[float, ...]) -> list[float]:
    values = [sum(amp * math.sin(2 * math.pi * (k + 1) * i / TABLE_SIZE) for k, amp in enumerate(harmonics))
              for i in range(TABLE_SIZE)]
    peak = max(abs(v) for v in values)
    return [v / peak for v in values]


PAD = wavetable((1.0, 0.3, 0.12, 0.05))
HARP = wavetable((1.0, 0.45, 0.2, 0.0, 0.08))
BASS = wavetable((1.0, 0.5, 0.2, 0.1))
FLUTE = wavetable((1.0, 0.08, 0.12, 0.02))


def add_note(buffer: array, start: float, seconds: float, freq: float, table: list[float], amp: float,
             attack: float, release: float, decay: float = 0.0, vibrato: float = 0.0) -> None:
    """Suma una nota a la mezcla; decay > 0 da un ataque pulsado (arpa, bajo) que se apaga."""
    begin = int(start * RATE)
    count = min(int((seconds + release) * RATE), len(buffer) - begin)
    step = freq * TABLE_SIZE / RATE
    attack_n, hold_n, release_n = max(1, int(attack * RATE)), int(seconds * RATE), max(1, int(release * RATE))
    fall = math.exp(-1 / (decay * RATE)) if decay else 1.0
    wobble = 2 * math.pi * 5.2 / RATE
    level, phase = 1.0, 0.0
    for i in range(count):
        envelope = i / attack_n if i < attack_n else 1.0
        if i >= hold_n:
            envelope *= max(0.0, 1 - (i - hold_n) / release_n)
        buffer[begin + i] += amp * envelope * level * table[int(phase) % TABLE_SIZE]
        # El vibrato entra poco a poco, como en un instrumento de viento.
        phase += step * (1 + vibrato * min(1.0, i / RATE / 0.4) * math.sin(wobble * i)) if vibrato else step
        level *= fall


def add_hit(buffer: array, start: float, amp: float, kind: str, noise: random.Random) -> None:
    """Percusión: bombo (tono que cae), palmada (ruido con cuerpo) o shaker (ruido agudo y corto)."""
    begin = int(start * RATE)
    length = {"kick": 0.32, "clap": 0.22, "shaker": 0.06}[kind]
    phase, previous = 0.0, 0.0
    for i in range(min(int(length * RATE), len(buffer) - begin)):
        t = i / RATE
        white = noise.random() * 2 - 1
        if kind == "kick":
            phase += 2 * math.pi * (50 + 90 * math.exp(-t / 0.03)) / RATE
            value = math.sin(phase) * math.exp(-t / 0.11)
        elif kind == "clap":
            phase += 2 * math.pi * 190 / RATE
            value = (white * 0.8 + math.sin(phase) * 0.3) * math.exp(-t / 0.05)
        else:
            value = (white - previous) * 0.5 * math.exp(-t / 0.015)  # derivada: quita graves
            previous = white
        buffer[begin + i] += amp * value


def base_loop() -> array:
    seconds = len(PROGRESSION) * BAR
    buffer = array("f", bytes(4 * int(seconds * RATE)))
    noise = random.Random(7)
    for bar, chord in enumerate(PROGRESSION):
        start = bar * BAR
        for note in chord[1:]:
            for detune in (0.997, 1.003):
                add_note(buffer, start, BAR, frequency(note) * detune, PAD, 0.022, attack=0.25, release=0.6)
        for eighth in range(8):
            at = start + eighth * BEAT / 2
            add_note(buffer, at, BEAT * 0.4, frequency(chord[0] - 12 + BASS_PATTERN[eighth]), BASS, 0.17,
                     attack=0.005, release=0.08, decay=0.18)
            add_note(buffer, at, 0.6, frequency(chord[ARPEGGIO[eighth]] + 12), HARP, 0.06,
                     attack=0.003, release=0.25, decay=0.22)
            add_hit(buffer, at, 0.05 if eighth % 2 else 0.08, "shaker", noise)
        for beat, kind, amp in ((0, "kick", 0.5), (1, "clap", 0.22), (1.5, "kick", 0.25), (2, "kick", 0.45),
                                (3, "clap", 0.24)):
            add_hit(buffer, start + beat * BEAT, amp, kind, noise)
        # La melodía suena en la primera vuelta; la segunda deja respirar.
        if bar < 8:
            notes = MELODY_NOTES[bar]
            phrase = (tuple((beat, length, note) for (beat, length), note in zip(MOTIF, notes))
                      if notes else MELODY_EXTRA[bar])
            for beat, length, note in phrase:
                add_note(buffer, start + beat * BEAT, length * BEAT * 0.92, frequency(note), FLUTE, 0.11,
                         attack=0.03, release=0.12, vibrato=0.006)
    return buffer


def gallery_loop() -> array:
    """Un compás de refuerzo para la galería: shaker en semicorcheas y bombo a contratiempo."""
    buffer = array("f", bytes(4 * int(BAR * RATE)))
    noise = random.Random(11)
    for sixteenth in range(16):
        add_hit(buffer, sixteenth * BEAT / 4, 0.09 if sixteenth % 4 == 2 else 0.05, "shaker", noise)
    for beat in (0.75, 2.75):
        add_hit(buffer, beat * BEAT, 0.3, "kick", noise)
    return buffer


def write_wav(buffer: array, target: Path, peak_level: float) -> None:
    peak = max(1e-9, max(abs(v) for v in buffer))
    samples = array("h", (int(v / peak * peak_level * 32767) for v in buffer))
    with wave.open(str(target), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(RATE)
        output.writeframes(samples.tobytes())


def make_music(folder: Path) -> tuple[Path, Path]:
    base, extra = folder / "musica_base.wav", folder / "musica_galeria.wav"
    write_wav(base_loop(), base, 0.85)
    write_wav(gallery_loop(), extra, 0.5)
    return base, extra
