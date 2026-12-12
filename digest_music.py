"""Música sintética para el vídeo del boletín, solo con la biblioteca estándar.

Parte del jingle «boardgame news» que eligió el usuario (124 pulsaciones,
do mayor, C-Am-F-G): bajo sintético sincopado, acordes cortos de sierra a
contratiempo, melodía de caja de música y batería pop (bombo en 1 y 3, caja y
palmada en 2 y 4, charles en corcheas). El original dura 4 compases; aquí se
alarga a 16 con variaciones para que el bucle no canse:

- A (compases 1-4): la melodía original;
- A' (5-8): una respuesta más aguda;
- puente (9-12): sin melodía, arpegio de caja de música;
- A (13-16): la melodía original, con redoble al final para volver a empezar.

Genera dos bucles WAV mono que ffmpeg repite y mezcla: la base y un refuerzo de
charles (semicorcheas y abiertos a contratiempo) que entra con la galería.
Se sintetiza con tablas de onda, así que cada bucle se calcula en pocos segundos.
"""

from __future__ import annotations

import math
import random
import wave
from array import array
from pathlib import Path

RATE = 22050
TEMPO = 124
BEAT = 60 / TEMPO
BAR = 4 * BEAT
TABLE_SIZE = 4096

# Un acorde por compás: raíz del bajo y notas de los acordes cortos.
CHORDS = (
    (36, (60, 64, 67)),  # C
    (33, (57, 60, 64)),  # Am
    (41, (53, 57, 60)),  # F
    (43, (55, 59, 62)),  # G
)
SECTIONS = ("A", "B", "puente", "A")
STABS = (0, 1.5, 2.5, 3.5)  # pulsos de los acordes cortos
# Bajo por compás: (pulso, duración en pulsos, salto en semitonos, intensidad).
BASS_LINE = ((0, 0.75, 0, 1.0), (1.5, 0.5, 0, 1.0), (2, 0.75, 0, 1.0), (3, 0.35, 12, 0.77), (3.5, 0.4, 0, 1.0))
# Melodías, compás a compás: (pulso, duración en pulsos, nota).
MELODY_A = (
    ((0, 0.45, 76), (0.75, 0.35, 79), (1.5, 0.55, 84), (2.5, 0.35, 83), (3, 0.65, 79)),
    ((0, 0.35, 76), (0.5, 0.35, 79), (1, 0.5, 81), (2, 0.35, 79), (2.5, 0.75, 76)),
    ((0, 0.35, 77), (0.5, 0.35, 81), (1, 0.5, 84), (2, 0.35, 81), (2.5, 0.75, 79)),
    ((0, 0.35, 74), (0.5, 0.35, 79), (1, 0.5, 83), (2, 0.35, 86), (2.5, 0.9, 84)),
)
MELODY_B = (
    ((0, 0.45, 79), (0.75, 0.35, 84), (1.5, 0.55, 88), (2.5, 0.35, 86), (3, 0.65, 84)),
    ((0, 0.35, 84), (0.5, 0.35, 81), (1, 0.5, 76), (2, 0.35, 79), (2.5, 0.75, 81)),
    ((0, 0.35, 81), (0.5, 0.35, 84), (1, 0.5, 89), (2, 0.35, 88), (2.5, 0.75, 84)),
    ((0, 0.5, 83), (0.75, 0.35, 86), (1.5, 0.5, 83), (2, 0.35, 79), (2.5, 1.2, 79)),
)
ARPEGGIO = (0, 1, 2, 1, 0, 1, 2, 1)  # puente: notas del acorde en corcheas, dos octavas arriba


def frequency(note: int) -> float:
    return 440.0 * 2 ** ((note - 69) / 12)


def wavetable(harmonics: tuple[float, ...]) -> list[float]:
    values = [sum(amp * math.sin(2 * math.pi * (k + 1) * i / TABLE_SIZE) for k, amp in enumerate(harmonics))
              for i in range(TABLE_SIZE)]
    peak = max(abs(v) for v in values)
    return [v / peak for v in values]


