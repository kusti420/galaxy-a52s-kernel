#!/usr/bin/env python3
"""Exercise the runtime suspend unwind and the IPCI noirq gate from prepared WLAN source."""

import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile


def definition(path, name):
    matches = re.findall(
        rf"^(?:void|int) {name}\([^)]*\)\n\{{.*?^\}}",
        path.read_text(),
        re.MULTILINE | re.DOTALL,
    )
    if len(matches) != 1:
        raise SystemExit(f"{path}: expected one definition of {name}, found {len(matches)}")
    return matches[0]


FIXTURE = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#undef errno

struct hif_runtime_pm_ctx { int pm_dp_rx_busy; };
struct hif_softc {
    struct hif_runtime_pm_ctx rpm;
    bool monitor;
    int tasklets;
};
struct hif_opaque_softc { struct hif_softc scn; };

#define HIF_GET_SOFTC(ctx) (&(ctx)->scn)
#define GET_HIF_OPAQUE_HDL(scn) ((struct hif_opaque_softc *)(scn))
#define hif_bus_get_rpm_ctx(scn) (&(scn)->rpm)
#define qdf_atomic_set(ptr, value) (*(ptr) = (value))
#define QDF_BUG(assertion) assert(assertion)
#define hif_pm_runtime_set_monitor_wake_intr(ctx, value) (HIF_GET_SOFTC(ctx)->monitor = (value))
#define hif_pm_runtime_get_monitor_wake_intr(ctx) (HIF_GET_SOFTC(ctx)->monitor)
#define hif_get_num_active_tasklets(scn) ((scn)->tasklets)
#define hif_log_runtime_suspend_failure(ctx) ((void)(ctx))
#define hif_pm_runtime_mark_last_busy(ctx) ((void)(ctx))
#define hif_runtime_pm_set_state_resuming(scn) ((void)(scn))
#define hif_err(...) ((void)0)

static int bus_error, noirq_error, failures;
static bool monitor_at_on;
static unsigned on_calls;
static void hif_runtime_pm_set_state_on(struct hif_softc *scn)
{
    ++on_calls;
    monitor_at_on = scn->monitor;
}

int hif_ipci_bus_suspend_noirq(struct hif_softc *scn);
#define hif_bus_suspend(ctx) ((void)(ctx), bus_error)
#define hif_bus_resume(ctx) ((void)(ctx), 0)
#define hif_bus_resume_noirq(ctx) ((void)(ctx), 0)
#define hif_bus_suspend_noirq(ctx) (noirq_error ? noirq_error : hif_ipci_bus_suspend_noirq(HIF_GET_SOFTC(ctx)))
"""


CASES = r"""
static void check(const char *name, bool pass)
{
    printf("%s %s\n", pass ? "PASS" : "FAIL", name);
    failures += !pass;
}

int main(void)
{
    struct hif_opaque_softc hif = {0};
    struct hif_softc *scn = HIF_GET_SOFTC(&hif);

    scn->tasklets = 1;
    check("system suspend rejects pending CE work", hif_ipci_bus_suspend_noirq(scn) == -EBUSY);
    bus_error = -EBUSY;
    check("early bus refusal leaves monitoring off", hif_runtime_suspend(&hif) == -EBUSY && !scn->monitor);
    hif_process_runtime_suspend_failure(&hif);
    bus_error = 0;
    noirq_error = -EBUSY;
    check("noirq refusal disarms monitoring", hif_runtime_suspend(&hif) == -EBUSY && !scn->monitor);
    hif_process_runtime_suspend_failure(&hif);
    noirq_error = 0;

    check("runtime noirq takes the runtime wake path", hif_runtime_suspend(&hif) == 0 && scn->monitor);
    /* A PMO refusal after HIF suspend resumes the bus, then publishes failure. */
    check("late abort resumes the HIF bus", hif_runtime_resume(&hif) == 0);
    on_calls = 0;
    hif_process_runtime_suspend_failure(&hif);
    check("late abort disarms before HIF publishes ON once",
          on_calls == 1 && !monitor_at_on && !scn->monitor);
    check("system noirq rejects pending CE work after late abort", hif_ipci_bus_suspend_noirq(scn) == -EBUSY);
    scn->tasklets = 0;
    check("system noirq accepts an idle link after late abort", hif_ipci_bus_suspend_noirq(scn) == 0);

    check("next runtime suspend rearms monitoring", hif_runtime_suspend(&hif) == 0 && scn->monitor);
    hif_pre_runtime_resume(&hif);
    check("normal resume disarms monitoring", hif_runtime_resume(&hif) == 0 && !scn->monitor);
    return failures != 0;
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="prepared WLAN source directory")
    args = parser.parse_args()
    hif = args.source / "qca-wifi-host-cmn/hif/src"
    runtime = hif / "hif_runtime_pm.c"
    ipci = hif / "ipcie/if_ipci.c"
    definitions = [definition(runtime, name) for name in (
        "hif_process_runtime_suspend_failure", "hif_pre_runtime_resume",
        "hif_runtime_suspend", "hif_runtime_resume",
    )]
    definitions.append(definition(ipci, "hif_ipci_bus_suspend_noirq"))

    with tempfile.TemporaryDirectory(prefix="wifi-wake-monitor-") as temporary:
        source = Path(temporary) / "test.c"
        executable = source.with_suffix("")
        source.write_text("\n".join([FIXTURE, *definitions, CASES]))
        subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-Wall", "-Wextra", "-Werror",
                        str(source), "-o", str(executable)], check=True)
        return subprocess.run([str(executable)], check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
