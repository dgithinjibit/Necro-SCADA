# brain/pln_engine.py
from hyperon import MeTTa, ExpressionAtom, GroundedAtom
import json

class RealPLNReasoner:
    def __init__(self):
        # Initialize the REAL OpenCog Hyperon MeTTa interpreter
        self.metta = MeTTa()
        self._load_knowledge()

    def _load_knowledge(self):
        # Load real symbolic knowledge into the AtomSpace
        knowledge = """
        ; Define battery chemistries and their hard limits
        (= (max-temp "NMC") 60.0)
        (= (derate-temp "NMC") 45.0)
        (= (max-temp "LFP") 65.0)
        (= (derate-temp "LFP") 50.0)
        
        ; Define safety rules
        (= (safety-status $temp $derate $max) 
           (if (< $temp $derate) "SAFE" 
               (if (< $temp $max) "DERATE" "CRITICAL")))
        """
        self.metta.run(knowledge)
        print("[PLN] Real OpenCog Hyperon AtomSpace initialized with safety rules.")

    def assess(self, battery_id: str, temp: float, chemistry: str = "NMC") -> dict:
        # Query the REAL AtomSpace for the derate and max temps
        derate_query = f'(derate-temp "{chemistry}")'
        max_query = f'(max-temp "{chemistry}")'
        
        derate_result = self.metta.run(derate_query)
        max_result = self.metta.run(max_query)
        
        # Extract values from MeTTa ExpressionAtoms
        derate_temp = float(str(derate_result[0])) if derate_result else 45.0
        max_temp = float(str(max_result[0])) if max_result else 60.0
        
        # Query the safety status rule
        status_query = f'(safety-status {temp} {derate_temp} {max_temp})'
        status_result = self.metta.run(status_query)
        status = str(status_result[0]) if status_result else "UNKNOWN"
        
        # Calculate safe current based on real symbolic reasoning
        if status == "CRITICAL":
            safe_current = 0.0
            recommendation = "HARD SHUTDOWN"
        elif status == "DERATE":
            safe_current = 2.0
            recommendation = "Reduce current to 2.0A immediately"
        else:
            safe_current = 10.0
            recommendation = "Normal charging permitted"
            
        return {
            "battery_id": battery_id,
            "temperature": temp,
            "chemistry": chemistry,
            "status": status,
            "safe_current": safe_current,
            "recommendation": recommendation,
            "atomspace_query": status_query
        }

# Test it locally
if __name__ == "__main__":
    pln = RealPLNReasoner()
    result = pln.assess("battery_001", temp=48.0, chemistry="NMC")
    print(json.dumps(result, indent=2))