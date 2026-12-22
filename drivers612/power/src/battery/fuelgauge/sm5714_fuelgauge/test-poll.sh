#!/bin/sh
# Host regression for debug-only traffic. Stub normal sampling, count bus
# calls from the actual CAPACITY preamble and explicit sysfs reads.
set -eu
cd "$(dirname "$0")"
src=${1:-sm5714_fuelgauge.c}
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
for required in 'sm5714_FG_ATTR(data)' 'sm5714_FG_ATTR(data_sram)' \
    'ret = sm5714_fg_create_attrs(&fuelgauge->psy_fg->dev)' \
    'sm5714_abnormal_reset_check(fuelgauge)' 'sm5714_fg_fuelalert_init(fuelgauge,'; do
    grep -Fq "$required" "$src"
done
{
cat <<'C'
#include <stdio.h>
#include <string.h>
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#define ARRAY_SIZE(x) (sizeof(x)/sizeof(*x))
#define pr_info(...) ((void)0)
#define mutex_lock(x) ((void)0)
#define mutex_unlock(x) ((void)0)
#define SM5714_FG_REG_SRAM_RADDR 256
#define SM5714_FG_REG_SRAM_RDATA 257
#define PAGE_SIZE 4096
#define scnprintf snprintf
enum { POWER_SUPPLY_PROP_CAPACITY, CHIP_ID, DATA, DATA_1, DATA_SRAM, DATA_SRAM_1 };
struct sm5714_fuelgauge_data { int i2c, read_reg, read_sram_reg; };
static int regs, writes, reads, verify, samples, checks;
#define sm5714_update_all_value(g) (++samples)
#define sm5714_fuel_gauge_abnormal_reg_check(g) (++checks)
C
sed -n '/^static int sm5714_regs\[\]/,/^};/p; /^static int sm5714_srams\[\]/,/^};/p' "$src"
cat <<'C'
static int sm5714_write_word(int dev, int reg, int addr)
{
    assert(reg == SM5714_FG_REG_SRAM_RADDR);
    assert(writes < 140 && addr == sm5714_srams[writes]);
    ++writes;
    return 0;
}
static int sm5714_read_word(int dev, int reg)
{
    if (reg == SM5714_FG_REG_SRAM_RADDR) {
        assert(verify < reads);
        return sm5714_srams[verify++];
    }
    if (reg == SM5714_FG_REG_SRAM_RDATA) {
        assert(reads < writes);
        return sm5714_srams[reads++];
    }
    assert(regs < 14 && reg == sm5714_regs[regs++]);
    return reg;
}
C
sed -n '/^static int sm5714_fg_read_sram(.*)$/,/^}/p' "$src"
echo '#ifndef CONFIG_SEC_FACTORY'
sed -n '/^static int sm5714_fg_debug_print;/p; /^static void sm5714_dump_all(.*)$/,/^}/p' "$src"
echo '#endif'
cat <<'C'
static void poll(struct sm5714_fuelgauge_data *fuelgauge)
{
    switch (POWER_SUPPLY_PROP_CAPACITY) {
C
sed -n '/case POWER_SUPPLY_PROP_CAPACITY:/,$ { p; /^#endif/q; }' "$src"
cat <<'C'
    }
}
static int show(struct sm5714_fuelgauge_data *fuelgauge, int offset, char *buf)
{
    int i = 0;
    unsigned short data;
    unsigned char addr;
C
sed -n '/^ssize_t sm5714_fg_show_attrs(/,/^}/ { /switch (offset)/,/^}/p; }' "$src"
cat <<'C'
int main(void)
{
    struct sm5714_fuelgauge_data g = {0};
    char buf[PAGE_SIZE];
    int i, extra;
    assert(ARRAY_SIZE(sm5714_regs) == 14 && ARRAY_SIZE(sm5714_srams) == 140);
    for (i = 0; i < 5; ++i)
        poll(&g);
    extra = regs + writes + reads + verify;
    printf("5 samples=%d factory_checks=%d extra=%d (%d reg %d writes %d SRAM)\n",
           samples, checks, extra, regs, writes, reads);
    assert(samples == 5);
    regs = writes = reads = verify = 0;
    assert(show(&g, DATA, buf) == 14 * 13 + 1);
    assert(show(&g, DATA_SRAM, buf) == 140 * 13 + 1);
    assert(regs == 14 && writes == 140 && reads == 140);
#ifdef CONFIG_SEC_FACTORY
    assert(checks == 5 && verify == 140);
#else
    assert(!checks && !verify);
#endif
    puts("explicit data=14 data_sram=140 in order");
    return extra != 0;
}
C
} >"$d/test.c"
cc -std=c11 -Wall -Werror -DCONFIG_SEC_FACTORY "$d/test.c" -o "$d/test"
"$d/test"
cc -std=c11 -Wall -Werror "$d/test.c" -o "$d/test"
"$d/test"
