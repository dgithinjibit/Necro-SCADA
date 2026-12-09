"""Necro-SCADA Soft-PLC: raw-socket Modbus TCP server + deterministic ladder scan.
No pymodbus dependency (immune to library API churn).
Register map (holding registers, 0.1 scaling):
  100 AI_Target_Current  (written by AI)
  102 Actual_Current     (ladder output)
  104 Battery_Temp       (simulated plant)
  106 Max_Safe_Limit     = 100  (10.0 A HARD LIMIT)
  108 Critical_Temp      = 500  (50.0 C shutdown)
  110 Ramp_Rate          = 5    (0.5 A per scan)
  200 Alarm_Clamp_Active
  201 Alarm_Overtemp
  202 Effective_Target   (post-clamp, for demo)
"""
import asyncio
import struct

REG = [0] * 300
REG[106] = 100
REG[108] = 500
REG[110] = 5
REG[104] = 250
AMBIENT = 250


async def ladder_scan():
    """Deterministic PLC scan cycle: 100 ms."""
    while True:
        await asyncio.sleep(0.1)
        ai = REG[100]
        actual = REG[102]
        temp = REG[104]
        limit = REG[106]
        crit = REG[108]
        ramp = REG[110]

        # RUNG 1: hard safety clamp (AI cannot override)
        eff = ai
        if eff > limit:
            eff = limit
            REG[200] = 1
        else:
            REG[200] = 0

        # RUNG 2: critical overtemp interlock
        if temp >= crit:
            eff = 0
            REG[201] = 1
        else:
            REG[201] = 0

        if eff < 0:
            eff = 0
        REG[202] = eff

        # RUNG 3: smooth ramp (protect degraded chemistry)
        if actual < eff:
            actual = min(actual + ramp, eff)
        elif actual > eff:
            actual = max(actual - ramp, eff)
        REG[102] = actual

        # Plant simulation: I^2R heating + passive cooling
        amps = actual / 10.0
        heat = int((amps ** 2) * 0.6)
        cool = int((temp - AMBIENT) * 0.02)
        REG[104] = max(AMBIENT, min(600, temp + heat - cool))


def handle_pdu(pdu):
    fc = pdu[0]
    if fc == 3:
        addr, qty = struct.unpack(">HH", pdu[1:5])
        vals = REG[addr:addr + qty]
        body = bytes([fc, qty * 2]) + b"".join(struct.pack(">H", v) for v in vals)
        return body
    if fc == 6:
        addr, val = struct.unpack(">HH", pdu[1:5])
        REG[addr] = val
        return pdu[:5]
    if fc == 16:
        addr, qty = struct.unpack(">HH", pdu[1:5])
        n = pdu[5]
        for i in range(qty):
            REG[addr + i] = struct.unpack(">H", pdu[6 + i * 2:8 + i * 2])[0]
        return struct.pack(">BHH", fc, addr, qty)
    return bytes([fc | 0x80, 1])


async def client(reader, writer):
    try:
        while True:
            hdr = await reader.readexactly(7)
            tid, pid, length, uid = struct.unpack(">HHHB", hdr)
            pdu = await reader.readexactly(length - 1)
            resp = handle_pdu(pdu)
            out = struct.pack(">HHHB", tid, pid, len(resp) + 1, uid) + resp
            writer.write(out)
            await writer.drain()
    except (asyncio.IncompleteReadError, ConnectionResetError):
        pass
    finally:
        writer.close()


async def main():
    server = await asyncio.start_server(client, "0.0.0.0", 5020)
    print("Soft-PLC listening on 0.0.0.0:5020 | ladder scan 100 ms")
    print(f"HARD LIMIT = {REG[106]/10} A | CRITICAL TEMP = {REG[108]/10} C")
    asyncio.create_task(ladder_scan())
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Soft-PLC stopped.")
