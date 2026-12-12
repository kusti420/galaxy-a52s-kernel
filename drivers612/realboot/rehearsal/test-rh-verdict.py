#!/usr/bin/env python3
"""Exercise the host verdict and return check without connecting to a phone."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
PASS = "[   1.0] a52rh: PASS boot_completed: sys.boot_completed=1 at 20s uptime\n"
FAIL = "[   2.0] a52rh: FAIL vb: tone playback: \n"
SUMMARY = "[   3.0] a52rh: SUMMARY rb115hv: pass=1 fail=1\n"
GOOD = PASS + FAIL + SUMMARY


class Verdict(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.baseline = self.root / "baseline"
        self.candidate = self.root / "candidate"

    def check(self, baseline=GOOD, candidate=GOOD, end=None):
        self.baseline.write_text(baseline)
        self.candidate.write_text(candidate)
        cmd = ["python3", HERE / "rh-verdict.py", self.baseline, "--candidate", self.candidate,
               "--expected", "rb115hv"]
        if end is not None:
            final = self.root / "end"
            final.write_text(end)
            cmd.extend(["--end-log", final])
        return subprocess.run(cmd, capture_output=True, text=True)

    def test_accepted_and_invalid_records(self):
        self.assertEqual(self.check().returncode, 0)
        self.assertEqual(self.check(candidate=PASS + SUMMARY.replace("fail=1", "fail=0")).returncode, 0)
        for label, bad in {
                "empty": "", "missing summary": PASS + FAIL, "duplicate": GOOD + SUMMARY,
                "malformed": GOOD.replace("fail=1", "fail=?"), "missing fail": PASS + SUMMARY,
                "unreported fail": GOOD + FAIL, "missing boot": FAIL + SUMMARY,
                "oops": GOOD + "[ 10.1] Internal error: Oops: 00000000\n",
                "panic": GOOD + "[ 10.1] Kernel panic - not syncing: error\n"}.items():
            with self.subTest(label=label):
                self.assertNotEqual(self.check(candidate=bad).returncode, 0)
                self.assertNotEqual(self.check(baseline=bad).returncode, 0)
        self.assertNotEqual(self.check(candidate=GOOD.replace("rb115hv", "rb114")).returncode, 0)
        self.assertNotEqual(self.check(candidate=GOOD.replace("tone playback", "other failure")).returncode, 0)
        self.assertNotEqual(self.check(end=GOOD + "[ 12.0] Oops: fault\n").returncode, 0)
        self.assertNotEqual(self.check(end="").returncode, 0)

    def test_return_through_runner(self):
        runner = self.root / "drivers612/realboot/rh-run.sh"
        (runner.parent / "rehearsal").mkdir(parents=True)
        (runner.parent / "out/rh-rhtest").mkdir(parents=True)
        (runner.parent / "out/rh-rhtest/harness-extra.sh").touch()
        (self.root / "logs").mkdir()
        shutil.copy(HERE.parent / "rh-run.sh", runner)
        shutil.copy(HERE / "rh-verdict.py", runner.parent / "rehearsal")
        self.baseline.write_text(GOOD)
        self.candidate.write_text(GOOD)

        def script(path, body):
            path = self.root / path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("#!/bin/sh\n" + body + "\n")
            path.chmod(0o755)

        script("drivers612/realboot/rehearse.sh", "exit 0")
        script("kexec/kx-cycle.sh", "exit 0")
        script("kexec/kx-finish.sh", "touch finished; exit 0")
        script("tools/tsh.py", "exit 0")
        script("tools/quiet-test-haptics.sh", '[ "$1" = PHONE2 ] || exit 98')
        script("bin/sleep", "exit 0")
        script("bin/adb", """
[ "$1" = -s ] && [ "$2" = PHONE2 ] || exit 98
shift 2
case "$*" in
  'shell -T '*) sed -e 's@/proc/mounts@fixture-mounts@g' \
        -e 's@/proc/device-tree/soc/a52sxq,realboot@fixture-marker@g' | sh;;
  'shell getprop sys.boot_completed') getprop sys.boot_completed;;
  get-state) echo device;;
  'shell awk '*) echo /dev/block/zram0;;
  'shell dmesg') cat candidate; [ ! -e after-extra ] || cat late-message;;
  'shell cat /proc/cmdline') echo a52.kexeced=rhtest;;
  'shell fixture-extra') touch after-extra;;
  *) exit 0;;
esac""")
        script("bin/getprop", """
case "$1" in
  sys.boot_completed) if [ "$SCENARIO" = incomplete ] && [ -f finished ]; then echo 0; else echo 1; fi;;
  ro.build.fingerprint) echo fixture;;
esac""")
        script("bin/uname", 'echo 6.12.81')
        environment = dict(os.environ, PATH=f"{self.root}/bin:{os.environ['PATH']}", BASE=str(self.baseline))
        for scenario, extra, late, expected in [
                ("ok", "", "", 0), ("wrong-home", "", "", 1), ("incomplete", "", "", 1),
                ("ok", "fixture-extra", "[ 9.0] Kernel panic - not syncing: failed\n", 1)]:
            with self.subTest(scenario=scenario, extra=extra):
                (self.root / "finished").unlink(missing_ok=True)
                (self.root / "after-extra").unlink(missing_ok=True)
                (self.root / "late-message").write_text(late)
                (self.root / "fixture-marker").write_bytes(b"rb114\x00")
                (self.root / "fixture-mounts").write_text("/dev/block/dm-1 /data f2fs rw 0 0\n")
                if scenario == "wrong-home":
                    script("kexec/kx-finish.sh", "touch finished; echo wrong > fixture-marker")
                else:
                    script("kexec/kx-finish.sh", "touch finished")
                r = subprocess.run(["bash", runner, "rb115hv", "rhtest", extra], cwd=self.root,
                                   env=dict(environment, SCENARIO=scenario), capture_output=True, text=True)
                self.assertEqual(r.returncode, expected, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
