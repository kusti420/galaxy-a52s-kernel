#!/usr/bin/env python3
"""Check host-captured rehearsal evidence, retaining the existing failure-prefix baseline."""
import argparse
from collections import Counter
from pathlib import Path
import re
import sys


def kernel_messages(path):
    with path.open(errors="replace") as log:
        for line in log:
            yield re.sub(r"^\s*(?:<\d+>\s*)?(?:\[[^]]+\]\s*)*", "", line.rstrip("\r\n"))


def check_log(path, expected=None, *, end_only=False):
    summaries = []
    failures = []
    boot_complete = False
    warnings = passes = lines = 0
    for message in kernel_messages(path):
        lines += 1
        if re.search(r"^(?:Kernel panic\b|Internal error:|Oops(?:\s*[-:]|\b.*\[#)|"
                     r"BUG:|kernel BUG at|Unable to handle kernel\b)", message, re.I):
            raise ValueError(f"{path}: {message[:200]}")
        warnings += message.startswith("WARNING: CPU")
        if summaries and message.startswith(("a52rh: FAIL ", "a52rh: PASS ")):
            raise ValueError(f"{path}: check result after SUMMARY")
        if message.startswith("a52rh: SUMMARY"):
            match = re.fullmatch(r"a52rh: SUMMARY (\S+): pass=(\d+) fail=(\d+)", message)
            if not match:
                raise ValueError(f"{path}: malformed SUMMARY")
            summaries.append(match.groups())
        elif message.startswith("a52rh: FAIL "):
            failures.append(message)
        elif message.startswith("a52rh: PASS "):
            passes += 1
            if re.match(r"a52rh: PASS boot_completed: sys\.boot_completed=1(?:\s|$)", message):
                boot_complete = True
    if not lines:
        raise ValueError(f"{path}: empty capture")
    if end_only:
        return
    if len(summaries) != 1:
        raise ValueError(f"{path}: expected one SUMMARY, found {len(summaries)}")
    name, passed, failed = summaries[0]
    if expected is not None and name != expected:
        raise ValueError(f"{path}: SUMMARY names {name}, expected {expected}")
    if not boot_complete or int(passed) < 1:
        raise ValueError(f"{path}: missing successful boot_completed evidence")
    # Older checkers emitted PASS lines in a pipeline subshell, losing its counter increment.
    if passes < int(passed) or len(failures) != int(failed):
        raise ValueError(f"{path}: captured {passes} PASS / {len(failures)} FAIL, SUMMARY {passed}/{failed}")
    print(f"{path}: {name} pass={passed} fail={failed}, {warnings} WARN lines")
    return Counter(failure[:40] for failure in failures)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--expected")
    parser.add_argument("--end-log", type=Path)
    args = parser.parse_args()
    if bool(args.candidate) != bool(args.expected) or (args.end_log and not args.candidate):
        parser.error("--candidate and --expected must be used together")
    accepted = check_log(args.baseline)
    if args.candidate:
        failures = check_log(args.candidate, args.expected)
        if args.end_log:
            check_log(args.end_log, end_only=True)
        unexpected = failures - accepted
        for failure, count in unexpected.items():
            print(f"New failure: {failure} ({count})", file=sys.stderr)
        if unexpected:
            return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        sys.exit(str(error))
