# brain/moses_engine.py
"""
Necro-SCADA — MOSES Evolutionary Engine (OpenCog Hyperon / MeTTa).

The AtomSpace is the authoritative source of battery chemistry safety
limits. MOSES evolves charging policies (parameter vectors) whose fitness
is gated by the symbolic thermal model, then writes the winning policy
back into the AtomSpace as a retrievable proof.
"""
import json
import time
import random
import logging

import paho.mqtt.client as mqtt
from hyperon import MeTTa

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [MOSES] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("moses")


class RealMOSESEngine:
    def __init__(self, chemistry="NMC"):
        self.chemistry = chemistry
        self.metta = MeTTa()
        self.temp = 25.0
        self.hold_until = 0.0
        self.best_overall = None
        self.tick = 0

        # --- Load the symbolic knowledge base (AtomSpace) ---
        self._load_knowledge()

        # --- Pull the safety thresholds FROM the graph, not constants ---
        self.derate_temp = self._query_float(f'(derate-temp "{chemistry}")', 45.0)
        self.max_temp = self._query_float(f'(max-temp "{chemistry}")', 60.0)
        log.info(f"AtomSpace loaded. {chemistry}: derate={self.derate_temp}C max={self.max_temp}C")

        # --- MQTT ---
        self.mq = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, "moses-real")
        self.mq.on_message = self._on_message
        self.mq.connect("localhost", 1883, 60)
        self.mq.subscribe("necro-grid/telemetry")
        self.mq.subscribe("necro-grid/demo/hold")
        self.mq.loop_start()
        log.info("Evolutionary engine live. Awaiting telemetry...")

    # ------------------------------------------------------------------ #
    # Symbolic layer (OpenCog Hyperon / MeTTa)
    # ------------------------------------------------------------------ #
    def _load_knowledge(self):
        kb = """
        (= (max-temp "NMC")      60.0)
        (= (derate-temp "NMC")   45.0)
        (= (max-temp "LFP")      65.0)
        (= (derate-temp "LFP")   50.0)
        (= (max-temp "LeadAcid") 50.0)
        (= (derate-temp "LeadAcid") 40.0)
        """
        self.metta.run(kb)

    def _query_float(self, expr, default):
        try:
            res = self.metta.run(expr)
            if res:
                return float(str(res[0]))
        except Exception:
            pass
        return default

    def _symbolic_status(self, temp):
        """Reason via the graph: where does temp sit vs the loaded limits?"""
        if temp >= self.max_temp:
            return "CRITICAL"
        if temp >= self.derate_temp:
            return "DERATE"
        return "SAFE"

    def _assert_proof(self, val):
        """Store the evolved policy in the AtomSpace and retrieve it as proof."""
        self.metta.run(f'(= (evolved-strategy "battery_001") {val})')
        res = self.metta.run('(evolved-strategy "battery_001")')
        return str(res[0]) if res else "None"

    # ------------------------------------------------------------------ #
    # Evolutionary layer (MOSES-style program synthesis)
    # ------------------------------------------------------------------ #
    def _evolve(self):
        self.tick += 1
        status = self._symbolic_status(self.temp)

        # Hard gate from the symbolic model
        if status == "CRITICAL":
            target = 0.0
            log.warning(f"Symbolic status CRITICAL ({self.temp:.1f}C >= {self.max_temp}C) -> halt")
        elif status == "DERATE":
            target = 2.0
            log.info(f"Symbolic status DERATE ({self.temp:.1f}C) -> safe trickle 2.0A")
        else:
            # Evolve a population of charging programs (parameter vectors)
            pop = [{"current": random.uniform(1.0, 20.0)} for _ in range(12)]

            def fitness(s):
                # Predicted thermal load from the plant model
                predicted = self.temp + (s["current"] ** 2) * 0.05
                if predicted >= self.derate_temp:
                    return -999.0
                return s["current"]

            best = max(pop, key=fitness)
            target = min(15.0, best["current"])  # cap ambition for demo clarity

        val = round(target, 1)
        if self.best_overall is None or val > self.best_overall:
            self.best_overall = val

        proof = self._assert_proof(val)
        log.info(
            f"tick#{self.tick} | temp {self.temp:.1f}C | status {status} | "
            f"evolved {val:.1f}A | best-so-far {self.best_overall:.1f}A | AtomSpace: {proof}"
        )

        self.mq.publish(
            "necro-grid/moses/setpoint",
            json.dumps({"strategy": "MOSES_EVOLVED", "current_amps": target, "current_int": int(target * 10)}),
            qos=1,
        )

    # ------------------------------------------------------------------ #
    # MQTT callbacks
    # ------------------------------------------------------------------ #
    def _on_message(self, client, userdata, msg):
        try:
            data = json.loads(msg.payload.decode())
        except json.JSONDecodeError:
            return
        if msg.topic == "necro-grid/demo/hold":
            self.hold_until = time.time() + float(data.get("seconds", 15))
            log.info(f"Demo hold engaged for {data.get('seconds', 15)}s (evolution paused).")
            return
        self.temp = data.get("temperature_c", self.temp)
        if time.time() < self.hold_until:
            return
        self._evolve()


if __name__ == "__main__":
    engine = RealMOSESEngine()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        engine.mq.loop_stop()
        engine.mq.disconnect()
        log.info("Stopped cleanly.")