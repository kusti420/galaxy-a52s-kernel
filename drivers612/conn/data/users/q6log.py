#!/usr/bin/env python3
"""Check .81 saved dmesg milestones only. Receipt precedes validation. No traffic proof."""
import argparse
from pathlib import Path
import re
import sys

REQ = "QMI_IPA_INIT_MODEM_DRIVER_REQ_V01"
DOWN = ("IPA received MPSS BEFORE_SHUTDOWN", "IPA Received MPSS AFTER_SHUTDOWN")
BOOT = ("IPA received MPSS BEFORE_POWERUP", "IPA received MPSS AFTER_POWERUP",
        "Sending " + REQ, REQ + " response received", "DFC QMAP init",
        "Connection established with the WDA Service, DL Marker enabled")
EVENT = re.compile("|".join(map(re.escape, DOWN + BOOT)), re.I)
# 0x21 is INIT. The bad-response printk passes req_id as its first argument.
ERROR = re.compile(r"ipa3_q6_clnt_svc_arrive:\d+ (?:Couldnt connect Server|Invalid q6 clnt)|"
                   r"ipa3_handle_indication_req:\d+ (?:send response for Indication register failed|send indication failed)|"
                   r"ipa3_qmi_service_init_worker:\d+ Adding Q6 Svc failed|"
                   r"ipa3_qmi_init_modem_send_sync_msg:\d+ QMI send Req 33 failed|"
                   r"master INIT indication failed|Q6 INIT failed|ipa3_qmi_init_modem_send_sync_msg failed|"
                   r"QMI_IPA_INIT_MODEM_DRIVER\w* failed|Got bad response 33\b|"
                   r"(?:Timeout for|SSR while waiting for|Error sending) qmi request id 33\b", re.I)
REGISTER = re.compile(r"\bwwan_register_driver:\d+ rmnet_ipa driver register fail\b", re.I)
STAMP = re.compile(r"^\[\s*(\d+\.\d+)\]\s+")

BANNER = re.compile(STAMP.pattern + r"(?:Booting Linux on physical CPU|Linux version)\b", re.I)


def check(lines, restart):
    pending = []
    previous = -1
    cycles = 0
    started = False
    issue = None
    for number, line in enumerate(lines, 1):
        # A second boot can be clipped at both ends. Only milestones move
        # the time floor. Continue scanning for errors after any boundary.
        stamp = STAMP.match(line)
        if started and not issue and stamp:
            if BANNER.match(line):
                issue = f"new kernel boot after MPSS markers L{number}"
            elif float(stamp[1]) < previous:
                issue = f"timestamp before last MPSS sequence marker L{number}"
        lower = line.lower()
        if "wwan_register_driver:" in lower:
            registration = REGISTER.search(line)
            if registration:
                result = line[registration.end():].strip()
                if re.fullmatch(r"rc=-?[1-9][0-9]*", result):
                    return 1, f"WWAN registration failure L{number} {registration[0]} {result}"
                if not issue:
                    issue = f"malformed WWAN registration failure L{number}"
        if not any(token in lower for token in ("mpss", "ipa3_", "qmi", "q6 init",
                                                "master init", "dfc qmap", "wda service", "bad response")):
            continue
        failure = ERROR.search(line)
        if failure:
            return 1, f"INIT failure L{number} {failure[0]}"
        match = EVENT.search(line)
        if not match or issue:
            continue
        event = match[0].lower()
        if not stamp or line[match.end():].strip():
            issue = f"malformed marker L{number}"
            continue
        previous = float(stamp[1])
        if not pending:
            if not started and event == BOOT[0].lower():
                pending = list(BOOT)
            else:
                pending = list(DOWN + BOOT)
                cycles += 1
            started = True
        expected = pending.pop(0)
        if event != expected.lower():
            issue = f"L{number} expected {expected}, saw {match[0]}"
    if issue:
        return 2, issue
    if pending:
        return 2, f"missing {pending[0]}"
    if restart and not cycles:
        return 2, "no complete MPSS restart (missing BEFORE_SHUTDOWN)"
    if not started:
        return 2, "no MPSS powerup"
    return 0, f"{'restart' if cycles else 'startup'} markers complete, restarts={cycles}"


def inspect(folder, restart):
    try:
        props = (folder / "getprop.txt").read_text()
        modem = re.findall(r"^\[gsm.version.baseband\]: \[([A-Za-z0-9.,_-]+)\]$", props, re.M)
    except (OSError, UnicodeError):
        modem = []
    try:
        with (folder / "dmesg.txt").open(errors="replace") as log:
            code, msg = check(log, restart)
    except OSError as error:
        code, msg = 2, str(error)
    if len(modem) != 1 or modem[0].lower() in ("unknown", "none", "null"):
        return code or 2, "missing/invalid getprop baseband, " + msg
    return code, modem[0] + " " + msg


