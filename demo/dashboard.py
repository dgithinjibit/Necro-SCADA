from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from pymodbus.client import ModbusTcpClient
import uvicorn
import threading

app = FastAPI()
plc = ModbusTcpClient("127.0.0.1", port=5020)
plc.connect()
plc_lock = threading.Lock()

class WriteRequest(BaseModel):
    register: int
    value: int

@app.post("/api/write")
def write_register(req: WriteRequest):
    # Clamp value to valid 16-bit Modbus range (0-65535)
    safe_value = max(0, min(65535, req.value))
    
    with plc_lock:
        result = plc.write_register(req.register, safe_value)
    
    if result.isError():
        return {"status": "error", "msg": "Modbus write failed"}
    return {"status": "ok", "register": req.register, "value": safe_value}

@app.get("/api/data")
def get_data():
    with plc_lock:
        a = plc.read_holding_registers(100, count=12)
        b = plc.read_holding_registers(200, count=3)
    
    if not a.isError() and not b.isError():
        return {
            "ai": a.registers[0] / 10.0,
            "eff": b.registers[2] / 10.0,
            "actual": a.registers[2] / 10.0,
            "temp": a.registers[4] / 10.0,
            "max_limit": a.registers[6] / 10.0,
            "crit_temp": a.registers[8] / 10.0,
            "ramp": a.registers[10] / 10.0,
            "clamp": bool(b.registers[0]),
            "over": bool(b.registers[1])
        }
    return {"ai": 0, "eff": 0, "actual": 0, "temp": 0, "max_limit": 10.0, "crit_temp": 50.0, "ramp": 0.5, "clamp": False, "over": False}

