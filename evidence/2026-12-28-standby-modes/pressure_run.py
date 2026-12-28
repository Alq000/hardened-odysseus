"""sleep (file backup) -> memory pressure in the workbench -> wake from what's left -> speed + logprobs vs base1."""
import json, os, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("STANDBY_BACKUP_DIR", "/models-cc/titan-sleep")
import measure_standby as m

out, target = sys.argv[1], sys.argv[2]
base = [json.loads(l) for l in open(sys.argv[3]) if '"base1"' in l][0]
rec = {"step": "pressure", "target_gib": float(target)}
s, t, d = m.http("POST", "/sleep?level=1"); rec["sleep"] = [s, round(d, 2)]
time.sleep(3)
r = subprocess.run(["devctl", "gpu-exec", "python3", "/work/evals/standby/pressure.py", target, "15"],
                   capture_output=True, text=True, timeout=900)
line = [l for l in r.stdout.splitlines() if l.startswith("{")]
rec["pressure"] = json.loads(line[-1]) if line else r.stdout[-2000:] + r.stderr[-2000:]
t0 = time.time(); s, t, _ = m.http("POST", "/wake_up"); rec["wake"] = [s, round(time.time() - t0, 2)]
rec["after_wake_backup_in_ram_gib"] = m.resident()
rec["speed"] = m.speed()
rec["lp_vs_base1"] = m.lp_diff(base["lp"], m.logprobs())
open(out, "a").write(json.dumps(rec) + "\n")
print(json.dumps(rec, indent=1))
