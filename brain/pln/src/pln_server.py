"""
PLN (Probabilistic Logic Networks) Server for Necro-SCADA
Provides reasoning over battery degradation and safety constraints
"""

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import Dict, List, Optional
import logging
import json
import asyncio
from datetime import datetime

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="Necro-SCADA PLN Reasoning Engine", version="1.0.0")

# Data models
class BatteryState(BaseModel):
    battery_id: str
    temperature: float  # °C
    current: float      # A
    voltage: float      # V
    internal_resistance: float  # Ohms
    age_cycles: int
    chemistry: str  # e.g., "NMC", "LFP", "Lead-Acid"

class SafetyAssessment(BaseModel):
    battery_id: str
    safe_to_charge: bool
    max_safe_current: float
    risk_level: str  # "LOW", "MEDIUM", "HIGH", "CRITICAL"
    reasoning: List[str]
    recommendations: List[str]

class InferenceRequest(BaseModel):
    query: str
    context: Dict

# Simulated knowledge base (in production, this connects to AtomSpace)
KNOWLEDGE_BASE = {
    "NMC": {
        "max_temp": 60.0,
        "derate_temp": 45.0,
        "max_current_density": 2.0,  # A per Ah
        "thermal_runaway_risk": "HIGH"
    },
    "LFP": {
        "max_temp": 65.0,
        "derate_temp": 50.0,
        "max_current_density": 3.0,
        "thermal_runaway_risk": "LOW"
    },
    "Lead-Acid": {
        "max_temp": 50.0,
        "derate_temp": 40.0,
        "max_current_density": 1.5,
        "thermal_runaway_risk": "MEDIUM"
    }
}

class PLNReasoningEngine:
    """
    Probabilistic Logic Networks reasoning engine
    Performs inference over battery safety constraints
    """
    
    def __init__(self):
        self.inference_rules = self._load_rules()
    
    def _load_rules(self) -> List[Dict]:
        """Load PLN inference rules"""
        return [
            {
                "name": "thermal_runaway_rule",
                "condition": lambda state: state.temperature > 55.0,
                "conclusion": "CRITICAL_RISK",
                "confidence": 0.95
            },
            {
                "name": "degradation_rule",
                "condition": lambda state: state.internal_resistance > 0.8,
                "conclusion": "HIGH_DEGRADATION",
                "confidence": 0.85
            },
            {
                "name": "overcurrent_rule",
                "condition": lambda state, chemistry: (
                    state.current > KNOWLEDGE_BASE[chemistry]["max_current_density"] * 10
                ),
                "conclusion": "OVERCURRENT_RISK",
                "confidence": 0.90
            }
        ]
    
    def assess_safety(self, battery_state: BatteryState) -> SafetyAssessment:
        """
        Perform probabilistic reasoning over battery state
        Returns safety assessment with confidence levels
        """
        reasoning = []
        recommendations = []
        risk_score = 0.0
        
        chemistry = battery_state.chemistry
        if chemistry not in KNOWLEDGE_BASE:
            chemistry = "NMC"  # Default to most common
        
        chem_data = KNOWLEDGE_BASE[chemistry]
        
        # Rule 1: Temperature assessment
        if battery_state.temperature >= chem_data["max_temp"]:
            reasoning.append(f"CRITICAL: Temperature {battery_state.temperature}°C exceeds max {chem_data['max_temp']}°C")
            risk_score += 0.5
            recommendations.append("IMMEDIATE SHUTDOWN REQUIRED")
        elif battery_state.temperature >= chem_data["derate_temp"]:
            reasoning.append(f"WARNING: Temperature {battery_state.temperature}°C exceeds derate threshold {chem_data['derate_temp']}°C")
            risk_score += 0.3
            recommendations.append("Reduce charging current to 20% of maximum")
        else:
            reasoning.append(f"Temperature {battery_state.temperature}°C is within safe range")
        
        # Rule 2: Internal resistance (degradation indicator)
        if battery_state.internal_resistance > 0.8:
            reasoning.append(f"HIGH DEGRADATION: Internal resistance {battery_state.internal_resistance}Ω indicates severe aging")
            risk_score += 0.2
            recommendations.append("Limit max current to 50% of nominal")
        elif battery_state.internal_resistance > 0.5:
            reasoning.append(f"MODERATE DEGRADATION: Internal resistance {battery_state.internal_resistance}Ω")
            risk_score += 0.1
            recommendations.append("Monitor closely, reduce charge rate by 25%")
        
        # Rule 3: Current density
        max_safe_current = chem_data["max_current_density"] * 10  # Assume 10Ah battery
        if battery_state.current > max_safe_current:
            reasoning.append(f"OVERCURRENT: Current {battery_state.current}A exceeds safe limit {max_safe_current}A")
            risk_score += 0.3
            recommendations.append(f"Reduce current to maximum {max_safe_current}A")
        else:
            max_safe_current = min(max_safe_current, max_safe_current * (1 - risk_score))
        
        # Determine risk level
        if risk_score >= 0.7:
            risk_level = "CRITICAL"
            safe_to_charge = False
        elif risk_score >= 0.4:
            risk_level = "HIGH"
            safe_to_charge = False
        elif risk_score >= 0.2:
            risk_level = "MEDIUM"
            safe_to_charge = True
        else:
            risk_level = "LOW"
            safe_to_charge = True
        
        return SafetyAssessment(
            battery_id=battery_state.battery_id,
            safe_to_charge=safe_to_charge,
            max_safe_current=max_safe_current,
            risk_level=risk_level,
            reasoning=reasoning,
            recommendations=recommendations
        )

# Initialize reasoning engine
pln_engine = PLNReasoningEngine()

@app.get("/")
async def root():
    return {
        "service": "Necro-SCADA PLN Reasoning Engine",
        "version": "1.0.0",
        "status": "operational",
        "endpoints": {
            "assess_safety": "/api/v1/safety/assess",
            "infer": "/api/v1/inference/query"
        }
    }

@app.post("/api/v1/safety/assess", response_model=SafetyAssessment)
async def assess_battery_safety(battery_state: BatteryState):
    """
    Assess battery safety using PLN reasoning
    """
    logger.info(f"Assessing safety for battery {battery_state.battery_id}")
    
    try:
        assessment = pln_engine.assess_safety(battery_state)
        logger.info(f"Safety assessment: {assessment.risk_level}")
        return assessment
    except Exception as e:
        logger.error(f"Error in safety assessment: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/v1/inference/query")
async def run_inference(request: InferenceRequest):
    """
    Run custom PLN inference query
    """
    logger.info(f"Running inference query: {request.query}")
    
    # Simplified inference - in production, this would use AtomSpace
    return {
        "query": request.query,
        "result": "Inference executed successfully",
        "confidence": 0.85,
        "timestamp": datetime.utcnow().isoformat()
    }

@app.get("/api/v1/health")
async def health_check():
    return {
        "status": "healthy",
        "service": "pln",
        "timestamp": datetime.utcnow().isoformat()
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=5001)