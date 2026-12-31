#!/usr/bin/env python3
"""Registers of a sleeping chip are only touched after a force wake which waited as long as it says.

Runs the real functions of the source:
- the start of the modules: at every call after the first power save is enabled, a far register is written with the
  real hal_write32_mb(); the chip has to be awake,
- the real force wake with and without a pending signal; a chip which answers in time is not reported as dead, one which
  never answers is reported after the full time.
Then the same with planted mistakes, each of them has to be found.
Usage: test-force-wake.py SRC (the built source: net230/host.sh or bsp612/round/wlan/source.sh)
"""
import re, subprocess, sys, tempfile
from pathlib import Path

S = Path(sys.argv[1])


def fn(path, name, nth=0):
    text = (S / path).read_text(errors="replace")
    found = re.findall(r"^(?:static |inline )*\w[\w ]*[\n *]+" + name + r"\([^;{]*\)\n\{\n.*?^\}\n", text, re.M | re.S)
    assert len(found) > nth, name
    return found[nth]


C, HDD = "qca-wifi-host-cmn/", "qcacld-3.0/core/hdd/src/"
main = (S / HDD / "wlan_hdd_main.c").read_text(errors="replace")
features = fn(HDD + "wlan_hdd_main.c", "hdd_features_init")
start = re.search(r"\t\tret = hdd_configure_cds\(hdd_ctx\);\n.*?\n\t\tbreak;\n", main, re.S).group()
threads = (S / C / "qdf/linux/src/qdf_threads.c").read_text(errors="replace")
functions = "\n".join(
    [fn(C + "qdf/linux/src/qdf_threads.c", n) for n in ("qdf_sleep", "qdf_sleep_uninterruptible") if n + "(" in threads]
    + ["int hif_force_wake_release(struct hif_opaque_softc *hif_handle);\n"]
    + [fn(C + "hif/src/ipcie/if_ipci.c", n) for n in ("hif_force_wake_request", "hif_force_wake_release")]
    + [
       fn(C + "hal/wifi3.0/hal_api.h", "hal_write32_mb", 1),   # 0 is the one of the chips without force wake
       fn(C + "hal/wifi3.0/hal_srng.c", "hal_set_init_phase"), fn(C + "hif/src/hif_main.c", "hif_srng_init_phase"),
       fn(HDD + "wlan_hdd_driver_ops.c", "hdd_set_hif_init_phase"), features,
       "static int start_modules(struct hdd_context *hdd_ctx, struct hif_opaque_softc *hif_ctx)\n{\n\tint ret = 0;\n\n"
       "\tdo {\n" + start + "\t} while (0);\n\treturn ret;\nsched_disable:\n\treturn ret;\n}\n"])
# every other function of the start is a point at which registers may be touched
own = {"hdd_configure_cds", "hdd_set_idle_ps_config", "hdd_enable_power_management", "hdd_set_hif_init_phase",
       "cds_get_context", "ucfg_mlme_is_imps_enabled", "hdd_err", "hdd_warn", "hdd_debug", "hdd_enter", "hdd_exit",
       "QDF_IS_STATUS_SUCCESS", "QDF_IS_STATUS_ERROR", "hdd_features_init", "if", "while", "switch", "return", "sizeof"}
code = re.sub(r"/\*.*?\*/|\"[^\"]*\"", "", features + start, flags=re.S)
points = sorted(set(re.findall(r"\b([a-z]\w*)\(", code)) - own)
POINTS = "\n".join(f"#define {n}(...) point(\"{n}\")" for n in points)
fields = sorted(set(re.findall(r"hdd_ctx->(\w+)", code)) - {"psoc", "driver_status"})
names = sorted(set(re.findall(r"\b([A-Z][A-Z0-9_]{3,})\b(?!\()", code)) - {"QDF_MODULE_ID_HIF", "NULL"})
names = [n for n in names if n not in ("ENOENT", "EINVAL", "QDF_STATUS", "QDF_STATUS_SUCCESS")]

