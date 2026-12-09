from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pymodbus.client import ModbusTcpClient
import uvicorn

app = FastAPI()
plc = ModbusTcpClient("127.0.0.1", port=5020)
plc.connect()

HTML_TEMPLATE = """
<html>
<head>
    <title>Necro-SCADA Live Monitor</title>
    <style>
        body { font-family: 'Courier New', monospace; background: #0d1117; color: #c9d1d9; padding: 20px; }
        h1 { color: #58a6ff; text-align: center; }
        .grid { display: grid; grid-template-columns: repeat(5, 1fr); gap: 15px; margin-top: 20px; }
        .card { background: #161b22; border: 1px solid #30363d; padding: 20px; border-radius: 8px; text-align: center; }
        .value { font-size: 2.5em; font-weight: bold; margin: 10px 0; }
        .label { color: #8b949e; font-size: 0.9em; text-transform: uppercase; }
        .clamped { color: #f85149; }
        .ok { color: #3fb950; }
        .trip { color: #f85149; animation: blink 1s infinite; }
        @keyframes blink { 50% { opacity: 0.5; } }
    </style>
</head>
<body>
    <h1>🔋 Necro-SCADA Live Monitor</h1>
    <p style="text-align:center;">Soft-PLC Ladder Logic Scan: 100ms | Hard Limit: 10.0A | Critical Temp: 50.0°C</p>
    <div class="grid">
        <div class="card"><div class="label">AI Request (A)</div><div class="value" id="ai">0.0</div></div>
        <div class="card"><div class="label">Effective (A)</div><div class="value" id="eff">0.0</div></div>
        <div class="card"><div class="label">Actual (A)</div><div class="value" id="actual">0.0</div></div>
        <div class="card"><div class="label">Temp (°C)</div><div class="value" id="temp">25.0</div></div>
        <div class="card"><div class="label">Status</div><div class="value ok" id="status">OK</div></div>
    </div>
    <script>
        setInterval(async () => {
            try {
                const res = await fetch('/api/data');
                const data = await res.json();
                document.getElementById('ai').innerText = data.ai.toFixed(1);
                document.getElementById('eff').innerText = data.eff.toFixed(1);
                document.getElementById('actual').innerText = data.actual.toFixed(1);
                document.getElementById('temp').innerText = data.temp.toFixed(1);
                const statusEl = document.getElementById('status');
                statusEl.innerText = data.status;
                statusEl.className = 'value ' + data.status_class;
            } catch (e) { console.error(e); }
        }, 500);
    </script>
</body>
</html>
"""

@app.get("/", response_class=HTMLResponse)
async def dashboard():
    return HTMLResponse(content=HTML_TEMPLATE)

@app.get("/api/data")
async def get_data():
    a = plc.read_holding_registers(100, count=12)
    b = plc.read_holding_registers(200, count=3)
    if not a.isError() and not b.isError():
        ai = a.registers[0] / 10.0
        eff = b.registers[2] / 10.0
        actual = a.registers[2] / 10.0
        temp = a.registers[4] / 10.0
        clamp = b.registers[0]
        over = b.registers[1]
        
        if over:
            status, status_class = "TRIPPED", "trip"
        elif clamp:
            status, status_class = "CLAMPED", "clamped"
        else:
            status, status_class = "OK", "ok"
            
        return {"ai": ai, "eff": eff, "actual": actual, "temp": temp, "status": status, "status_class": status_class}
    return {"ai": 0.0, "eff": 0.0, "actual": 0.0, "temp": 0.0, "status": "OFFLINE", "status_class": "clamped"}

if __name__ == "__main__":
    print("🌐 SCADA Dashboard running at http://localhost:8000")
    uvicorn.run(app, host="0.0.0.0", port=8000)
