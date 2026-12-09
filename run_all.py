import subprocess
import time
import sys

# List of services to start: (Name, Command)
services = [
    ("Soft-PLC", "python plc/soft_plc.py"),
    ("Bridge", "python middleware/bridge.py"),
    ("MOSES Engine", "python brain/moses_engine.py"),
    ("SCADA Dashboard", "python demo/dashboard.py")
]

processes = []

try:
    print("🔋 Starting Necro-SCADA Stack...\n")
    
    for name, cmd in services:
        print(f"🚀 Starting {name}...")
        # Start the process in the background
        p = subprocess.Popen(cmd, shell=True)
        processes.append((name, p))
        
        # Give the Soft-PLC a moment to bind port 5020 before starting the Bridge
        if name == "Soft-PLC":
            time.sleep(2) 
        else:
            time.sleep(1)

    print("\n✅ All systems are LIVE!")
    print("🌐 Check the 'Ports' tab in Codespace and open port 8000 (Dashboard).")
    print("🛑 Press Ctrl+C at any time to shut everything down.\n")

    # Keep the script alive and monitor the processes
    while True:
        time.sleep(1)
        # If any service crashes, alert the user
        for name, p in processes:
            if p.poll() is not None:
                print(f"⚠️  ERROR: {name} stopped unexpectedly!")
                raise SystemExit(1)

except KeyboardInterrupt:
    print("\n\n🛑 Shutting down Necro-SCADA...")
    for name, p in processes:
        p.terminate()
    print("✅ All services stopped cleanly.")