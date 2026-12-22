"""Inject SM5714 gauge faults into the actual battery-health routines."""
from pathlib import Path
import subprocess
import tempfile

source = (Path(__file__).parent / "src/battery/fuelgauge/sm5714_fuelgauge/sm5714_fuelgauge.c").read_text()


def routine(signature):
    start = source.rindex(signature)
    return source[start:source.index("\n}", start) + 2]


stub = """
#include <stdio.h>
#include <stdbool.h>
struct sm5714_fuelgauge_data {struct {int soh, temperature, temp_std;} info;};
enum {SM5714_FG_ADDR_SRAM_AGING_RATE_FILT, SM5714_FG_ADDR_SRAM_USER_RESERV_2,
      SM5714_FG_ADDR_SRAM_SOC_CYCLE};
static int ram[3], writes, fault;
#define sm5714_fg_read_sram(f,i) ram[i]
static int sm5714_fg_write_sram(struct sm5714_fuelgauge_data *f, int i, int x) {
    writes++;
    if (fault == 1) return -1;
    if (!fault) ram[i] = x;
    return 1;
}
#define pr_info(...)
#define pr_err(...)
"""
cases = r"""
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL %s\n", #x); failures++; } } while (0)
int main(void) {
    struct sm5714_fuelgauge_data f = {{0, 250, 25}};
    int failures = 0;
    ram[1] = -1;
    sm5714_asoc_init(&f);
    CHECK(f.info.soh == -1 && !writes);
    ram[1] = 82;
    ram[0] = 2048;
    CHECK(sm5714_get_asoc(&f) == 82 && !writes);
    for (int i = 0; i < 3; i++) {
        f.info.soh = 82;
        ram[0] = 1600;
        ram[1] = 82;
        ram[2] = 16;
        ram[i] = -1;
        writes = 0;
        CHECK(sm5714_get_asoc(&f) == 82 && !writes);
    }
    for (fault = 1; fault <= 2; fault++) {
        f.info.soh = 82;
        ram[1] = 82;
        ram[2] = 16;
        writes = 0;
        CHECK(sm5714_get_asoc(&f) == 82 && writes == 1 && ram[1] == 82);
        f.info.soh = 0;
        ram[1] = 0;
        sm5714_asoc_init(&f);
        CHECK(f.info.soh == -1);
    }
    fault = 0;
    ram[0] = 2048;
    CHECK(sm5714_get_asoc(&f) == 100 && ram[1] == 100);
    ram[0] = 1600;
    ram[1] = 82;
    writes = 0;
    CHECK(sm5714_get_asoc(&f) == 81 && ram[1] == (128 | 81) && writes == 1);
    CHECK(sm5714_get_asoc(&f) == 81 && writes == 1);
    printf("ASOC fault and recovery failures: %d\n", failures);
    return failures != 0;
}
"""
store = "static bool sm5714_store_asoc("
code = "\n".join((stub, routine(store) if store in source else "",
                  routine("static void sm5714_asoc_init("),
                  routine("static int sm5714_get_asoc("), cases))
with tempfile.TemporaryDirectory() as work:
    binary = Path(work) / "asoc"
    subprocess.run(["cc", "-Wall", "-fsanitize=undefined", "-x", "c", "-", "-o", binary],
                   input=code, text=True, check=True)
    raise SystemExit(subprocess.run([binary]).returncode)
