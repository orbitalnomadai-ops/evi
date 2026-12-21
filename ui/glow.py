"""The floating bar's light: what to draw for a state, a sound level and a time.

No window code here, so both toolkits draw exactly the same thing and it can be tested.
"""
import math
from dataclasses import dataclass

# state -> (colour, pulses per second, brightness). Grey waits, blue listens, purple thinks,
# green speaks, amber means offline (the colours from the mockup the owner approved).
STATES = {
    "idle": ("#878787", 0.25, 0.15),
    "listening": ("#378ADD", 1.6, 0.35),
    "thinking": ("#7F77DD", 0.7, 0.30),
    "speaking": ("#1D9E75", 1.2, 0.35),
    "offline": ("#BA7517", 0.5, 0.30),
}
RINGS = 6           # soft edge: several see-through circles, biggest faintest


@dataclass(frozen=True)
class Ring:
    radius: float   # 0..1 of the light's half-size
    alpha: float    # 0..1


def rgb(colour: str) -> tuple[int, int, int]:
    return tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))


def rings(state: str, level: float, seconds: float) -> tuple[str, list[Ring]]:
    """level: 0..1, how loud the microphone (listening) or EVI's voice (speaking) is."""
    colour, speed, bright = STATES.get(state, STATES["idle"])
    wave = 0.5 + 0.5 * math.sin(seconds * speed * 2 * math.pi)
    sound = max(0.0, min(1.0, level)) if state in ("listening", "speaking") else 0.0
    grow = 0.15 * wave + 0.35 * sound
    out = [Ring(0.30, 1.0)]                                   # the solid centre
    for i in range(1, RINGS + 1):
        share = i / RINGS
        out.append(Ring(min(1.0, 0.30 + share * (0.40 + grow)),
                        bright * (1.0 - share) * (0.7 + 0.6 * sound)))
    return colour, out
