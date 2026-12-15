import json
import logging
import os
import threading
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
import paho.mqtt.client as mqtt
from pymodbus.client import ModbusTcpClient
import uvicorn

from demo.ai_status import AIDecisionStore
from demo.control_registers import validate_operator_write

plc = ModbusTcpClient("127.0.0.1", port=5020)
plc.connect()
plc_lock = threading.Lock()
ai_status = AIDecisionStore()
logger = logging.getLogger("dashboard")
AI_STATUS_TOPIC = "necro-grid/moses/status"
BATTERY_ID = os.getenv("NECRO_BATTERY_ID", "battery_001")


def _on_ai_status_connect(client, userdata, flags, reason_code, properties):
    if reason_code.is_failure:
        detail = f"MQTT connection failed: {reason_code}"
        ai_status.set_connection(False, detail)
        logger.error(detail)
        return
    result, _ = client.subscribe(AI_STATUS_TOPIC, qos=1)
    if result != mqtt.MQTT_ERR_SUCCESS:
        detail = f"Unable to subscribe to {AI_STATUS_TOPIC}: {result}"
        ai_status.set_connection(False, detail)
        logger.error(detail)
        return
    ai_status.set_connection(True)


def _on_ai_status_disconnect(client, userdata, disconnect_flags, reason_code, properties):
    detail = f"MQTT connection lost: {reason_code}"
    ai_status.set_connection(False, detail)
    logger.warning(detail)


def _on_ai_status_message(client, userdata, message):
    try:
        payload = json.loads(message.payload.decode("utf-8"))
        ai_status.update(payload)
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
        logger.error("Discarding invalid AI status message: %s", exc)


@asynccontextmanager
async def lifespan(app):
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"necro-dashboard-{os.getpid()}",
    )
    client.on_connect = _on_ai_status_connect
    client.on_disconnect = _on_ai_status_disconnect
    client.on_message = _on_ai_status_message
    try:
        client.connect(
            os.getenv("NECRO_MQTT_HOST", "localhost"),
            int(os.getenv("NECRO_MQTT_PORT", "1883")),
            60,
        )
    except OSError as exc:
        detail = f"MQTT broker unavailable: {exc}"
        ai_status.set_connection(False, detail)
        logger.warning(detail)
        app.state.ai_status_client = None
    else:
        client.loop_start()
        app.state.ai_status_client = client
    try:
        yield
    finally:
        active_client = getattr(app.state, "ai_status_client", None)
        if active_client is not None:
            active_client.disconnect()
            active_client.loop_stop()


app = FastAPI(lifespan=lifespan)

class WriteRequest(BaseModel):
    register_id: int = Field(alias="register")
    value: int

