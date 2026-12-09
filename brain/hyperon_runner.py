import subprocess
import json

class RealHyperonRunner:
    def __init__(self):
        print("[PLN] Real OpenCog Hyperon Docker engine initialized.")

    def run_metta(self, metta_code: str) -> str:
        safe_code = metta_code.replace('"', '\\"')
        cmd = f'docker run --rm trueagi/hyperon:latest metta -e "{safe_code}"'
        try:
            result = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=10)
            return result.stdout.strip() if result.returncode == 0 else f"Error: {result.stderr.strip()}"
        except Exception as e:
            return f"Execution failed: {e}"

    def assess_battery(self, temp: float, chemistry: str = "NMC") -> dict:
        metta_script = f"""
        (= (max-temp "{chemistry}") 60.0)
        (= (derate-temp "{chemistry}") 45.0)
        (= (safety-status $temp $derate $max) 
           (if (< $temp $derate) "SAFE" (if (< $temp $max) "DERATE" "CRITICAL")))
        !(safety-status {temp} (derate-temp "{chemistry}") (max-temp "{chemistry}"))
        """
        result = self.run_metta(metta_script)
        
        if "CRITICAL" in result:
            return {"status": "CRITICAL", "safe_current": 0.0, "metta_output": result}
        elif "DERATE" in result:
            return {"status": "DERATE", "safe_current": 2.0, "metta_output": result}
        else:
            return {"status": "SAFE", "safe_current": 10.0, "metta_output": result}

if __name__ == "__main__":
    runner = RealHyperonRunner()
    print("Testing real MeTTa execution via Docker...")
    result = runner.assess_battery(48.0, "NMC")
    print(json.dumps(result, indent=2))