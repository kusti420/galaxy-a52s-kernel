"""Offline dual-radio coverage for the SM-A528B restart replay."""
from itertools import product
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from unittest.mock import patch

checker = Path(__file__).with_name("check-ril-restart.py")
events = ("Force CP Reset by CP Request", "CP Force Reset(1)", "RIL Daemon Started")
qmi = "Init() : QMI serive(0) is initialized."


def record(pid, tag, msg):
    if not tag:
        return ""
    return f"01-01 00:25:55.209  {pid} 4765 E {tag} : {msg}\n"


prefix = "".join(record(pid, "RILD", msg) for pid, msg in zip((4022, 4022, 4723), events))
options = ("", "RILD", "RILD2")
failures = []
with tempfile.TemporaryDirectory() as work:
    log = Path(work) / "radio"
    for a, b in product(options, repeat=2):
        for pid in (4022, 4723):
            log.write_text(prefix + record(4723, a, qmi) + record(pid, b, qmi))
            result = subprocess.run([sys.executable, checker, "--log", log],
                                    capture_output=True, text=True)
            valid = pid == 4723 and {a, b} == {"RILD", "RILD2"}
            if valid:
                ok = result.returncode == 0 and "PASS request" in result.stdout
            else:
                ok = result.returncode == 1 and "Incomplete CP restart" in result.stderr
            if not ok:
                failures.append((a, b, pid))
if failures:
    raise SystemExit(f"Wrong classification in {len(failures)}/18 cases: {failures}")
print("18 restart cases passed including both channel orders and stale PIDs")

# Exercise the leased path entirely in-process. Never invoke adb.

radio = prefix + record(4723, "RILD", qmi) + record(4723, "RILD2", qmi)
version = "A528BXXSAGYA1"
cases = [(version + "," + version, True), (version, False),
         (version + "," + version + "," + version, False)]
for bad in ("", " ", "unknown", "UNKNOWN", "null", "N/A"):
    cases.extend([(bad + "," + version, False), (version + "," + bad, False)])
failures = []
for value, valid in cases:
    replies = ["boot", radio, value, "ABSENT,ABSENT", "boot"]
    with patch.object(sys, "argv", [str(checker), "--leased", "PHONE1"]), \
            patch.object(subprocess, "check_output", side_effect=replies), \
            patch("builtins.print"):
        try:
            runpy.run_path(str(checker))
            passed = True
        except SystemExit as error:
            if str(error) != "Baseband or SIM states unresolved":
                raise
            passed = False
    if passed != valid:
        failures.append(value)
if failures:
    raise SystemExit(f"Wrong baseband decisions {len(failures)}/{len(cases)}: {failures}")
print(f"{len(cases)} mocked dual-slot baseband cases passed")
