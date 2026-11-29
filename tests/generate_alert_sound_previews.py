import math
import random
import struct
import wave
from pathlib import Path

RATE = 44100
CHARGE = 1.5
POP = 0.38
TAU = math.tau
OUT = Path("assets/alert-previews")
OUT.mkdir(parents=True, exist_ok=True)


def fade_charge(t):
    fade_in = min(1.0, t / 0.07)
    fade_out = min(1.0, (CHARGE - t) / 0.035)
    return max(0.0, fade_in) * max(0.0, fade_out)


def soft_pop(t):
    x = t - CHARGE
    phase = TAU * (150 * x + 26 * (1 - math.exp(-15 * x)))
    attack = min(1.0, x / 0.008)
    body = math.sin(phase) * math.exp(-9 * x)
    sparkle = 0.25 * math.sin(TAU * 880 * x) * math.exp(-22 * x)
    return 0.85 * attack * (body + sparkle)


def version_a(t):
    if t >= CHARGE:
        return soft_pop(t)
    u = t / CHARGE
    phase = TAU * (105 * t + 75 * t * t)
    tremolo = 0.68 + 0.32 * (0.5 + 0.5 * math.sin(TAU * (6 * t + 2 * t * t)))
    tone = math.sin(phase) + 0.22 * math.sin(2.01 * phase) + 0.08 * math.sin(3 * phase)
    return tone * tremolo * fade_charge(t) * (0.20 + 0.65 * u)


def version_b(t):
    if t >= CHARGE:
        x = t - CHARGE
        result = 0.0
        for start, frequency in ((0.0, 660), (0.055, 990), (0.11, 1320)):
            if x >= start:
                local = x - start
                attack = min(1.0, local / 0.003)
                result += 0.34 * attack * math.tanh(1.5 * math.sin(TAU * frequency * local)) * math.exp(-24 * local)
        phase = TAU * (105 * x + 12 * (1 - math.exp(-18 * x)))
        result += 0.40 * math.sin(phase) * math.exp(-12 * x)
        return result
    u = t / CHARGE
    step_duration = 0.125
    step = int(t / step_duration)
    local = t - step * step_duration
    notes = (330, 392, 440, 494, 587, 659, 784, 880, 988, 1175, 1318, 1568)
    frequency = notes[min(step, len(notes) - 1)]
    note_env = min(1.0, local / 0.006) * min(1.0, (step_duration - local) / 0.018)
    tone = math.tanh(1.4 * math.sin(TAU * frequency * local) + 0.25 * math.sin(TAU * 2 * frequency * local))
    pulse = note_env * math.exp(-4.5 * local)
    bass_phase = TAU * (82 * t + 22 * t * t)
    bass = 0.16 * math.sin(bass_phase) * (0.5 + 0.5 * math.sin(TAU * 8 * t) ** 2)
    return (tone * pulse + bass) * fade_charge(t) * (0.28 + 0.55 * u)


def version_c_factory():
    rng = random.Random(20261121)
    noise = 0.0

    def sample(t):
        nonlocal noise
        noise = 0.965 * noise + 0.035 * rng.uniform(-1.0, 1.0)
        if t >= CHARGE:
            x = t - CHARGE
            phase = TAU * (70 * x + 10.55 * (1 - math.exp(-18 * x)))
            attack = min(1.0, x / 0.006)
            body = (math.sin(phase) + 0.26 * math.sin(2 * phase)) * math.exp(-8.5 * x)
            return 0.95 * attack * body + 0.12 * noise * math.exp(-20 * x)
        u = t / CHARGE
        phase = TAU * (55 * t + 35 * t * t)
        tremolo = 0.55 + 0.45 * (0.5 + 0.5 * math.sin(TAU * (8 * t + 2.5 * t * t))) ** 2
        tone = math.sin(phase) + 0.34 * math.sin(0.5 * phase) + 0.12 * math.sin(2 * phase)
        return (tone * tremolo + 0.32 * noise) * fade_charge(t) * (0.22 + 0.65 * u)

    return sample


def write_wav(name, synth):
    count = round((CHARGE + POP) * RATE)
    samples = [synth(i / RATE) for i in range(count)]
    peak = max(abs(value) for value in samples) or 1.0
    scale = 0.82 / peak
    pcm = b"".join(struct.pack("<h", round(max(-1.0, min(1.0, value * scale)) * 32767)) for value in samples)
    path = OUT / name
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(RATE)
        output.writeframes(pcm)
    print(f"{path}: {CHARGE + POP:.2f}s, peak={peak:.3f}, bytes={path.stat().st_size}")


write_wav("A-soft-glow.wav", version_a)
write_wav("B-pixel-pulse.wav", version_b)
write_wav("C-deep-elastic.wav", version_c_factory())