HTML_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <title>Necro-SCADA Interactive HMI</title>
    <style>
        body { font-family: 'Courier New', monospace; background: #0d1117; color: #c9d1d9; padding: 20px; }
        h1, h2 { color: #58a6ff; text-align: center; }
        .grid { display: grid; grid-template-columns: repeat(5, 1fr); gap: 15px; margin-top: 20px; }
        .card { background: #161b22; border: 1px solid #30363d; padding: 20px; border-radius: 8px; text-align: center; }
        .value { font-size: 2.5em; font-weight: bold; margin: 10px 0; }
        .label { color: #8b949e; font-size: 0.9em; text-transform: uppercase; }
        .clamped { color: #f85149; }
        .ok { color: #3fb950; }
        .trip { color: #f85149; animation: blink 1s infinite; }
        @keyframes blink { 50% { opacity: 0.5; } }
        
        .control-panel { display: grid; grid-template-columns: repeat(3, 1fr); gap: 15px; margin-top: 40px; border-top: 1px solid #30363d; padding-top: 20px; }
        .control-card { background: #161b22; border: 1px solid #30363d; padding: 15px; border-radius: 8px; }
        .control-card label { display: block; color: #8b949e; margin-bottom: 5px; font-size: 0.8em; }
        .control-card input { width: 90%; background: #0d1117; border: 1px solid #30363d; color: #fff; padding: 8px; border-radius: 4px; font-family: monospace; }
        .control-card button { width: 100%; background: #238636; color: white; border: none; padding: 10px; border-radius: 4px; cursor: pointer; margin-top: 10px; font-weight: bold; transition: all 0.2s; }
        .control-card button.danger { background: #da3633; }
        .control-card button:hover { opacity: 0.9; }
        .control-card button.success { background: #2ea043; }
    </style>
</head>
<body>
    <h1>🔋 Necro-SCADA Interactive HMI</h1>
    <p style="text-align:center;">Soft-PLC Ladder Logic Scan: 100ms | IT/OT Bridge Active</p>
    
    <div class="grid">
        <div class="card"><div class="label">AI Request (A)</div><div class="value" id="ai">0.0</div></div>
        <div class="card"><div class="label">Effective (A)</div><div class="value" id="eff">0.0</div></div>
        <div class="card"><div class="label">Actual (A)</div><div class="value" id="actual">0.0</div></div>
        <div class="card"><div class="label">Temp (°C)</div><div class="value" id="temp">25.0</div></div>
        <div class="card"><div class="label">Status</div><div class="value ok" id="status">OK</div></div>
    </div>

    <h2>⚙️ Operator Control Panel</h2>
    <div class="control-panel">
        <div class="control-card">
            <label>Hard Safety Limit (Reg 106)</label>
            <input type="number" id="max_limit" step="0.1" min="0" value="10.0">
            <button id="btn-limit" onclick="writeReg(106, 'max_limit', this)">Update Limit</button>
        </div>
        <div class="control-card">
            <label>Critical Temp Trip (Reg 108)</label>
            <input type="number" id="crit_temp" step="0.1" min="0" value="50.0">
            <button id="btn-temp" onclick="writeReg(108, 'crit_temp', this)">Update Temp</button>
        </div>
        <div class="control-card">
            <label>Ramp Rate (Reg 110)</label>
            <input type="number" id="ramp" step="0.1" min="0.1" value="0.5">
            <button id="btn-ramp" onclick="writeReg(110, 'ramp', this)">Update Ramp</button>
        </div>
        <div class="control-card">
            <label>Manual AI Override (Reg 100)</label>
            <input type="number" id="manual_ai" step="0.1" min="0" value="0.0">
            <button class="danger" id="btn-ai" onclick="writeReg(100, 'manual_ai', this)">Force Setpoint</button>
        </div>
        <div class="control-card">
            <label>Simulate Sensor Fault</label>
            <p style="font-size:0.8em; color:#8b949e;">Force Temp to 55°C</p>
            <button class="danger" id="btn-fault" onclick="writeRegDirect(104, 550, this)">Trigger Overtemp</button>
        </div>
        <div class="control-card">
            <label>System Reset</label>
            <p style="font-size:0.8em; color:#8b949e;">Clear Alarms & Reset Temp</p>
            <button id="btn-reset" onclick="writeRegDirect(104, 250, this)">Reset to 25°C</button>
        </div>
    </div>

    <script>
        async function writeReg(reg, inputId, btn) {
            const val = document.getElementById(inputId).value;
            if (val < 0) { alert("Value cannot be negative!"); return; }
            const intVal = Math.round(parseFloat(val) * 10);
            
            btn.innerText = "Sending...";
            const res = await fetch('/api/write', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({register: reg, value: intVal})
            });
            const data = await res.json();
            
            if (data.status === "ok") {
                btn.innerText = "✓ Saved!";
                btn.classList.add("success");
                setTimeout(() => { btn.innerText = btn.innerText.replace("✓ Saved!", "Update Limit").replace("✓ Saved!", "Update Temp").replace("✓ Saved!", "Update Ramp").replace("✓ Saved!", "Force Setpoint"); btn.classList.remove("success"); }, 2000);
            } else {
                btn.innerText = "Error!";
            }
            await fetchData();
        }

        async function writeRegDirect(reg, val, btn) {
            btn.innerText = "Sending...";
            const res = await fetch('/api/write', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({register: reg, value: val})
            });
            const data = await res.json();
            if (data.status === "ok") {
                btn.innerText = "✓ Executed!";
                btn.classList.add("success");
                setTimeout(() => { btn.innerText = btn.innerText.replace("✓ Executed!", "Trigger Overtemp").replace("✓ Executed!", "Reset to 25°C"); btn.classList.remove("success"); }, 2000);
            }
            await fetchData();
        }

        async function fetchData() {
            try {
                const res = await fetch('/api/data');
                const data = await res.json();
                document.getElementById('ai').innerText = data.ai.toFixed(1);
                document.getElementById('eff').innerText = data.eff.toFixed(1);
                document.getElementById('actual').innerText = data.actual.toFixed(1);
                document.getElementById('temp').innerText = data.temp.toFixed(1);
                
                document.getElementById('max_limit').value = data.max_limit.toFixed(1);
                document.getElementById('crit_temp').value = data.crit_temp.toFixed(1);
                document.getElementById('ramp').value = data.ramp.toFixed(1);

                const statusEl = document.getElementById('status');
                if (data.over) { statusEl.innerText = "TRIPPED"; statusEl.className = "value trip"; }
                else if (data.clamp) { statusEl.innerText = "CLAMPED"; statusEl.className = "value clamped"; }
                else { statusEl.innerText = "OK"; statusEl.className = "value ok"; }
            } catch (e) { console.error(e); }
        }
        setInterval(fetchData, 500);
    </script>
</body>
</html>
"""

@app.get("/", response_class=HTMLResponse)
async def dashboard():
    return HTMLResponse(content=HTML_TEMPLATE)

if __name__ == "__main__":
    print("🌐 Interactive SCADA Dashboard running at http://localhost:8000")
    uvicorn.run(app, host="0.0.0.0", port=8000)