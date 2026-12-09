"""
MOSES (Meta-Optimizing Semantic Evolutionary Search) Server for Necro-SCADA
Evolves charging strategies for degraded e-waste batteries
"""

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import Dict, List, Optional
import logging
import json
import asyncio
import random
import numpy as np
from datetime import datetime
import paho.mqtt.client as mqtt

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="Necro-SCADA MOSES Evolutionary Engine", version="1.0.0")

# Data models
class ChargingStrategy(BaseModel):
    strategy_id: str
    current_amps: float
    duty_cycle: float  # 0.0 to 1.0
    pulse_frequency: float  # Hz
    ramp_rate: float  # A/s
    fitness_score: float = 0.0

class EvolutionRequest(BaseModel):
    battery_id: str
    current_temp: float
    target_temp: float
    max_current: float
    population_size: int = 50
    generations: int = 20

class EvolutionResult(BaseModel):
    best_strategy: ChargingStrategy
    generation_count: int
    fitness_history: List[float]
    converged: bool

class MOSESEvolutionaryEngine:
    """
    Meta-Optimizing Semantic Evolutionary Search engine
    Evolves charging strategies for degraded batteries
    """
    
    def __init__(self):
        self.population: List[ChargingStrategy] = []
        self.generation = 0
        self.fitness_history = []
        self.mqtt_client = self._init_mqtt()
    
    def _init_mqtt(self) -> mqtt.Client:
        """Initialize MQTT client for publishing evolved strategies"""
        client = mqtt.Client(client_id="moses-engine")
        try:
            client.connect("mosquitto", 1883, 60)
            logger.info("Connected to MQTT broker")
        except Exception as e:
            logger.warning(f"Could not connect to MQTT: {e}")
        return client
    
    def _create_random_strategy(self, max_current: float) -> ChargingStrategy:
        """Create a random charging strategy"""
        return ChargingStrategy(
            strategy_id=f"strat_{self.generation}_{random.randint(0, 9999)}",
            current_amps=random.uniform(0.5, max_current),
            duty_cycle=random.uniform(0.3, 1.0),
            pulse_frequency=random.uniform(0.1, 10.0),
            ramp_rate=random.uniform(0.1, 2.0)
        )
    
    def _evaluate_fitness(self, strategy: ChargingStrategy, current_temp: float, target_temp: float) -> float:
        """
        Evaluate fitness of a charging strategy
        Higher is better. Penalizes strategies that cause overheating.
        """
        # Base fitness: higher current = better (faster charging)
        fitness = strategy.current_amps * strategy.duty_cycle
        
        # Simulate temperature increase
        # Heat generation proportional to I^2 * duty_cycle
        heat_generated = (strategy.current_amps ** 2) * strategy.duty_cycle * 0.1
        
        # Predicted temperature after 10 seconds
        predicted_temp = current_temp + heat_generated
        
        # Penalty for exceeding target temperature
        if predicted_temp > target_temp:
            overshoot = predicted_temp - target_temp
            fitness -= (overshoot ** 2) * 10  # Heavy penalty
        
        # Bonus for smooth ramping (protects degraded chemistry)
        if strategy.ramp_rate < 1.0:
            fitness += 0.5
        
        # Bonus for pulsing (allows cooling between pulses)
        if strategy.pulse_frequency > 1.0:
            fitness += 0.3
        
        return max(0.0, fitness)  # Fitness cannot be negative
    
    def _select_parents(self, population: List[ChargingStrategy], tournament_size: int = 3) -> List[ChargingStrategy]:
        """Tournament selection"""
        parents = []
        for _ in range(len(population) // 2):
            tournament = random.sample(population, min(tournament_size, len(population)))
            winner = max(tournament, key=lambda s: s.fitness_score)
            parents.append(winner)
        return parents
    
    def _crossover(self, parent1: ChargingStrategy, parent2: ChargingStrategy) -> ChargingStrategy:
        """Single-point crossover"""
        child = ChargingStrategy(
            strategy_id=f"strat_{self.generation}_{random.randint(0, 9999)}",
            current_amps=(parent1.current_amps + parent2.current_amps) / 2,
            duty_cycle=(parent1.duty_cycle + parent2.duty_cycle) / 2,
            pulse_frequency=(parent1.pulse_frequency + parent2.pulse_frequency) / 2,
            ramp_rate=(parent1.ramp_rate + parent2.ramp_rate) / 2
        )
        return child
    
    def _mutate(self, strategy: ChargingStrategy, mutation_rate: float = 0.2) -> ChargingStrategy:
        """Gaussian mutation"""
        if random.random() < mutation_rate:
            strategy.current_amps += random.gauss(0, 0.5)
            strategy.current_amps = max(0.1, strategy.current_amps)
        
        if random.random() < mutation_rate:
            strategy.duty_cycle += random.gauss(0, 0.1)
            strategy.duty_cycle = np.clip(strategy.duty_cycle, 0.1, 1.0)
        
        if random.random() < mutation_rate:
            strategy.pulse_frequency += random.gauss(0, 0.5)
            strategy.pulse_frequency = max(0.0, strategy.pulse_frequency)
        
        if random.random() < mutation_rate:
            strategy.ramp_rate += random.gauss(0, 0.2)
            strategy.ramp_rate = max(0.05, strategy.ramp_rate)
        
        return strategy
    
    def evolve(self, request: EvolutionRequest) -> EvolutionResult:
        """
        Run evolutionary optimization
        """
        logger.info(f"Starting evolution for battery {request.battery_id}")
        
        # Initialize population
        self.population = [
            self._create_random_strategy(request.max_current)
            for _ in range(request.population_size)
        ]
        
        self.generation = 0
        self.fitness_history = []
        best_fitness = 0.0
        convergence_threshold = 0.01
        max_stagnation = 5
        stagnation_count = 0
        
        # Evolutionary loop
        for gen in range(request.generations):
            self.generation = gen
            
            # Evaluate fitness
            for strategy in self.population:
                strategy.fitness_score = self._evaluate_fitness(
                    strategy, request.current_temp, request.target_temp
                )
            
            # Track best fitness
            gen_best = max(self.population, key=lambda s: s.fitness_score)
            self.fitness_history.append(gen_best.fitness_score)
            
            logger.info(f"Generation {gen}: Best fitness = {gen_best.fitness_score:.3f}")
            
            # Check for convergence
            if len(self.fitness_history) >= 2:
                improvement = self.fitness_history[-1] - self.fitness_history[-2]
                if improvement < convergence_threshold:
                    stagnation_count += 1
                else:
                    stagnation_count = 0
                
                if stagnation_count >= max_stagnation:
                    logger.info(f"Converged at generation {gen}")
                    break
            
            # Selection
            parents = self._select_parents(self.population)
            
            # Crossover and mutation
            offspring = []
            for i in range(0, len(parents) - 1, 2):
                child = self._crossover(parents[i], parents[i+1])
                child = self._mutate(child)
                offspring.append(child)
            
            # Elitism: keep top 10% of population
            elite_size = max(1, len(self.population) // 10)
            elite = sorted(self.population, key=lambda s: s.fitness_score, reverse=True)[:elite_size]
            
            # New generation
            self.population = elite + offspring
            
            # Fill remaining slots with random strategies (maintain diversity)
            while len(self.population) < request.population_size:
                self.population.append(self._create_random_strategy(request.max_current))
        
        # Get best strategy
        best_strategy = max(self.population, key=lambda s: s.fitness_score)
        
        # Publish to MQTT
        self._publish_strategy(best_strategy, request.battery_id)
        
        return EvolutionResult(
            best_strategy=best_strategy,
            generation_count=self.generation,
            fitness_history=self.fitness_history,
            converged=(stagnation_count >= max_stagnation)
        )
    
    def _publish_strategy(self, strategy: ChargingStrategy, battery_id: str):
        """Publish evolved strategy to MQTT for PLC consumption"""
        try:
            # Convert to PLC-compatible format (current in 0.1A units)
            current_int = int(strategy.current_amps * 10)
            
            payload = json.dumps({
                "battery_id": battery_id,
                "strategy_id": strategy.strategy_id,
                "current_amps": strategy.current_amps,
                "current_int": current_int,
                "duty_cycle": strategy.duty_cycle,
                "fitness": strategy.fitness_score,
                "timestamp": datetime.utcnow().isoformat()
            })
            
            self.mqtt_client.publish(
                "necro-grid/moses/setpoint",
                payload,
                qos=1
            )
            logger.info(f"Published strategy {strategy.strategy_id} to MQTT")
        except Exception as e:
            logger.error(f"Failed to publish to MQTT: {e}")

# Initialize evolutionary engine
moses_engine = MOSESEvolutionaryEngine()

@app.get("/")
async def root():
    return {
        "service": "Necro-SCADA MOSES Evolutionary Engine",
        "version": "1.0.0",
        "status": "operational",
        "endpoints": {
            "evolve": "/api/v1/evolution/run",
            "status": "/api/v1/status"
        }
    }

@app.post("/api/v1/evolution/run", response_model=EvolutionResult)
async def run_evolution(request: EvolutionRequest):
    """
    Run evolutionary optimization for battery charging strategy
    """
    logger.info(f"Evolution request: {request}")
    
    try:
        result = moses_engine.evolve(request)
        logger.info(f"Evolution complete: {result.generation_count} generations")
        return result
    except Exception as e:
        logger.error(f"Error in evolution: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/v1/status")
async def get_status():
    return {
        "status": "operational",
        "population_size": len(moses_engine.population),
        "current_generation": moses_engine.generation,
        "timestamp": datetime.utcnow().isoformat()
    }

@app.get("/api/v1/health")
async def health_check():
    return {
        "status": "healthy",
        "service": "moses",
        "timestamp": datetime.utcnow().isoformat()
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=5002)