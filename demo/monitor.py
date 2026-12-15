import time
from pymodbus.client import ModbusTcpClient

plc = ModbusTcpClient("127.0.0.1", port=5020)
while not plc.connect():
    print("Waiting for Soft-PLC ...")
    time.sleep(2)

print("AI(A)  EFFECTIVE(A)  ACTUAL(A)  TEMP(C)  CLAMP   OVERTEMP")
print("-" * 60)
try:
    while True:
        a = plc.read_holding_registers(100, count=12)
        b = plc.read_holding_registers(200, count=4)
        if a is not None and b is not None and not a.isError() and not b.isError():
            ai = a.registers[0] / 10.0
            actual = a.registers[2] / 10.0
            temp = a.registers[4] / 10.0
            clamp = b.registers[0]
            over = b.registers[1]
            eff = b.registers[2] / 10.0
            comm_lost = b.registers[3]
            print(f"{ai:<6.1f} {eff:<13.1f} {actual:<10.1f} {temp:<8.1f} "
                  f"{'CLAMPED' if clamp else 'ok':<7} "
                  f"{'TRIP' if over else 'COMM LOST' if comm_lost else 'ok'}")
        time.sleep(1)
except KeyboardInterrupt:
    print("monitor stopped")
