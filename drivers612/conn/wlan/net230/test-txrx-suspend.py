"""Replay dp_txrx_suspend/resume from staged sources: a refused suspend must leave nothing suspended."""
from pathlib import Path
import subprocess
import sys
import tempfile

src = Path(sys.argv[1]).read_text()


def body(name):
    start = src.index("static inline QDF_STATUS %s(ol_txrx_soc_handle soc)\n{\n\tstruct" % name)
    return src[start:src.index("\n}\n", start) + 3]


code = r"""
#include <stdio.h>
#include <stdbool.h>
#include <stddef.h>
typedef int QDF_STATUS;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_INVAL, QDF_STATUS_E_FAULT, QDF_STATUS_E_TIMEOUT };
#define QDF_IS_STATUS_ERROR(s) ((s) != QDF_STATUS_SUCCESS)
typedef struct soc { int id; } *ol_txrx_soc_handle;
struct dp_rx_refill_thread { bool enabled, suspended; };
struct dp_rx_tm_handle { bool suspended; };
struct dp_txrx_handle { struct dp_rx_refill_thread refill_thread; struct dp_rx_tm_handle rx_tm_hdl; } h;
static bool tx_pause, fail_refill, fail_rx;
#define cdp_soc_get_dp_txrx_handle(s) (&h)
#define cdp_set_tx_pause(s, v) (tx_pause = (v))
/* The real helpers resume themselves when their wait fails (dp_rx_thread.c suspend_fail). */
static QDF_STATUS dp_rx_refill_thread_suspend(struct dp_rx_refill_thread *t)
{ t->suspended = !fail_refill; return fail_refill ? QDF_STATUS_E_TIMEOUT : 0; }
static QDF_STATUS dp_rx_refill_thread_resume(struct dp_rx_refill_thread *t)
{ t->suspended = false; return 0; }
static QDF_STATUS dp_rx_tm_suspend(struct dp_rx_tm_handle *t)
{ t->suspended = !fail_rx; return fail_rx ? QDF_STATUS_E_TIMEOUT : 0; }
static QDF_STATUS dp_rx_tm_resume(struct dp_rx_tm_handle *t)
{ t->suspended = false; return 0; }
""" + body("dp_txrx_resume") + body("dp_txrx_suspend") + r"""
int main(void)
{
	struct soc s = {0};
	int bad = 0, total = 0;

	for (int enabled = 0; enabled < 2; enabled++)
	for (int refill = 0; refill <= enabled; refill++)
	for (int rx = 0; rx < 2; rx++) {
		h = (struct dp_txrx_handle){ .refill_thread.enabled = enabled };
		tx_pause = false;
		fail_refill = refill;
		fail_rx = rx;
		QDF_STATUS ret = dp_txrx_suspend(&s);
		bool refused = refill || rx, ok = (ret != 0) == refused;

		if (refused)
			ok &= !tx_pause && !h.refill_thread.suspended && !h.rx_tm_hdl.suspended;
		else {
			ok &= tx_pause && h.rx_tm_hdl.suspended && h.refill_thread.suspended == enabled;
			ok &= !dp_txrx_resume(&s) && !tx_pause &&
			      !h.refill_thread.suspended && !h.rx_tm_hdl.suspended;
		}
		printf("refill_enabled=%d refill_fail=%d rx_fail=%d ret=%d tx_pause=%d %s\n",
		       enabled, refill, rx, ret, tx_pause, ok ? "ok" : "LEFT SUSPENDED");
		total++;
		bad += !ok;
	}
	printf("%d/%d suspend outcomes unbalanced\n", bad, total);
	return !!bad;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "txrx"
    subprocess.run(["cc", "-std=c11", "-Wall", "-Werror", "-x", "c", "-o", exe, "-"],
                   input=code, text=True, check=True)
    sys.exit(subprocess.run([exe]).returncode)
