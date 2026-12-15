"""Necro-SCADA Soft-PLC: raw-socket Modbus TCP server + deterministic ladder scan.
No pymodbus dependency (immune to library API churn).
Register map (holding registers, 0.1 scaling):
  100 AI_Target_Current  (written by AI)
  102 Actual_Current     (ladder output)
  104 Battery_Temp       (simulated plant)
  106 Max_Safe_Limit     = 100  (10.0 A HARD LIMIT)
  108 Critical_Temp      = 500  (50.0 C shutdown)
  110 Ramp_Rate          = 5    (0.5 A per scan)
  112 AI_Command_Heartbeat (toggled by each accepted command)
  200 Alarm_Clamp_Active
  201 Alarm_Overtemp
  202 Effective_Target   (post-clamp, for demo)
  203 Alarm_Comm_Lost
"""
import asyncio
import struct

REG = [0] * 300
REG[106] = 100
REG[108] = 500
REG[110] = 5
REG[104] = 250
AMBIENT_C = 25.0
HEARTBEAT_TIMEOUT_SCANS = 50
_last_heartbeat = REG[112]
_heartbeat_age = 0
_temperature_c = REG[104] / 10.0
_last_temperature_register = REG[104]


def scan_once():
    """Run one deterministic PLC scan; the async loop calls this every 100 ms."""
    global _last_heartbeat, _heartbeat_age
    global _temperature_c, _last_temperature_register

    if REG[104] != _last_temperature_register:
        _temperature_c = REG[104] / 10.0
        _last_temperature_register = REG[104]
    if REG[112] != _last_heartbeat:
        _last_heartbeat = REG[112]
        _heartbeat_age = 0
    else:
        _heartbeat_age += 1

    REG[203] = int(_heartbeat_age >= HEARTBEAT_TIMEOUT_SCANS)
    ai = 0 if REG[203] else REG[100]
    actual = REG[102]
    temp = REG[104]
    limit = REG[106]
    crit = REG[108]
    ramp = max(REG[110], 1)

    # RUNG 1: communication watchdog and hard safety clamp.
    eff = ai
    if eff > limit:
        eff = limit
        REG[200] = 1
    else:
        REG[200] = 0

    # RUNG 2: critical overtemperature trips immediately.
    if temp >= crit:
        eff = 0
        actual = 0
        REG[201] = 1
    else:
        REG[201] = 0

    eff = max(eff, 0)
    REG[202] = eff

    # RUNG 3: smooth ramp (protect degraded chemistry).
    if temp < crit:
        if actual < eff:
            actual = min(actual + ramp, eff)
        elif actual > eff:
            actual = max(actual - ramp, eff)
    REG[102] = actual

    # Plant model uses Celsius per one-second equivalent across ten scans.
    amps = actual / 10.0
    _temperature_c = max(
        AMBIENT_C,
        min(
            60.0,
            _temperature_c
            + (amps ** 2) * 0.005
            - (_temperature_c - AMBIENT_C) * 0.002,
        ),
    )
    REG[104] = round(_temperature_c * 10)
    _last_temperature_register = REG[104]


async def ladder_scan():
    """Deterministic PLC scan cycle: 100 ms."""
    while True:
        await asyncio.sleep(0.1)
        scan_once()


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
