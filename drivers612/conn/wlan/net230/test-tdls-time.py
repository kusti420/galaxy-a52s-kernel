"""Compile the WMA data ACK gate and exercise ordinary and wrapping time."""
from pathlib import Path
import subprocess
import sys
import tempfile

src = Path(sys.argv[1]).read_text()
start = src.index("unsigned long curr_timestamp =", src.index("if (frmType == TXRX_FRM_802_11_DATA) {"))
gate = src[start:src.index("/* Take out 802.11 header", start)]
save = src[src.index("wma_handle->umac_data_ota_ack_cb = tx_frm_ota_comp_cb;", start):
           src.index("wma_handle->last_umac_data_nbuf = skb;", start)]
code = """
#include <stdio.h>
#include <stdint.h>
static unsigned long clock_ticks;
#define qdf_system_ticks() clock_ticks
#define qdf_system_msecs_to_ticks(ms) ((ms) / 4UL)
#define qdf_mc_timer_get_system_ticks() ((uint32_t)(clock_ticks * 4) / 10)
#define wma_err(...)
#define cds_packet_free(p) ((void)0)
#define QDF_STATUS_E_FAILURE 0
struct state {
    int umac_data_ota_ack_cb;
    unsigned long last_umac_data_ota_timestamp;
};
static int send(struct state *wma_handle, int tx_frm_ota_comp_cb) {
""" + gate + save + """
    return 1;
}
int main(void) {
    unsigned failures = 0, checks = 0;
    unsigned long starts[] = { -75000UL, -5000UL, -250UL, -1UL, 0, 1000, 1073741574UL };
    unsigned long waits[] = { 0, 250, 499, 500, 501, 750 };
    for (unsigned i = 0; i < sizeof starts / sizeof *starts; ++i) {
        for (unsigned j = 0; j < sizeof waits / sizeof *waits; ++j) {
            struct state s = {0};
            clock_ticks = starts[i];
            failures += send(&s, 0);
            failures += !send(&s, 1);
            failures += !s.umac_data_ota_ack_cb;
            clock_ticks += waits[j];
            failures += send(&s, 1) != (waits[j] >= 500);
            s.umac_data_ota_ack_cb = 0; /* simulate normal completion */
            failures += !send(&s, 1);
            checks += 5;
        }
    }
    printf("%u/%u ACK gate checks failed at HZ=250\\n", failures, checks);
    return failures != 0;
}
"""
with tempfile.TemporaryDirectory() as d:
    exe = Path(d) / 'gate'
    subprocess.run(['cc', '-Wall', '-Werror', '-x', 'c', '-', '-o', exe],
                   input=code, text=True, check=True)
    sys.exit(subprocess.run([exe]).returncode)