HARNESS = r'''
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include <stdbool.h>
#include <errno.h>
typedef int QDF_STATUS;
typedef long mac_handle_t;
typedef void *hal_soc_handle_t, *qdf_iomem_t;
#define __iomem
enum { QDF_STATUS_SUCCESS, @NAMES@ };
enum { QDF_MODULE_ID_HIF = 1 };
struct tx_power_limit { int txPower2g, txPower5g; };
struct hdd_context { void *psoc; int driver_status; long @FIELDS@; };
struct hif_opaque_softc;
struct hif_softc { struct { void *dev; } *qdf_dev; void *hal_soc; };
struct hif_ipci_softc { int stats; };
struct hal_soc { void *hif_handle; bool init_phase, use_register_windowing, static_window_map; char *dev_base_addr; };
#define MAPPED_REF_OFF 0xFE0
#define MAX_UNWINDOWED_ADDRESS 0x80000
#define WINDOW_START 0x80000
#define WINDOW_RANGE_MASK 0x7FFFF
#define FORCE_WAKE_DELAY_TIMEOUT_MS @TIMEOUT@
#define FORCE_WAKE_DELAY_MS @DELAY@
#define LOG(...) ((void)0)
#define hal_err_rl LOG
#define hal_err LOG
#define hif_err LOG
#define hif_err_rl LOG
#define hif_info LOG
#define QDF_TRACE LOG
#define hdd_err LOG
#define hdd_warn LOG
#define hdd_debug LOG
#define hdd_enter() ((void)0)
#define hdd_exit() ((void)0)
#define HIF_STATS_INC(a, b, c) ((void)0)
#define HIF_GET_SOFTC(x) ((struct hif_softc *)(x))
#define HIF_GET_IPCI_SOFTC(x) ((void *)(x))
#define TARGET_ACCESS_ALLOWED(x) true
#define ce_srng_based(x) true
#define hal_lock_reg_access(h, f) ((void)(f))
#define hal_unlock_reg_access(h, f) ((void)0)
#define hal_select_window_confirm(h, o) ((void)0)
#define hal_get_window_address(h, a) (a)
#define qdf_check_state_before_panic(a, b) ((void)0)
#define QDF_IS_STATUS_SUCCESS(s) (!(s))
#define QDF_IS_STATUS_ERROR(s) (!!(s))

static int now, signal_, irq, power_save, votes, answer_after, asked_at, lost, points_seen, failures, controls;
static bool imps_ini, has_hif = true;
static struct { void *dev; } qdev;
static char bar[8];
static struct hal_soc hal = { .init_phase = true, .dev_base_addr = bar };
static struct hif_softc hif = { (void *)&qdev, &hal };
static const char *lost_at;

#define in_interrupt() irq
#define qdf_in_interrupt() irq
static void msleep(int ms) { now += ms; }
static int msleep_interruptible(int ms) { if (signal_) return ms; now += ms; return 0; }
static void qdf_mdelay(int ms) { now += ms; }
static int pld_force_wake_request(void *d) { if (!votes++) asked_at = now; return 0; }
static int pld_force_wake_release(void *d) { votes--; return 0; }
static int pld_is_device_awake(void *d) { return votes && now - asked_at >= answer_after; }
static int wrote;
static void qdf_iowrite32(char *a, uint32_t v)
{ wrote++;
	if (power_save && !pld_is_device_awake(0)) { lost++; }
}
#define cds_get_context(i) (has_hif ? (void *)&hif : NULL)
#define ucfg_mlme_is_imps_enabled(p, v) (*(v) = imps_ini)
#define hdd_set_idle_ps_config(h, on) (power_save |= (on))
#define hdd_enable_power_management(h) (power_save = 1)
static int point(const char *name);
static int hdd_features_init(struct hdd_context *hdd_ctx);
#define hdd_configure_cds(h) (hdd_features_init(h) ? -EINVAL : point("configure"))
@POINTS@
@FUNCTIONS@

static int point(const char *name)
{
	int before = lost;

	points_seen++;
	hal_write32_mb(&hal, 0x1000, 1);
	if (lost != before && !lost_at)
		lost_at = name;
	return 0;
}

static void check(bool ok, const char *what) { controls++; if (!ok) { failures++; printf("FAIL %s\n", what); } }

int main(void)
{
	struct hdd_context h = { 0 };
	char what[160];
	int i, ret, t;

	for (i = 0; i < 2; i++) {
		hal.init_phase = true; hal.hif_handle = &hif;
		imps_ini = i; power_save = votes = lost = now = signal_ = irq = 0; lost_at = NULL; answer_after = 10;
		ret = start_modules(&h, (void *)&hif);
		check(!ret && power_save && !hal.init_phase && !votes, "the start of the modules does not finish");
		snprintf(what, sizeof(what), "start, IMPS %d: %d register writes to a sleeping chip, first at %s", i, lost,
			 lost_at ? lost_at : "-");
		check(!lost, what);
	}
	has_hif = false; hal.init_phase = true; power_save = 0;
	check(start_modules(&h, (void *)&hif) && !power_save, "power save is enabled without a bus");
	has_hif = true;

	hal.init_phase = false; power_save = 1;
	for (signal_ = 0; signal_ < 2; signal_++)
		for (irq = 0; irq < 2; irq++)
			for (i = 0; i < 4; i++) {
				answer_after = (int[]){ 0, 20, FORCE_WAKE_DELAY_TIMEOUT_MS - 50, 1 << 30 }[i];
				lost = votes = 0; t = now;
				wrote = 0; hal_write32_mb(&hal, 0x1000, 1); ret = wrote == 1;
				snprintf(what, sizeof(what), "signal %d, interrupt %d, answer after %d ms: %s", signal_, irq,
					 answer_after, i < 3 ? "register write dropped" : "given up too early");
				check(i < 3 ? ret && !lost && !votes :
				      !ret && !votes && now - t >= FORCE_WAKE_DELAY_TIMEOUT_MS, what);
			}
	printf("SUMMARY points=%d controls=%d failures=%d\n", points_seen, controls, failures);
	return failures != 0;
}
'''
ipci = "".join((S / C / "hif" / p).read_text(errors="replace") for p in ("src/ipcie/if_ipci.h", "src/ipcie/if_ipci.c"))
for key, name in ("@TIMEOUT@", "FORCE_WAKE_DELAY_TIMEOUT_MS"), ("@DELAY@", "FORCE_WAKE_DELAY_MS"):
    HARNESS = HARNESS.replace(key, re.search(r"#define\s+" + name + r"\s+(\d+)", ipci).group(1))
