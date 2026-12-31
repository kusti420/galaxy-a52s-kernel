#!/usr/bin/env python3
"""Check both optional diagnostic readers in the prepared qcacld source."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


def extract(source, name):
    text = source.read_text()
    match = re.search(rf"^(?:void|QDF_STATUS) {name}\(struct dp_soc \*soc\)\n\{{"
                      r".*?^\}", text, re.MULTILINE | re.DOTALL)
    if not match:
        raise SystemExit(f"Missing prepared definition: {name}")
    return match.group()


def require_optional_reader(body, table, diagnostic):
    availability = re.search(rf"if\s*\(!{table}\)\s*\{{[^}}]*\breturn\b[^}}]*\}}", body)
    first_field = re.search(rf"\b{table}\s*->", body)
    if not availability or not first_field or first_field.start() < availability.end():
        return f"{diagnostic} reads optional table fields before checking attachment"
    return None


PREAMBLE = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdarg.h>
#include <stdint.h>
#include <string.h>

typedef void *hal_soc_handle_t;
typedef int QDF_STATUS;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_NOSUPPORT };
struct hal_soc { int hif_handle; };
struct dp_fisa_rx_sw_ft {
    bool is_populated, is_flow_udp;
    int cmem_offset, rx_flow_tuple_info, flow_id, napi_id, aggr_count, flush_count;
    unsigned long long bytes_aggregated;
};
struct dp_rx_fst {
    bool fst_in_cmem;
    uint8_t *base;
    void *hal_rx_fst;
    int max_entries, add_flow_count, del_flow_count, hash_collision_cnt;
};
struct dp_soc { hal_soc_handle_t hal_soc; struct dp_rx_fst *rx_fst; };
#define DP_TUPLE_STR_LEN 512
static unsigned reports, unavailable, dram, cmem, wake, release, tuples;
static void dp_info(const char *format, ...)
{
    if (strstr(format, "unavailable"))
        ++unavailable;
    ++reports;
}
#define dp_err(...) assert(false)
#define qdf_check_state_before_panic(...) assert(false)
#define qdf_do_div(amount, count) ((amount) / (count))
static void hal_rx_dump_fse_table(void *fst)
{
    assert(fst);
    ++dram;
}
static void hal_rx_dump_cmem_fse(hal_soc_handle_t hal, int offset, int index)
{
    assert(hal && offset == 24 + index);
    ++cmem;
}
static int hif_force_wake_request(int hif)
{
    assert(hif == 1);
    ++wake;
    return 0;
}
static int hif_force_wake_release(int hif)
{
    assert(hif == 1);
    ++release;
    return 0;
}
static void print_flow_tuple(int *tuple, char *out, unsigned size)
{
    assert(*tuple == 42 && size == DP_TUPLE_STR_LEN);
    strcpy(out, "tuple");
    ++tuples;
}
"""

CASES = r"""
int main(void)
{
    struct hal_soc hal = {.hif_handle = 1};
    struct dp_soc soc = {.hal_soc = &hal};

    dp_rx_dump_fisa_table(&soc);
    assert(dp_rx_dump_fisa_stats(&soc) == QDF_STATUS_E_NOSUPPORT);
    assert(reports == 2 && unavailable == 2);
    assert(!dram && !cmem && !wake && !release && !tuples);

    struct dp_fisa_rx_sw_ft entries[2] = {
        {.is_populated = true, .cmem_offset = 24, .rx_flow_tuple_info = 42,
         .bytes_aggregated = 256, .flush_count = 2},
        {.cmem_offset = 25},
    };
    struct dp_rx_fst fst = {
        .base = (uint8_t *)entries, .hal_rx_fst = &hal, .max_entries = 2,
    };
    soc.rx_fst = &fst;

    dp_rx_dump_fisa_table(&soc);
    assert(dram == 1 && !cmem && !wake && !release);

    fst.fst_in_cmem = true;
    dp_rx_dump_fisa_table(&soc);
    assert(dram == 1 && cmem == 2 && wake == 1 && release == 1);

    assert(dp_rx_dump_fisa_stats(&soc) == QDF_STATUS_SUCCESS);
    assert(reports == 4 && unavailable == 2 && tuples == 1);
    return 0;
}
"""


def main():
    root = Path(sys.argv[1]) / "qcacld-3.0/core/dp/txrx3.0"
    table = extract(root / "dp_rx_fst.c", "dp_rx_dump_fisa_table")
    stats = extract(root / "dp_fisa_rx.c", "dp_rx_dump_fisa_stats")
    errors = [require_optional_reader(table, "fst", "table dump"),
              require_optional_reader(stats, "rx_fst", "statistics dump")]
    if any(errors):
        sys.exit("\n".join(f"FAIL: {error}" for error in errors if error))
    with tempfile.TemporaryDirectory(prefix="fisa-readers-") as directory:
        source = Path(directory) / "readers.c"
        binary = Path(directory) / "readers"
        source.write_text("\n".join((PREAMBLE, table, stats, CASES)))
        subprocess.run([os.environ.get("CC", "cc"), "-std=gnu11", "-Wall", "-Wextra",
                        "-Werror", str(source), "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True)
    print("PASS: missing table, DRAM table, CMEM table and populated flow statistics")


if __name__ == "__main__":
    main()
