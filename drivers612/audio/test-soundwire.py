"""Compile the SoundWire module lifecycle with injected registration failures."""
from pathlib import Path
import subprocess
import tempfile

source = (Path(__file__).parent / "audio-kernel/soc/soundwire.c").read_text()
start = source.index("static void __exit soundwire_exit")
end = source.index("module_init(soundwire_init)", start)
decl = source[source.rindex("\n", 0, source.index("soundwire_dev")):source.index("struct bus_type soundwire_type =")]
code = r"""
#include <string.h>
#define __exit
#define __init
#define PTR_ERR(p) ((long)(p))
#define IS_ERR(p) (PTR_ERR(p) < 0)
struct device { const char *init_name; };
static struct device root;
static int soundwire_type, fail, buses, devices, errors;
static int bus_register(int *b) {
    if (fail == 1) return -1;
    buses++;
    return 0;
}
static void bus_unregister(int *b) {
    if (devices || buses != 1) errors++;
    buses--;
}
static struct device *root_device_register(const char *name) {
    if (strcmp(name, "soundwire") || buses != 1) errors++;
    if (fail == 2) return (struct device *)-2L;
    devices++;
    return &root;
}
static void root_device_unregister(struct device *d) {
    if (d != &root || devices != 1) errors++;
    devices--;
}
static int device_register(struct device *d) {
    if (fail == 2) return -2;
    devices++;
    return 0;
}
static void device_unregister(struct device *d) {
    /* The original static object has no release callback. */
    errors++;
    devices--;
}
""" + decl + source[start:end] + r"""
int main(void) {
    for (fail = 0; fail <= 2; fail++) {
        devices = buses = 0;
        int ret = soundwire_init();
        if (ret != -fail) errors++;
        if (!ret) soundwire_exit();
        if (devices || buses) errors++;
    }
    return errors;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = str(Path(tmp) / "test")
    subprocess.run(["cc", "-x", "c", "-", "-o", exe], input=code, text=True, check=True)
    subprocess.run([exe], check=True)
print("SoundWire unload and both registration failures passed")