HARNESS = (HARNESS.replace("@NAMES@", ", ".join(names)).replace("@FIELDS@", ", ".join(fields or ["unused"]))
           .replace("@POINTS@", POINTS))


def run(text):
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "t.c").write_text(HARNESS.replace("@FUNCTIONS@", text))
        subprocess.run(["gcc", "-std=gnu11", "-O1", "-g", "-fsanitize=undefined", "-fno-sanitize-recover=all", "-w",
                        t + "/t.c", "-o", t + "/t"], check=True)
        p = subprocess.run([t + "/t"], capture_output=True, text=True, timeout=60)
    assert p.returncode in (0, 1) and "SUMMARY points=" in p.stdout, p.stdout + p.stderr
    return p.returncode, p.stdout


rc, out = run(functions)
print(out, end="")
if rc:
    sys.exit("a register of a sleeping chip is written, or the wait for it is too short")

reset = "\thdd_set_hif_init_phase(hif_ctx, false);\n"
idle = "\thdd_set_idle_ps_config(hdd_ctx, is_imps_enabled);\n"
sleep = "\t\t\tqdf_sleep_uninterruptible(FORCE_WAKE_DELAY_MS);\n"
mistakes = {
    "the init phase never ends": (reset, "\n"),
    "the init phase ends after the power save": (idle, idle + "\tpoint(\"late\");\n" + reset, reset, "\n"),
    "a signal ends the wait": (sleep, "\t\t\tqdf_sleep(FORCE_WAKE_DELAY_MS);\n"),
    "the wait is not counted": ("\t\ttimeout += FORCE_WAKE_DELAY_MS;\n", "\t\ttimeout += 100 * FORCE_WAKE_DELAY_MS;\n"),
}
for name, change in mistakes.items():
    text = functions
    assert functions.count(change[0]) == 1, name
    if len(change) == 4:
        text = text.replace(change[2], change[3])
    text = text.replace(change[0], change[1])
    rc, out = run(text)
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
