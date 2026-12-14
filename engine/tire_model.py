"""
F1 Tire Degradation Model

Physics-inspired tyre model:

* **Linear wear phase** - each lap on a set costs a roughly constant amount
  of time (compound, temperature and abrasiveness dependent).
* **Cliff phase** - once a set passes its cliff lap, losses grow
  quadratically, which is what forces a stop in practice.
* **Fuel** is handled with one shared constant (``FUEL_EFFECT_S_PER_KG``) so
  every module in the engine agrees on the weight penalty.

All lap-time functions accept scalars or numpy arrays, which lets the Monte
Carlo simulator evaluate thousands of races in one vectorised pass.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Dict, List, Tuple, Union

import numpy as np

ArrayLike = Union[int, float, np.ndarray]

# Shared physical constants (used by every engine module)
FUEL_EFFECT_S_PER_KG = 0.03  # seconds of lap time per kg of fuel
START_FUEL_KG = 110.0
FUEL_PER_LAP_KG = 1.7


class TireCompound(Enum):
    """F1 tire compounds."""
    SOFT = "SOFT"
    MEDIUM = "MEDIUM"
    HARD = "HARD"
    INTERMEDIATE = "INTERMEDIATE"
    WET = "WET"

    @property
    def is_dry(self) -> bool:
        return self in (TireCompound.SOFT, TireCompound.MEDIUM, TireCompound.HARD)

    @property
    def short(self) -> str:
        return self.value[0]


COMPOUND_COLORS = {
    TireCompound.SOFT: "#FF3B3B",
    TireCompound.MEDIUM: "#FFD12E",
    TireCompound.HARD: "#EDEDED",
    TireCompound.INTERMEDIATE: "#3DDC84",
    TireCompound.WET: "#3B82F6",
}


@dataclass
class TireState:
    """Current state of a tire set."""
    compound: TireCompound
    age_laps: int
    degradation_level: float  # 0.0 (new) .. 1.0 (at/after the cliff)
    temperature: float
    pressure: float


class TireDegradationModel:
    """
    Compound-aware tyre model with a linear wear phase and a cliff.

    Lap time = base + compound pace + fuel + wear(age) + cliff(age) + traffic
    """

    # Seconds lost per lap of tyre age in the linear phase (at 30C, abrasiveness 1.0)
    WEAR_S_PER_LAP = {
        TireCompound.SOFT: 0.085,
        TireCompound.MEDIUM: 0.055,
        TireCompound.HARD: 0.035,
        TireCompound.INTERMEDIATE: 0.07,
        TireCompound.WET: 0.05,
    }

    # Lap at which the set falls off the cliff (at reference conditions)
    CLIFF_LAP = {
        TireCompound.SOFT: 18,
        TireCompound.MEDIUM: 30,
        TireCompound.HARD: 42,
        TireCompound.INTERMEDIATE: 26,
        TireCompound.WET: 32,
    }

    # Quadratic penalty coefficient past the cliff (s / lap^2)
    CLIFF_SEVERITY = 0.06

    # Pace offset of a new set relative to the base lap (dry conditions)
    COMPOUND_PACE = {
        TireCompound.SOFT: -0.75,
        TireCompound.MEDIUM: -0.35,
        TireCompound.HARD: 0.0,
        TireCompound.INTERMEDIATE: 2.5,
        TireCompound.WET: 5.0,
    }

    # Kept for backwards compatibility with older callers
    BASE_DEGRADATION_RATES = WEAR_S_PER_LAP

    def __init__(
        self,
        track_temp: float = 30.0,
        track_abrasiveness: float = 1.0,
        base_lap_time: float = 90.0,
    ):
        self.track_temp = track_temp
        self.track_abrasiveness = track_abrasiveness
        self.base_lap_time = base_lap_time

    # ------------------------------------------------------------------ factors
    @property
    def stress_factor(self) -> float:
        """Multiplier on wear from temperature and surface (1.0 = reference)."""
        if self.track_temp > 30.0:
            temp = 1.0 + 0.025 * (self.track_temp - 30.0)
        else:
            temp = 1.0 + 0.008 * (30.0 - self.track_temp)  # graining when cold
        return temp * self.track_abrasiveness

    def wear_rate(self, compound: TireCompound) -> float:
        return self.WEAR_S_PER_LAP[compound] * self.stress_factor

    def cliff_lap(self, compound: TireCompound) -> float:
        return self.CLIFF_LAP[compound] / self.stress_factor

    # --------------------------------------------------------------- core model
    def tyre_time_loss(self, compound: TireCompound, age: ArrayLike, fuel_load: ArrayLike = 0.0) -> ArrayLike:
        """Seconds lost to tyre wear at a given tyre age (vectorised)."""
        age = np.asarray(age, dtype=float)
        # Heavier car works the tyres harder (up to +10% wear when full)
        fuel_mult = 1.0 + 0.10 * np.asarray(fuel_load, dtype=float) / START_FUEL_KG
        linear = self.wear_rate(compound) * age * fuel_mult
        past_cliff = np.maximum(0.0, age - self.cliff_lap(compound))
        out = linear + self.CLIFF_SEVERITY * past_cliff ** 2
        return out if out.ndim else float(out)

    def calculate_degradation(self, compound: TireCompound, lap_number: int, fuel_load: float = 100.0) -> float:
        """
        Normalised degradation level: 0.0 = new, 1.0 = at the cliff.

        Raises:
            ValueError: if lap_number is negative.
        """
        if np.any(np.asarray(lap_number) < 0):
            raise ValueError(f"Lap number must be non-negative, got {lap_number}")
        fuel_mult = 1.0 + 0.10 * fuel_load / START_FUEL_KG
        level = np.clip(np.asarray(lap_number, dtype=float) * fuel_mult / self.cliff_lap(compound), 0.0, 1.0)
        return level if level.ndim else float(level)

    def predict_lap_time(
        self,
        compound: TireCompound,
        lap_number: ArrayLike,
        fuel_load: ArrayLike = 100.0,
        traffic_delta: ArrayLike = 0.0,
    ) -> ArrayLike:
        """Predict lap time (seconds) for a tyre age / fuel load. Vectorised."""
        return (
            self.base_lap_time
            + self.COMPOUND_PACE[compound]
            + FUEL_EFFECT_S_PER_KG * np.asarray(fuel_load, dtype=float)
            + self.tyre_time_loss(compound, lap_number, fuel_load)
            + traffic_delta
        )

    # ------------------------------------------------------------------ helpers
    def generate_stint_profile(
        self,
        compound: TireCompound,
        stint_length: int,
        initial_fuel: float = START_FUEL_KG,
        fuel_per_lap: float = FUEL_PER_LAP_KG,
    ) -> List[Dict[str, float]]:
        """Lap-by-lap predictions for a stint."""
        profile = []
        for lap in range(1, stint_length + 1):
            fuel = max(0.0, initial_fuel - (lap - 1) * fuel_per_lap)
            lap_time = self.predict_lap_time(compound, lap, fuel)
            profile.append({
                "lap": lap,
                "compound": compound.value,
                "fuel_load": fuel,
                "degradation": self.calculate_degradation(compound, lap, fuel),
                "lap_time": lap_time,
                "delta_to_new": self.tyre_time_loss(compound, lap, fuel),
            })
        return profile

    def optimal_pit_window(self, compound: TireCompound, max_stint_length: int = 60) -> Tuple[int, int]:
        """(earliest, latest) sensible stop laps: 65% of cliff .. the cliff."""
        cliff = self.cliff_lap(compound)
        earliest = max(1, int(round(cliff * 0.65)))
        latest = max(earliest, min(max_stint_length, int(round(cliff))))
        return earliest, latest


if __name__ == "__main__":
    model = TireDegradationModel(track_temp=32.0, track_abrasiveness=1.1, base_lap_time=90.0)
    for c in (TireCompound.SOFT, TireCompound.MEDIUM, TireCompound.HARD):
        prof = model.generate_stint_profile(c, 35)
        print(c.value, [round(p["lap_time"], 2) for p in prof[::5]], "window", model.optimal_pit_window(c))