@app.post("/api/write")
def write_register(req: WriteRequest):
    try:
        value = validate_operator_write(req.register_id, req.value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    
    with plc_lock:
        heartbeat_state = None
        if req.register_id == 100:
            heartbeat_state = plc.read_holding_registers(112, count=1)
            if heartbeat_state is None or heartbeat_state.isError():
                raise HTTPException(
                    status_code=503,
                    detail="Unable to read PLC command heartbeat",
                )
        result = plc.write_register(req.register_id, value)
        if req.register_id == 100 and result is not None and not result.isError():
            heartbeat_value = (heartbeat_state.registers[0] + 1) % 65536
            heartbeat_result = plc.write_register(112, heartbeat_value)
            if heartbeat_result is None or heartbeat_result.isError():
                raise HTTPException(
                    status_code=503,
                    detail="Unable to update PLC command heartbeat",
                )
    
    if result is None or result.isError():
        raise HTTPException(status_code=503, detail="Modbus write failed")
    return {"status": "ok", "register": req.register_id, "value": value}

@app.get("/api/data")
def get_data():
    with plc_lock:
        a = plc.read_holding_registers(100, count=12)
        b = plc.read_holding_registers(200, count=4)
    
    if a is None or b is None or a.isError() or b.isError():
        raise HTTPException(status_code=503, detail="Unable to read PLC telemetry")
    else:
        return {
            "ai": a.registers[0] / 10.0,
            "eff": b.registers[2] / 10.0,
            "actual": a.registers[2] / 10.0,
            "temp": a.registers[4] / 10.0,
            "max_limit": a.registers[6] / 10.0,
            "crit_temp": a.registers[8] / 10.0,
            "ramp": a.registers[10] / 10.0,
            "clamp": bool(b.registers[0]),
            "over": bool(b.registers[1]),
            "comm_lost": bool(b.registers[3]),
            "ai_decision": ai_status.snapshot(battery_id=BATTERY_ID),
        }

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
    <p style="text-align:center;">Soft-PLC Ladder Logic Scan: 100ms | <span id="bridge-status">PLC heartbeat: UNKNOWN</span></p>
    
    <div class="grid">
        <div class="card"><div class="label">AI Request (A)</div><div class="value" id="ai">0.0</div></div>
        <div class="card"><div class="label">Effective (A)</div><div class="value" id="eff">0.0</div></div>
        <div class="card"><div class="label">Actual (A)</div><div class="value" id="actual">0.0</div></div>
        <div class="card"><div class="label">Temp (°C)</div><div class="value" id="temp">25.0</div></div>
        <div class="card"><div class="label">Status</div><div class="value ok" id="status">OK</div></div>
    </div>

    <div class="control-card" style="margin-top:20px;">
        <h2>AI Decision</h2>
        <div class="value ok" id="ai-mode">OFFLINE</div>
        <p>Policy: <span id="ai-policy">—</span> | State: <span id="ai-policy-state">—</span></p>
        <p>Optimizer: <span id="ai-optimizer">—</span></p>
        <p>Optimizer proposal: <span id="ai-proposed">—</span> A | Approved command: <span id="ai-approved">—</span> A</p>
        <p>Reason: <span id="ai-reason">Waiting for AI status</span></p>
        <p>Telemetry source: <span id="ai-source">—</span> | Data quality: <span id="ai-quality">—</span></p>
        <p>Sensors: <span id="ai-sensors">—</span></p>
        <p>Sensor faults / quality issues: <span id="ai-sensor-faults">—</span></p>
        <p>Decision age: <span id="ai-decision-age">—</span> | Telemetry age: <span id="ai-telemetry-age">—</span></p>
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
            
            if (res.ok && data.status === "ok") {
                btn.innerText = "✓ Saved!";
                btn.classList.add("success");
                setTimeout(() => { btn.innerText = btn.innerText.replace("✓ Saved!", "Update Limit").replace("✓ Saved!", "Update Temp").replace("✓ Saved!", "Update Ramp").replace("✓ Saved!", "Force Setpoint"); btn.classList.remove("success"); }, 2000);
            } else {
                btn.innerText = errorMessage(data);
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
            if (res.ok && data.status === "ok") {
                btn.innerText = "✓ Executed!";
                btn.classList.add("success");
                setTimeout(() => { btn.innerText = btn.innerText.replace("✓ Executed!", "Trigger Overtemp").replace("✓ Executed!", "Reset to 25°C"); btn.classList.remove("success"); }, 2000);
            } else {
                btn.innerText = errorMessage(data);
            }
            await fetchData();
        }

        function errorMessage(data) {
            const detail = data.detail;
            if (typeof detail === "string") return detail;
            if (Array.isArray(detail)) {
                return detail.map(item => item.msg || JSON.stringify(item)).join("; ");
            }
            if (detail && typeof detail === "object") return JSON.stringify(detail);
            return "Error!";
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
                document.getElementById('bridge-status').innerText =
                    data.comm_lost ? "PLC heartbeat: COMM LOST" : "PLC heartbeat: ACTIVE";

                const statusEl = document.getElementById('status');
                const activeStatus = [];
                if (data.over) activeStatus.push("TRIPPED");
                if (data.comm_lost) activeStatus.push("COMM LOST");
                if (data.clamp) activeStatus.push("CLAMPED");
                statusEl.innerText = activeStatus.length ? activeStatus.join(" · ") : "OK";
                statusEl.className = `value ${data.over || data.comm_lost ? "trip" : data.clamp ? "clamped" : "ok"}`;

                const decision = data.ai_decision;
                const aiModeEl = document.getElementById('ai-mode');
                aiModeEl.innerText = decision.mode;
                const aiModeClass = {
                    ACTIVE: "ok",
                    DERATE: "clamped",
                    PAUSED: "clamped",
                    WAITING: "clamped",
                    SAFE_HOLD: "trip",
                    STALE: "trip",
                    OFFLINE: "trip"
                }[decision.mode] || "trip";
                aiModeEl.className = `value ${aiModeClass}`;
                document.getElementById('ai-policy').innerText =
                    decision.decision?.policy_engine || "—";
                document.getElementById('ai-policy-state').innerText =
                    decision.decision?.policy_state || "—";
                const details = decision.decision || {};
                document.getElementById('ai-optimizer').innerText =
                    details.optimizer_engine || "—";
                document.getElementById('ai-source').innerText =
                    details.telemetry_source
                        ? `${details.telemetry_source} / ${details.telemetry_source_id || "unknown"}`
                        : "—";
                document.getElementById('ai-quality').innerText =
                    details.data_quality || "UNKNOWN";
                const sensors = details.sensor_readings || [];
                document.getElementById('ai-sensors').innerText = sensors.length
                    ? sensors.map(sensor => {
                        const value = sensor.temperature_c == null
                            ? "N/A"
                            : `${sensor.temperature_c.toFixed(1)} °C`;
                        const codes = sensor.fault_codes?.length
                            ? `; ${sensor.fault_codes.join(", ")}`
                            : "";
                        return `${sensor.sensor_id}: ${value} (${sensor.quality}${codes})`;
                    }).join(" | ")
                    : "No sensor detail";
                const diagnostics = [
                    ...(details.sensor_faults || []).map(
                        fault => `${fault.sensor_id}/${fault.code}: ${fault.detail}`
                    ),
                    ...(details.quality_issues || []).map(
                        issue => `${issue.field}/${issue.code}: ${issue.detail}`
                    )
                ];
                document.getElementById('ai-sensor-faults').innerText =
                    diagnostics.length ? diagnostics.join(" | ") : "None";
                document.getElementById('ai-proposed').innerText =
                    decision.decision?.proposed_current_a == null
                        ? "—"
                        : decision.decision.proposed_current_a.toFixed(2);
                document.getElementById('ai-approved').innerText =
                    decision.decision?.approved_current_a == null
                        ? "—"
                        : decision.decision.approved_current_a.toFixed(2);
                document.getElementById('ai-reason').innerText = decision.reason;
                document.getElementById('ai-decision-age').innerText =
                    decision.decision_age_seconds == null
                        ? "—"
                        : `${decision.decision_age_seconds.toFixed(1)}s`;
                document.getElementById('ai-telemetry-age').innerText =
                    decision.telemetry_age_seconds == null
                        ? "—"
                        : `${decision.telemetry_age_seconds.toFixed(1)}s`;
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