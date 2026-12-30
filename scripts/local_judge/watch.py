"""Supervise the local judge from its private run directory on macOS."""

import fcntl
import os
from pathlib import Path
import signal
import subprocess
import sys
import time


def output(*args):
    return subprocess.check_output(args, text=True)


def state():
    vm = output("vm_stat").splitlines()
    page_size = int(vm[0].split()[-2])
    pages = {
        k: int(v.strip().rstrip("."))
        for k, v in (line.split(":") for line in vm[1:] if ":" in line)
    }
    headroom = (pages["Pages free"] + pages["File-backed pages"]) * page_size
    pressure = int(output("sysctl", "-n", "kern.memorystatus_vm_pressure_level"))
    powered = "AC Power" in output("pmset", "-g", "batt")
    return powered and pressure == 1, headroom / 2**30, pages["Swapouts"] * page_size


def run():
    with open("watch.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ready = 0
        while not Path("held-out.json").exists():
            safe, gib, swapped = state()
            ready = ready + 1 if safe and gib >= 7 else 0
            print(time.ctime(), "waiting", round(gib, 2), "GiB", ready, flush=True)
            if ready < 5:
                time.sleep(30)
                continue
            process = subprocess.Popen(
                ["nice", "-n", "15", sys.executable, "steady.py"],
                start_new_session=True,
            )
            try:
                while process.poll() is None:
                    safe, _, current = state()
                    if not safe or current - swapped > 64 * 2**20:
                        print(time.ctime(), "unloading judge", flush=True)
                        break
                    swapped = current
                    time.sleep(3)
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGTERM)
                    process.wait()
            if process.returncode not in (0, 3, -signal.SIGTERM):
                raise SystemExit(process.returncode)
            ready = 0
            if process.returncode:
                time.sleep(600)
        subprocess.run([sys.executable, "report.py"], check=True)


if __name__ == "__main__":
    if "--check" in sys.argv:
        print(state())
    else:
        run()
