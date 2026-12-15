"""Small stateful evolutionary search for the SIL charging demo."""
from dataclasses import dataclass
import math
import random


@dataclass(frozen=True)
class OptimizationResult:
    target_current_a: float
    predicted_temperature_c: float
    fitness_history: tuple[float, ...]


class ChargingOptimizer:
    def __init__(self, population_size=24, generations=10, seed=7):
        if population_size < 5:
            raise ValueError("population_size must be at least 5")
        if generations < 1:
            raise ValueError("generations must be positive")
        self.population_size = population_size
        self.generations = generations
        self.rng = random.Random(seed)
        self.population = []

    @staticmethod
    def predicted_temperature(current_a, temperature_c):
        heat = current_a ** 2 * 0.05
        cooling = max(0.0, temperature_c - 25.0) * 0.02
        return temperature_c + heat - cooling

    def _fitness(self, current_a, temperature_c, derate_temp_c, current_limit_a):
        if not math.isfinite(current_a) or not 0 <= current_a <= current_limit_a:
            return -math.inf
        predicted = self.predicted_temperature(current_a, temperature_c)
        if predicted >= derate_temp_c:
            return -math.inf
        return current_a

    def optimize(self, temperature_c, derate_temp_c, max_temp_c, current_limit_a):
        values = (temperature_c, derate_temp_c, max_temp_c, current_limit_a)
        if not all(math.isfinite(value) for value in values):
            raise ValueError("optimizer inputs must be finite")
        if derate_temp_c >= max_temp_c or current_limit_a < 0:
            raise ValueError("invalid thermal thresholds or current limit")

        if temperature_c >= max_temp_c or current_limit_a == 0:
            return OptimizationResult(0.0, temperature_c, (0.0,))
        if temperature_c >= derate_temp_c:
            target = min(2.0, current_limit_a)
            predicted = self.predicted_temperature(target, temperature_c)
            if predicted >= max_temp_c:
                target = 0.0
                predicted = temperature_c
            return OptimizationResult(target, predicted, (target,))

        if not self.population:
            cap = current_limit_a
            seeds = [0.0, cap, cap * 0.25, cap * 0.5, cap * 0.75]
            self.population = seeds + [
                self.rng.uniform(0.0, cap)
                for _ in range(self.population_size - len(seeds))
            ]
        else:
            self.population = [
                min(max(candidate, 0.0), current_limit_a)
                for candidate in self.population
            ]
        if 0.0 not in self.population:
            self.population[-1] = 0.0

        history = []
        elite_count = max(2, self.population_size // 8)
        for _ in range(self.generations):
            ranked = sorted(
                self.population,
                key=lambda candidate: self._fitness(
                    candidate, temperature_c, derate_temp_c, current_limit_a
                ),
                reverse=True,
            )
            history.append(
                self._fitness(
                    ranked[0], temperature_c, derate_temp_c, current_limit_a
                )
            )
            elites = ranked[:elite_count]
            parent_pool = ranked[: max(elite_count, self.population_size // 2)]
            next_population = list(elites)
            while len(next_population) < self.population_size:
                parent = self.rng.choice(parent_pool)
                mutation = self.rng.gauss(0.0, max(current_limit_a * 0.12, 0.05))
                child = min(max(parent + mutation, 0.0), current_limit_a)
                next_population.append(child)
            if 0.0 not in next_population:
                next_population[-1] = 0.0
            self.population = next_population

        best = max(
            self.population,
            key=lambda candidate: self._fitness(
                candidate, temperature_c, derate_temp_c, current_limit_a
            ),
        )
        # Include the final generation in the progress trace.
        history.append(
            self._fitness(best, temperature_c, derate_temp_c, current_limit_a)
        )
        target = round(best, 2)
        while (
            target > 0
            and self.predicted_temperature(target, temperature_c) >= derate_temp_c
        ):
            target = round(max(0.0, target - 0.01), 2)
        return OptimizationResult(
            target_current_a=target,
            predicted_temperature_c=self.predicted_temperature(
                target, temperature_c
            ),
            fitness_history=tuple(history),
        )
