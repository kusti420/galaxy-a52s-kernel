"""Compile the actual battery ADC retry and sample filter with scripted IIO."""
from pathlib import Path
import subprocess
import tempfile

base = Path(__file__).resolve().parent / 'src/battery/common'
source = (base / 'sec_adc.c').read_text()
limit = next(line for line in (base / 'sec_adc.h').read_text().splitlines()
             if line.startswith('#define RETRY_CNT '))
code = r"""
#include <stdbool.h>
#include <stdio.h>
#define SEC_BAT_ADC_CHANNEL_NUM 16
#define SEC_BATTERY_ADC_RAW 1
#define iio_channel_get(d,n) NULL
#define IS_ERR_OR_NULL(x) 1
#define mutex_lock(x)
#define mutex_unlock(x)
#define pr_err(...)
#define pr_debug(...)
struct device;
static int calls, success, sample, type, fault, bad;
static int readadc(int raw, int *out) {
    if (type != raw) bad++;
    if (++calls % success == 0) {
        *out = sample;
        return raw;
    }
    if (fault == 1) *out = 777;
    if (fault == 2) { *out = -1; return 0; }
    return -5;
}
#define iio_read_channel_processed(c,a) readadc(0,a)
#define iio_read_channel_raw(c,a) readadc(1,a)
""" + limit + '\n' + source[source.index('struct adc_list {'):source.index('EXPORT_SYMBOL(sec_bat_get_adc_data)')].replace('static DEFINE_MUTEX(adclock);','') + r"""
static void check(int attempt, int value, int expected, int n) {
    calls = 0;
    success = attempt;
    sample = value;
    int result = sec_bat_get_adc_data(NULL, 2, 5, type);
    if (calls != n || result != expected ||
        (expected >= 0 && batt_adc_list[2].prev_value != expected)) {
        printf("raw=%d fault=%d attempt=%d calls=%d filtered=%d cache=%d expected=%d\n",
               type, fault, attempt, calls, result, batt_adc_list[2].prev_value, expected);
        bad++;
    }
}
int main(void) {
    adc_init_count = 1;
    struct adc_list empty = {.is_used = true};
    for (type=0; type<=1; type++) {
        for (fault=0; fault<3; fault++) {
            batt_adc_list[2] = empty;
            check(99, 0, -1, 3);
            for (int pos=1; pos<=3; pos++) {
                check(1, 900, 900, 5);
                check(pos, 1400, 1400, 5*pos);
                check(99, 0, 1400, 15);
            }
            check(3, 0, 0, 15);
            check(99, 0, 0, 15);
            batt_adc_list[2].is_used = false;
            check(1, 100, -1, 0);
        }
    }
    printf("78 filtered cases, failures=%d\n", bad);
    return bad != 0;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / 'adc'
    subprocess.run(['cc', '-x', 'c', '-', '-o', exe], input=code, text=True, check=True)
    subprocess.run([exe], check=True)
