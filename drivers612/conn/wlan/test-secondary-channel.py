#!/usr/bin/env python3
"""An access point with 80 MHz whose HT information names the wrong secondary channel is not joined with 20 MHz.

Runs the real choice of the 40 MHz pair. On 5 GHz the pair follows from the primary channel, so the right offset is known.
Everything else stays: a pair which the rules do not allow, or a contradiction without 80 MHz, still gives 20 MHz.
Then the same with planted mistakes, each of them has to be found.
Usage: test-secondary-channel.py SRC (the built source: bsp612/round/wlan/source.sh)
"""
import re, subprocess, sys, tempfile
from pathlib import Path

text = (Path(sys.argv[1]) / "qcacld-3.0/core/mac/src/sys/legacy/src/utils/src/parser_api.c").read_text(errors="replace")
function = re.search(r"^ePhyChanBondState wlan_get_cb_mode\([^;{]*\)\n\{\n.*?^\}\n", text, re.M | re.S)[0]

HARNESS = r'''
#include <stdio.h>
#include <stdint.h>
#include <stdbool.h>
typedef uint32_t qdf_freq_t;
typedef enum { PHY_SINGLE_CHANNEL_CENTERED, PHY_DOUBLE_CHANNEL_LOW_PRIMARY, PHY_DOUBLE_CHANNEL_HIGH_PRIMARY = 3 } ePhyChanBondState;
enum { CH_WIDTH_20MHZ, CH_WIDTH_40MHZ };
enum { WNI_CFG_CHANNEL_BONDING_MODE_DISABLE, eHT_CHANNEL_WIDTH_20MHZ = 0, eHT_CHANNEL_WIDTH_40MHZ = 1 };
enum { MLME_DOT11_MODE_11A = 1, MLME_DOT11_MODE_11G, MLME_DOT11_MODE_11B, MLME_DOT11_MODE_11AX, WLAN_CRYPTO_CIPHER_TKIP = 1 };
#define SEC_CHANNEL_OFFSET 20
struct ch_params { int ch_width, sec_ch_offset; };
struct wlan_crypto_params { int ucastcipherset; };
struct mac_context { void *pdev; };
struct pe_session { int dot11mode; void *vdev; };
typedef struct { struct { bool present; int supportedChannelWidthSet; } HTCaps;
	struct { bool present; int recommendedTxWidthSet, secondaryChannelOffset; } HTInfo;
	struct { bool present; } VHTCaps; struct { bool present; int chanWidth; } VHTOperation; } tDot11fBeaconIEs;
static int max_width;
#define lim_get_cb_mode_for_freq(m, s, f) 1
#define wlan_crypto_vdev_get_crypto_params(v) NULL
#define QDF_HAS_PARAM(a, b) 0
#define pe_debug(...) ((void)0)
#define pe_err(...) ((void)0)
#define WLAN_REG_IS_5GHZ_CH_FREQ(f) ((f) >= 5180 && (f) <= 5885)
/* reg_services_common.c: on 5 GHz the pair comes from the table, whatever secondary channel is passed; on 2.4 GHz it is used */
static void wlan_reg_set_channel_params_for_freq(void *p, qdf_freq_t f, qdf_freq_t sec, struct ch_params *c)
{
	c->ch_width = max_width;
	if (max_width == CH_WIDTH_20MHZ) { c->sec_ch_offset = 0; return; }
	if (f < 5000) c->sec_ch_offset = sec > f ? 1 : 3;
	else c->sec_ch_offset = ((f - (f >= 5745 ? 5745 : 5180)) / 20) % 2 ? 3 : 1;
}
@FUNCTION@
int main(void)
{
	static const int freq[] = { 2437, 5180, 5200, 5220, 5240, 5500, 5520, 5745, 5765 };
	struct mac_context mac = { 0 };
	struct pe_session s = { MLME_DOT11_MODE_11AX };
	int bad = 0, n = 0;

	for (int i = 0; i < 9; i++)
		for (int off = 0; off < 4; off++)
			for (int vht = 0; vht < 3; vht++)
				for (max_width = 0; max_width < 2; max_width++) {
					struct ch_params c = { 0 };
					tDot11fBeaconIEs ie = { { true, 1 }, { true, 1, off }, { vht > 0 }, { vht > 0, vht == 2 } };
					int want, got;

					if (off == 2)
						continue;
					wlan_reg_set_channel_params_for_freq(NULL, freq[i], off == 1 ? freq[i] + 20 : freq[i] - 20, &c);
					want = !off || !max_width ? 0 : off == c.sec_ch_offset || (vht == 2 && freq[i] > 5000) ? c.sec_ch_offset : 0;
					got = wlan_get_cb_mode(&mac, freq[i], &ie, &s);
					n++;
					if (got != want && bad++ < 4)
						printf("FAIL %d MHz, AP offset %d, VHT %s, allowed %d MHz: offset %d instead of %d\n", freq[i], off,
						       vht == 2 ? "80" : vht ? "20/40" : "no", 20 << max_width, got, want);
				}
	printf("SUMMARY cases=%d wrong=%d\n", n, bad);
	return bad != 0;
}
'''


def run(text):
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "t.c").write_text(HARNESS.replace("@FUNCTION@", text))
        subprocess.run(["gcc", "-std=gnu11", "-O1", "-fsanitize=undefined", "-fno-sanitize-recover=all", "-w", t + "/t.c", "-o", t + "/t"],
                       check=True)
        p = subprocess.run([t + "/t"], capture_output=True, text=True, timeout=60)
    assert p.returncode in (0, 1) and "SUMMARY" in p.stdout, p.stdout + p.stderr
    return p.returncode, p.stdout


rc, out = run(function)
print(out, end="")
if rc:
    sys.exit("the width of the access point is not used")
mistakes = {
    "the wrong offset is taken over": ("return ch_params.sec_ch_offset;", "return cb_mode;"),
    "a pair which is not allowed is used": ("ch_params.ch_width == CH_WIDTH_40MHZ &&", "(ch_params.sec_ch_offset = cb_mode) &&"),
    "an access point without 80 MHz": ("ie_struct->VHTOperation.chanWidth", "1"),
    "the contradiction still means 20 MHz": ("ie_struct->VHTOperation.chanWidth", "0"),
}
for name, (old, new) in mistakes.items():
    assert function.count(old) == 1, name
    rc, out = run(function.replace(old, new))
    print(f"{'found' if rc else 'MISSED'}: {name}")
    if not rc:
        sys.exit(1)
print("ok")