# Armónicos limitados para no pasar de la frecuencia de Nyquist (11 kHz) en las notas agudas.
SAW = wavetable(tuple(1 / k for k in range(1, 15)))
BASS = wavetable((1.0, 0.7, 0.45, 0.3, 0.2, 0.12, 0.08))
BELL = wavetable((1.0, 0.15, 0.0, 0.35))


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


HIT_LENGTH = {"kick": 0.3, "snare": 0.2, "clap": 0.18, "hat": 0.05, "openhat": 0.2}


def add_hit(buffer: array, start: float, amp: float, kind: str, noise: random.Random) -> None:
    """Percusión sintética: bombo, caja, palmada y charles cerrado o abierto."""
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
            value = (white - previous) * 0.5 * math.exp(-t / (0.012 if kind == "hat" else 0.07))
        previous = white
        buffer[begin + i] += amp * value


def base_loop() -> array:
    bars = len(SECTIONS) * len(CHORDS)
    buffer = array("f", bytes(4 * int(bars * BAR * RATE)))
    noise = random.Random(7)
    for bar in range(bars):
        start, section = bar * BAR, SECTIONS[bar // len(CHORDS)]
        root, chord = CHORDS[bar % len(CHORDS)]
        for beat, length, jump, level in BASS_LINE:
            add_note(buffer, start + beat * BEAT, length * BEAT, frequency(root + jump), BASS, 0.2 * level,
                     attack=0.004, release=0.05, decay=0.3)
        for beat in STABS:
            for note in chord:
                for detune in (0.996, 1.004):
                    add_note(buffer, start + beat * BEAT, 0.28 * BEAT, frequency(note) * detune, SAW, 0.028,
                             attack=0.004, release=0.06, decay=0.12)
        if section == "puente":
            for eighth, index in enumerate(ARPEGGIO):
                add_note(buffer, start + eighth * BEAT / 2, 0.3, frequency(chord[index] + 24), BELL, 0.07,
                         attack=0.002, release=0.3, decay=0.25)
        else:
            melody = MELODY_B if section == "B" else MELODY_A
            for beat, length, note in melody[bar % len(CHORDS)]:
                add_note(buffer, start + beat * BEAT, length * BEAT, frequency(note), BELL, 0.13,
                         attack=0.002, release=0.25, decay=0.35)
        # Batería: charles en corcheas, bombo en 1 y 3, caja y palmada en 2 y 4.
        for eighth in range(8):
            add_hit(buffer, start + eighth * BEAT / 2, 0.11 if eighth % 2 == 0 else 0.08, "hat", noise)
        for beat in (0, 2):
            add_hit(buffer, start + beat * BEAT, 0.55, "kick", noise)
        if bar % 2:
            add_hit(buffer, start + 3.5 * BEAT, 0.38, "kick", noise)
        last = bar == bars - 1
        for beat in (1, 3) if not last else (1,):
            add_hit(buffer, start + beat * BEAT, 0.3, "snare", noise)
            add_hit(buffer, start + beat * BEAT, 0.2, "clap", noise)
        if last:
            # Redoble de caja en semicorcheas, de menos a más, para volver al principio.
            for step in range(4):
                add_hit(buffer, start + (3 + step / 4) * BEAT, 0.16 + 0.06 * step, "snare", noise)
    return buffer


def gallery_loop() -> array:
    """Un compás de refuerzo para la galería: charles en semicorcheas y abierto a contratiempo."""
    buffer = array("f", bytes(4 * int(BAR * RATE)))
    noise = random.Random(11)
    for sixteenth in range(16):
        add_hit(buffer, sixteenth * BEAT / 4, 0.09 if sixteenth % 2 else 0.05, "hat", noise)
    for beat in (0.5, 1.5, 2.5, 3.5):
        add_hit(buffer, beat * BEAT, 0.12, "openhat", noise)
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
