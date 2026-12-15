#!/usr/bin/env python3
"""Generates alarm and cooled-down WAV audio files for Mac Heat Alarm."""

import math
import os
import struct
import wave

SAMPLE_RATE = 44100


def write_wav(path: str, samples: list[float]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        frames = bytearray()
        for s in samples:
            clamped = max(-1.0, min(1.0, s))
            frames.extend(struct.pack("<h", int(clamped * 32767)))
        wf.writeframes(bytes(frames))


def generate_heat_alarm(path: str) -> None:
    """Urgent dual-tone pulsed thermal alarm (~3.4 seconds)."""
    samples: list[float] = []

    def add_tone(freq1: float, freq2: float, duration: float, amp: float = 0.78) -> None:
        n = int(SAMPLE_RATE * duration)
        fade = int(SAMPLE_RATE * 0.008)
        for i in range(n):
            t = i / SAMPLE_RATE
            # Crisp alarm timbre: fundamental + 2nd + 3rd harmonic
            val = (
                0.60 * math.sin(2 * math.pi * freq1 * t)
                + 0.25 * math.sin(2 * math.pi * freq2 * t)
                + 0.15 * math.sin(2 * math.pi * (freq1 * 2.0) * t)
            )
            env = 1.0
            if i < fade:
                env = i / fade
            elif i > n - fade:
                env = (n - i) / fade
            samples.append(val * amp * env)

    def add_silence(duration: float) -> None:
        samples.extend([0.0] * int(SAMPLE_RATE * duration))

    # 3 urgent cycles: high-low-high rapid alarm pattern
    for _ in range(3):
        add_tone(1046.5, 1396.9, 0.18)  # C6 + F6 sharp urgent pulse
        add_silence(0.06)
        add_tone(880.0, 1174.7, 0.18)   # A5 + D6 alternating siren drop
        add_silence(0.06)
        add_tone(1046.5, 1396.9, 0.26)  # Longer high emphasis pulse
        add_silence(0.32)

    write_wav(path, samples)


def generate_cooled_down(path: str) -> None:
    """Gentle 3-note ascending chime when laptop returns to normal temperature."""
    samples: list[float] = []
    notes = [523.25, 659.25, 783.99]  # C5, E5, G5
    dur = 0.22
    for idx, freq in enumerate(notes):
        note_dur = dur if idx < 2 else 0.45
        n = int(SAMPLE_RATE * note_dur)
        for i in range(n):
            t = i / SAMPLE_RATE
            env = math.exp(-3.5 * t) * min(1.0, i / (SAMPLE_RATE * 0.01))
            val = (
                0.75 * math.sin(2 * math.pi * freq * t)
                + 0.25 * math.sin(2 * math.pi * (freq * 2) * t)
            )
            samples.append(val * 0.55 * env)
    write_wav(path, samples)


if __name__ == "__main__":
    base = os.path.dirname(os.path.abspath(__file__))
    sounds_dir = os.path.join(base, "sounds")
    alarm_path = os.path.join(sounds_dir, "heat_alarm.wav")
    cool_path = os.path.join(sounds_dir, "cooled_down.wav")
    generate_heat_alarm(alarm_path)
    generate_cooled_down(cool_path)
    print(f"Generated: {alarm_path}")
    print(f"Generated: {cool_path}")
