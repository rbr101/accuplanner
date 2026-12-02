"""Charging on solar surplus: integrating regulator on the grid meter.

Works like the Node-RED flow 'Solar over prod (AVG)':
  - every 3 s: error = export - import (W), only while the PV produces;
  - every 15 s: step = 0.6 x average error, limited to +400 / -1000 W;
    target = target + step, limited to 0 .. max; output 0 below 200 W, otherwise
    rounded to 10 W.
"""
from __future__ import annotations

from dataclasses import dataclass, field

SAMPLE_INTERVAL_S = 3
CONTROL_INTERVAL_S = 15
GAIN = 0.6
MAX_STEP_UP = 400
MAX_STEP_DOWN = 1000
ROUND_STEP = 10
MIN_CHANGE_W = 50  # smaller changes are not sent to the battery


@dataclass
class SurplusRegulator:
    """Integrating regulator: the charge power follows the solar surplus."""

    min_out: float = 200
    max_out: float = 3500
    target: float = 0.0
    samples: list[float] = field(default_factory=list)
    last_error: float | None = None
    last_step: float = 0.0

    def add_sample(self, error_w: float) -> None:
        """Error in W: positive = export (surplus)."""
        self.samples.append(error_w)

    def step(self) -> int:
        """One control step (every 15 s). Returns the desired charge power in W."""
        if not self.samples:
            self.target = 0.0
            self.last_error = None
            self.last_step = 0.0
            return 0
        avg = sum(self.samples) / len(self.samples)
        self.samples.clear()
        step = max(-MAX_STEP_DOWN, min(MAX_STEP_UP, round(avg * GAIN)))
        self.target = max(0.0, min(self.max_out, self.target + step))
        self.last_error = avg
        self.last_step = step
        return self.output

    @property
    def output(self) -> int:
        if self.target < self.min_out:
            return 0
        return int(round(self.target / ROUND_STEP) * ROUND_STEP)

    def reset(self) -> None:
        self.target = 0.0
        self.samples.clear()


# ---------------------------------------------------------------- discharging
DIS_SAMPLE_INTERVAL_S = 3
DIS_CONTROL_INTERVAL_S = 20  # speed 4 (default, = Node-RED)
DIS_GAIN = 0.25
# reaction speed 1..10 -> (control interval s, gain). The interval is also the averaging
# window: a peak shorter than the interval is averaged away, a longer one is followed.
DIS_SPEEDS: dict[int, tuple[int, float]] = {
    1: (60, 0.15),
    2: (45, 0.2),
    3: (30, 0.25),
    4: (20, 0.25),
    5: (15, 0.3),
    6: (12, 0.35),
    7: (10, 0.4),
    8: (8, 0.5),
    9: (6, 0.6),
    10: (5, 0.7),
}


def discharge_speed(value) -> tuple[int, float]:
    """(control interval s, gain) for a reaction speed 1..10."""
    try:
        speed = int(round(float(value)))
    except (TypeError, ValueError):
        speed = 4
    return DIS_SPEEDS[max(1, min(10, speed))]
DIS_ROUND_STEP = 50
DIS_MIN_CHANGE_W = 100
DIS_STUCK_CYCLES = 5


@dataclass
class DischargeRegulator:
    """The discharge power follows the grid import (import towards 0), like the Node-RED flow
    'Calculate Battery discharge power':
      - every 3 s: error = import - export (W);
      - every 20 s: target += 0.25 x average error, limited to 0 .. max;
        5 cycles against a limit -> target reset to the current battery setting;
        output 0 below the minimum (100 W), otherwise rounded to 50 W.
    """

    min_out: float = 100
    max_out: float = 3500
    target: float = 0.0
    samples: list[float] = field(default_factory=list)
    clamped_streak: int = 0
    last_error: float | None = None
    gain: float = DIS_GAIN

    def add_sample(self, error_w: float) -> None:
        """Error in W: positive = import from the grid (the battery must deliver more)."""
        self.samples.append(error_w)

    def step(self, current_setting: float | None = None) -> int | None:
        """One control step (every 20 s). None = no measurements (change nothing)."""
        if not self.samples:
            return None
        avg = sum(self.samples) / len(self.samples)
        self.samples.clear()
        self.last_error = avg
        value = self.target + round(avg * self.gain)
        clamped = value < 0 or value > self.max_out
        value = max(0.0, min(self.max_out, value))
        if clamped:
            self.clamped_streak += 1
            if self.clamped_streak >= DIS_STUCK_CYCLES and current_setting is not None:
                value = max(0.0, min(self.max_out, current_setting))
                self.clamped_streak = 0
        else:
            self.clamped_streak = 0
        self.target = value
        return self.output

    @property
    def output(self) -> int:
        if self.target < self.min_out:
            return 0
        return int(round(self.target / DIS_ROUND_STEP) * DIS_ROUND_STEP)

    def reset(self) -> None:
        self.target = 0.0
        self.samples.clear()
        self.clamped_streak = 0
