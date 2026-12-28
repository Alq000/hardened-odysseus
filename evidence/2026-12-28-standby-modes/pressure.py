"""Memory pressure inside the GPU workbench's cgroup: allocate (and touch) anonymous memory in 1 GiB steps up to
TARGET GiB (or until the backup files are out of RAM), report how much of the sleep backup files is still in RAM (mincore), hold, free. Stops early when the
machine's MemAvailable drops below FLOOR GiB (safety)."""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("STANDBY_BACKUP_DIR", "/models-cc/titan-sleep")
import measure_standby as m

TARGET, FLOOR = float(sys.argv[1]), float(sys.argv[2]) if len(sys.argv) > 2 else 15.0
GIB = 1 << 30


def avail():
    for line in open("/proc/meminfo"):
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) / 2**20


def cg():
    st = dict(l.split() for l in open("/sys/fs/cgroup/memory.stat"))
    return {k: round(int(st[k]) / GIB, 1) for k in ("anon", "file", "file_mapped", "shmem")} | \
        {"current": round(int(open("/sys/fs/cgroup/memory.current").read()) / GIB, 1)}


rep = {"before": {"backup_in_ram_gib": m.resident(), "avail_gib": round(avail(), 1), "cgroup": cg()}}
blocks, t0, stopped = [], time.time(), None
while len(blocks) < TARGET:          # TARGET = upper bound; stops as soon as the backup is out of RAM
    if avail() < FLOOR:
        stopped = f"MemAvailable below {FLOOR} GiB"
        break
    if len(blocks) % 4 == 0 and m.resident()[0] < 0.5:
        stopped = "backup evicted"
        break
    b = bytearray(GIB)
    b[::4096] = b"\x01" * len(range(0, GIB, 4096))       # touch every page: really committed
    blocks.append(b)
rep["allocated_gib"], rep["alloc_s"], rep["stopped"] = len(blocks), round(time.time() - t0, 1), stopped
time.sleep(3)
rep["under_pressure"] = {"backup_in_ram_gib": m.resident(), "avail_gib": round(avail(), 1), "cgroup": cg()}
del blocks
time.sleep(2)
rep["after_free"] = {"backup_in_ram_gib": m.resident(), "avail_gib": round(avail(), 1), "cgroup": cg()}
print(json.dumps(rep))