def selftest():
    cycle = DOWN + BOOT
    cases = [(BOOT, False, 0), (BOOT, True, 2), (cycle, True, 0),
             (BOOT + cycle * 2, True, 0), (BOOT + DOWN, False, 2),
             (BOOT + cycle + DOWN, True, 2), ((), False, 2)]
    for i in range(len(cycle)):
        cases.append((BOOT + cycle[:i] + cycle[i+1:], True, 2))
        if i:
            cases.append((BOOT + cycle[:i-1] + (cycle[i], cycle[i-1]) + cycle[i+1:], True, 2))
    cases.append((BOOT + cycle + ("unrelated: Couldnt connect Server",), True, 0))
    for failure in ("ipa-wan ipa3_q6_clnt_svc_arrive:2161 Couldnt connect Server",
                    "ipa-wan ipa3_q6_clnt_svc_arrive:2137 Invalid q6 clnt.Ignore sending ind.",
                    "ipa-wan ipa3_qmi_init_modem_send_sync_msg:859 QMI send Req 33 failed, rc= -107",
                    "master INIT indication failed rc=-110", "Q6 INIT failed rc=-110", "ipa3_qmi_init_modem_send_sync_msg failed",
                    "Timeout for qmi request id 33", "Got bad response 33 from request id 1"):
        cases.append((BOOT + cycle + (failure,), True, 1))
    banners = ("Booting Linux on physical CPU 0x0000000000 [0x412fd050]",
               "Linux version 6.12.81-4k-g8a69376da734")
    cases.append((banners + BOOT + cycle, True, 0))
    for banner in banners:
        cases.append((BOOT + (banner,), False, 2))
        cases.append((cycle + (banner,), True, 2))
        cases.append((BOOT[:3] + (banner,) + BOOT[3:], False, 2))
    for origin, message in (
            ("ipa-wan ipa3_handle_indication_req:187", "send response for Indication register failed"),
            ("ipa-wan ipa3_handle_indication_req:145", "send indication failed"),
            ("ipa ipa3_qmi_service_init_worker:2497", "Adding Q6 Svc failed")):
        failure = f"{origin} {message}"
        cases.append((BOOT + (failure,), False, 1))
        cases.append((cycle + banners + (failure,), True, 1))
        cases.append((cycle + ("unrelated: " + message,), True, 0))
    reg = "ipa-wan wwan_register_driver:4108 rmnet_ipa driver register fail rc="
    for seq, restart in ((BOOT, False), (cycle, True)):
        cases.extend([
            (seq + (reg + "-5",), restart, 1),
            ((reg.replace("4108", "17") + "-517",) + seq, restart, 1),
            (seq + banners + (reg + "-19",), restart, 1),
            (seq + (reg + "-",), restart, 2),
            (seq + (reg + "0",), restart, 2),
            (seq + (reg.replace("wwan_register_driver", "other_driver") + "-5",), restart, 0),
            (seq + (reg.replace("rmnet_ipa", "other") + "-5",), restart, 0),
            (seq + ("ipa-wan wwan_register_driver:4108 rmnet_ipa driver registered",), restart, 0),
        ])
    tests = [([f"[ {i}.000000] {e}" for i, e in enumerate(events)], restart, want)
             for events, restart, want in cases]
    for events, restart in ((BOOT, False), (cycle, True)):
        logs = [f"[ {i}.000000] {e}" for i, e in enumerate(events, 10)]
        clipped = ["[    0.000123] early console initialized"]
        tests.append((logs + clipped, restart, 2))
        tests.append((logs[:2] + clipped + logs[2:], restart, 2))
        tests.append((logs + clipped + ["[ 1.000000] Q6 INIT failed rc=-110"], restart, 1))
        # Unrelated messages can arrive out of order above the marker time.
        tests.append((logs + ["[ 21.000000] unrelated", "[ 19.000000] other"], restart, 0))
    errors = []
    for n, (lines, restart, want) in enumerate(tests, 1):
        got = check(lines, restart)
        if got[0] != want:
            errors.append(f"case {n} expected {want} got {got}")
    if errors:
        raise SystemExit("\n".join(errors))
    print(f"PASS {len(tests)} synthetic marker cases")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--restart", action="store_true", help="require a full MPSS restart")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("folders", nargs="*", type=Path)
    args = parser.parse_args()
    if args.selftest:
        selftest()
    elif not args.folders:
        parser.error("supply a saved phonelogs directory")
    results = set()
    for folder in args.folders:
        status, detail = inspect(folder, args.restart)
        results.add(status)
        print(("PASS", "FAIL", "INCOMPLETE")[status], folder.name, detail)
    sys.exit(1 if 1 in results else 2 if 2 in results else 0)
