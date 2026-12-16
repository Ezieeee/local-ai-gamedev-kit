"""Wait until the colibri server the setup configured is ready (used by AI-MENU.cmd)."""
import json
import os
import subprocess
import sys
import time

COLI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "colibri", "c", "coli")
START = time.time()
DEADLINE = START + 600  # 10 minutes at most

last = None
while time.time() < DEADLINE:
    try:
        out = subprocess.run([sys.executable, COLI, "status", "--json"],
                             capture_output=True, text=True, timeout=60).stdout
        server = (json.loads(out or "{}").get("server") or {})
    except (subprocess.SubprocessError, ValueError):
        server = {}
    state = server.get("state")
    if state != last:
        print(f"  status: {state}", flush=True)
        last = state
    if state == "ready":
        print(f"  READY: {server.get('model')} is running, API model name: {server.get('model_id')}", flush=True)
        sys.exit(0)
    if state == "stopped" and time.time() - START > 45:
        print(f"  The server did not start. Log: py -3 \"{COLI}\" logs -n 50", flush=True)
        sys.exit(1)
    time.sleep(3)
print(f"  Not ready after 10 minutes. Log: py -3 \"{COLI}\" logs -n 50", flush=True)
sys.exit(1)
