#!/usr/bin/env python3
"""Run the real 3.5 mm jack detection code of Samsung 5.4 and of this tree on the same
simulated plugs.  usage: test-mbhc-parity.py [--tree AUDIO_DIR] [--ref 54_AUDIO] [-v]

Compiled from source: the whole wcd-mbhc-adc.c, wcd-mbhc-v2.h, find_plug_and_report,
initialise and start from wcd-mbhc-v2.c, and the machine driver's wcd_mbhc_cfg.  DT values
come from a52sxq-audio.dtsi.  Simulated (assumptions, not proof of hardware behaviour):
register file, ADC (raw = mV at 2.8 V bias / 12.5), mechanical switch (the insert irq fires
INSREM_DBNC after the tip contact, or after the ground contact with ground detection on),
jack reporting and the callbacks.  Exit 1 if any final jack state differs from 5.4."""
import argparse, re, subprocess, sys, tempfile
from pathlib import Path

here = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
ap.add_argument('--tree', type=Path, default=here)
ap.add_argument('--ref', type=Path,
                default=Path.home() / 'git/kernel_a52sxq_bone/techpack/audio')
ap.add_argument('-v', action='store_true')
a = ap.parse_args()

dtsi = (a.tree / 'a52sxq-audio.dtsi').read_text()
def dt(name):
    return int(re.search(rf'{name} = <(\d+)>', dtsi).group(1))
DT_BOOLS = re.findall(r'(qcom,msm-mbhc-[\w-]+) = <', dtsi)

def func(text, name):
    m = re.search(rf'^[A-Za-z][\w \t\*]*?\b{name}\([^;{{]*\)\s*\{{.*?^\}}', text, re.M | re.S)
    if not m:
        sys.exit(f'function {name} not found')
    return m.group(0) + '\n'

def strip_inc(text):
    return re.sub(r'^\s*#include.*$', '', text, flags=re.M)

PRELUDE = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
typedef uint8_t u8; typedef uint16_t u16; typedef uint32_t u32; typedef int8_t s8; typedef int16_t s16; typedef int32_t s32;
#define __packed __attribute__((packed))
#define __ARG_PLACEHOLDER_1 0,
#define __take_second_arg(__ignored, val, ...) val
#define __is_defined(x) ___is_defined(x)
#define ___is_defined(val) ____is_defined(__ARG_PLACEHOLDER_##val)
#define ____is_defined(arg1_or_junk) __take_second_arg(arg1_or_junk 1, 0)
#define IS_ENABLED(x) __is_defined(x)
#define EXPORT_SYMBOL(x)
#define MODULE_LICENSE(x)
#define MODULE_DESCRIPTION(x)
#define __stringify_1(x) #x
#define __stringify(x) __stringify_1(x)
#define pr_debug(...) do {} while (0)
#define pr_info(...) do {} while (0)
#define pr_err(...) do {} while (0)
#define pr_info_ratelimited(...) do {} while (0)
#define pr_err_ratelimited(...) do {} while (0)
#define dev_dbg(d, ...) do {} while (0)
#define dev_info(d, ...) do {} while (0)
#define dev_err(d, ...) do {} while (0)
#define WARN(c, ...) (c)
#define WARN_ON(c) (c)
#define WARN_ONCE(c, ...) (c)
typedef void *irq_handler_t;
static void *of_find_property(void *np, const char *n, int *l) { return NULL; }
#define BUG_ON(c) do {} while (0)
#define container_of(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
#define EINVAL 22
#define ETIMEDOUT 110
#define IRQ_HANDLED 1
#define IRQ_NONE 0
#define KEY_MEDIA 1
#define KEY_VOICECOMMAND 2
#define KEY_VOLUMEUP 3
#define KEY_VOLUMEDOWN 4
typedef int irqreturn_t;
struct work_struct { void (*func)(struct work_struct *); };
struct delayed_work { struct work_struct work; };
struct mutex { int x; }; struct completion { int x; }; struct notifier_block { void *notifier_call; int priority; };
typedef struct { int x; } wait_queue_head_t; typedef struct { int counter; } atomic_t;
struct device { void *of_node; }; struct device_node { int x; }; struct firmware { int x; };
struct snd_soc_card { struct device *dev; };
struct snd_soc_component { struct device *dev; struct snd_soc_card *card; };
struct snd_soc_jack { int x; }; struct power_supply { int x; }; struct snd_info_entry { int x; };
struct snd_card { int x; }; struct firmware_cal { void *data; size_t size; };
struct snd_soc_dapm_context { int x; };
enum snd_jack_types { SND_JACK_HEADPHONE = 1, SND_JACK_MICROPHONE = 2, SND_JACK_HEADSET = 3,
  SND_JACK_LINEOUT = 4, SND_JACK_MECHANICAL = 8, SND_JACK_VIDEOOUT = 16, SND_JACK_LINEIN = 32,
  SND_JACK_UNSUPPORTED = 64, SND_JACK_MICROPHONE2 = 128, SND_JACK_BTN_0 = 0x4000,
  SND_JACK_BTN_1 = 0x2000, SND_JACK_BTN_2 = 0x1000, SND_JACK_BTN_3 = 0x800,
  SND_JACK_BTN_4 = 0x400, SND_JACK_BTN_5 = 0x200, SND_JACK_BTN_6 = 0x100, SND_JACK_BTN_7 = 0x80 };
/* virtual time in ms */
static long now; static void advance(long ms);
#define jiffies ((unsigned long)now)
#define msecs_to_jiffies(x) ((unsigned long)(x))
#define usecs_to_jiffies(x) ((unsigned long)(x) / 1000)
#define time_after(a, b) ((long)((b) - (a)) < 0)
#define msleep(ms) advance(ms)
#define usleep_range(a, b) advance(((a) + 999) / 1000)
#define mutex_lock(x) do {} while (0)
#define mutex_unlock(x) do {} while (0)
#define mutex_is_locked(x) 1
#define reinit_completion(x) do {} while (0)
#define complete(x) do {} while (0)
#define wait_for_completion_timeout(x, t) 1
#define wait_event_timeout(q, c, t) 1
#define wait_event_interruptible_timeout(q, c, t) 1
#define wake_up(x) do {} while (0)
#define wake_up_interruptible(x) do {} while (0)
#define test_bit(n, p) 0
#define set_bit(n, p) do {} while (0)
#define clear_bit(n, p) do {} while (0)
#define test_and_clear_bit(n, p) 0
static struct work_struct *queued;
#define schedule_work(w) (queued = (w))
#define schedule_delayed_work(w, d) do {} while (0)
#define cancel_work_sync(w) 0
#define cancel_delayed_work_sync(w) 0
#define INIT_WORK(w, f) ((w)->func = (f))
static const char *dt_bools[] = { DT_BOOL_LIST };
static bool of_property_read_bool(void *np, const char *n) {
  for (unsigned i = 0; i < sizeof(dt_bools) / sizeof(*dt_bools); i++)
    if (!strcmp(n, dt_bools[i])) return true;
  return false; }
static void *of_parse_phandle(void *np, const char *n, int i) { return NULL; }
static int of_property_read_u32(void *np, const char *n, u32 *v) { return -22; }
#define fsa4480_reg_notifier(a, b) 0
'''

POST = r'''
/* ---- simulation ---- */
struct pt { long t; int mic, hph; };   /* mV at 2.8 V bias, from tip contact */
struct plug { const char *name; long gnd_at, unplug_at; struct pt p[4]; };
static const struct plug plugs[] = {
 /* name                          gnd  unplug   {t, mic, hph} ...                        */
 {"headphones",                     0, -1, {{0, 0, 0}}},
 {"CTIA 4-pole headset",            0, -1, {{0, 1700, 0}}},
 {"low-mic contact, 500 mV",        0, -1, {{0, 500, 0}}},
 {"OMTP headset (mic pin low)",     0, -1, {{0, 300, 250}}},
 {"OMTP headset (mic pin high)",    0, -1, {{0, 1200, 250}}},
 {"AV/aux cable, open mic",         0, -1, {{0, 3000, 150}}},
 {"AV/aux cable, loaded pins",      0, -1, {{0, 0, 150}}},
 {"high-impedance headphones",      0, -1, {{0, 0, 70}}},
 {"slow insert, headphones",      700, -1, {{0, 3000, 200}, {700, 0, 0}}},
 {"slow insert, headset",         700, -1, {{0, 3000, 200}, {700, 1700, 0}}},
 {"half insert, stays half",       -1, -1, {{0, 3000, 200}}},
 {"half, then full after 5 s",   5000, -1, {{0, 3000, 200}, {5000, 1700, 0}}},
 {"pins moving after irq, phones",   0, -1, {{0, 3000, 200}, {1500, 0, 0}}},
 {"pins moving after irq, headset",  0, -1, {{0, 0, 200}, {1500, 1700, 0}}},
 {"mic contact 800 ms late",         0, -1, {{0, 0, 0}, {800, 1700, 0}}},
 {"unplug during detection",        0, 560, {{0, 1700, 0}}},
 {"unplug headphones, in loop",     0, 900, {{0, 0, 0}}},
};
static const struct plug *cur; static long t0, unplug_abs; static int removed;
static struct wcd_mbhc M; static int regs[256]; static int gnd_det_on;
static char hist[256];
static void advance(long ms) {
  while (ms-- > 0) { now++;
    if (unplug_abs >= 0 && now >= unplug_abs && !removed) { removed = 1; M.hs_detect_work_stop = true; } }
}
static int raw_adc(void) {
  int i = 0; while (i < 3 && cur->p[i + 1].t && now - t0 >= cur->p[i + 1].t) i++;
  int mux = regs[WCD_MBHC_MUX_CTL];
  int mv = (mux == MUX_CTL_HPH_L || mux == MUX_CTL_HPH_R) ? cur->p[i].hph : cur->p[i].mic;
  if (removed) mv = 3187;
  return mv * 2 / 25 > 255 ? 255 : mv * 2 / 25;
}
static int reg_read(int f) {
  switch (f) {
  case WCD_MBHC_ADC_COMPLETE: return 1;
  case WCD_MBHC_ADC_RESULT: return raw_adc();
  case WCD_MBHC_MICB2_VOUT: return 36;             /* 1.0 V + 36 * 50 mV = 2.8 V */
  case WCD_MBHC_SWCH_LEVEL_REMOVE: return removed;
  default: return regs[f]; }
}
static void say(const char *s) { strcat(hist, *hist ? " > " : ""); strcat(hist, s); }
void wcd_mbhc_report_plug(struct wcd_mbhc *m, int ins, enum snd_jack_types t) {
  if (!ins) { m->current_plug = MBHC_PLUG_TYPE_NONE; say("removed"); return; }
  if (t == SND_JACK_HEADPHONE) { m->current_plug = MBHC_PLUG_TYPE_HEADPHONE; say("headphone"); }
  else if (t == SND_JACK_HEADSET) { m->current_plug = MBHC_PLUG_TYPE_HEADSET; say("headset"); }
  else if (t == SND_JACK_LINEOUT) { m->current_plug = MBHC_PLUG_TYPE_HIGH_HPH; say("lineout"); }
  else { m->current_plug = MBHC_PLUG_TYPE_GND_MIC_SWAP; say("unsupported"); }
}
static void nop_bool(struct snd_soc_component *c, bool b) {}
static int nop_micb(struct snd_soc_component *c, int n, int r) { return 0; }
static bool lock_sleep(struct wcd_mbhc *m, bool b) { return true; }
static bool pa_off(struct snd_soc_component *c) { return false; }
static bool micb_off(struct wcd_mbhc *m, int n) { return false; }
static void gnd_ctl(struct snd_soc_component *c, bool b) { gnd_det_on = b; }
static int thr_mic(struct snd_soc_component *c, int n, bool b) { return 0; }
static struct wcd_mbhc_cb CB = {
  .mbhc_bias = nop_bool, .lock_sleep = lock_sleep, .hph_pa_on_status = pa_off,
  .micbias_enable_status = micb_off, .mbhc_micbias_control = nop_micb,
  .mbhc_gnd_det_ctrl = gnd_ctl, .mbhc_micb_ctrl_thr_mic = thr_mic,
};
int main(void) {
  static struct device dev; static struct snd_soc_card card = { &dev };
  static struct snd_soc_component comp = { &dev, &card };
  static struct wcd_mbhc_register table[WCD_MBHC_REG_FUNC_MAX];
  for (int i = 0; i < WCD_MBHC_REG_FUNC_MAX; i++) table[i].reg = 1;
  for (unsigned n = 0; n < sizeof(plugs) / sizeof(*plugs); n++) {
    cur = &plugs[n]; now = 100000; removed = 0; unplug_abs = -1; queued = NULL; *hist = 0;
    memset(regs, 0, sizeof(regs)); memset(&M, 0, sizeof(M)); gnd_det_on = 0;
    M.component = &comp; M.mbhc_cb = &CB; M.wcd_mbhc_regs = table; M.is_btn_already_regd = true;
    M.hs_thr = DT_HS; M.hph_thr = DT_HPH; M.micb_mv = 2800; M.swap_thr = GND_MIC_SWAP_THRESHOLD;
    M.hphl_cross_conn_thr = HPHL_CROSS_CONN_THRESHOLD; M.hphr_cross_conn_thr = HPHR_CROSS_CONN_THRESHOLD;
    M.mbhc_detection_logic = WCD_DETECTION_ADC;
    wcd_mbhc_adc_init(&M);
    if (wcd_mbhc_start(&M, &wcd_mbhc_cfg)) return 2;
    int code = regs[WCD_MBHC_INSREM_DBNC];
    long dbnc = code == 4 ? 48 : code == 6 ? 96 : code == 9 ? 256 : code == 11 ? 512 : -1;
    if (dbnc < 0) return 3;
    long gnd = gnd_det_on ? cur->gnd_at : 0;       /* -1: ground never touches */
    if (gnd >= 0) {
      t0 = now; if (cur->unplug_at >= 0) unplug_abs = t0 + cur->unplug_at;
      advance(gnd + dbnc);
      if (!removed) {
        M.mbhc_fn->wcd_mbhc_detect_plug_type(&M);
        if (queued) queued->func(queued);
      }
      if (unplug_abs >= 0 && now < unplug_abs) advance(unplug_abs - now);
      if (removed && M.current_plug != MBHC_PLUG_TYPE_NONE)
        wcd_mbhc_report_plug(&M, 0, 0);            /* what the removal irq does */
    }
    const char *f = M.current_plug == MBHC_PLUG_TYPE_HEADPHONE ? "headphone" :
      M.current_plug == MBHC_PLUG_TYPE_HEADSET ? "headset" :
      M.current_plug == MBHC_PLUG_TYPE_HIGH_HPH ? "lineout" : "nothing";
    printf("%s|%s|%s\n", cur->name, f, *hist ? hist : "-");
  }
  return 0;
}
'''

def build_and_run(root, cfg_defines, out):
    ak = root / 'audio-kernel' if (root / 'audio-kernel').is_dir() else root
    codecs = ak / 'asoc/codecs'
    v2 = (codecs / 'wcd-mbhc-v2.c').read_text()
    hdr = strip_inc((ak / 'include/asoc/wcd-mbhc-v2.h').read_text())
    adc = strip_inc((codecs / 'wcd-mbhc-adc.c').read_text())
    machine = (ak / 'asoc/lahaina.c').read_text()
    cfg = re.search(r'^static struct wcd_mbhc_config wcd_mbhc_cfg = \{.*?^\};', machine,
                    re.M | re.S).group(0)
    adc_h = strip_inc((codecs / 'wcd-mbhc-adc.h').read_text())
    pre = PRELUDE.replace('DT_BOOL_LIST', ','.join(f'"{n}"' for n in DT_BOOLS))
    post = POST.replace('DT_HS', str(dt('qcom,msm-mbhc-hs-mic-max-threshold-mv'))) \
               .replace('DT_HPH', str(dt('qcom,msm-mbhc-hs-mic-min-threshold-mv')))
    # The harness reads registers by function id, so replace the access macros.
    macros = ('#undef WCD_MBHC_REG_READ\n#undef WCD_MBHC_REG_UPDATE_BITS\n'
              '#define WCD_MBHC_REG_READ(f, v) ((v) = reg_read(f))\n'
              '#define WCD_MBHC_REG_UPDATE_BITS(f, v) (regs[f] = (v))\n')
    decls = ('static int regs[256]; static int reg_read(int f);\n'
             'static int wcd_mbhc_set_keycode(struct wcd_mbhc *m) { return 0; }\n'
             'static void wcd_program_hs_vref(struct wcd_mbhc *m) {}\n'
             'static void wcd_program_btn_threshold(const struct wcd_mbhc *m, bool b) {}\n'
             '#define wcd_mbhc_usbc_ana_event_handler NULL\n')
    body = [pre, hdr, adc_h, macros, decls]
    post = post.replace('static struct wcd_mbhc M; static int regs[256];', 'static struct wcd_mbhc M;')
    post = post.replace('static struct wcd_mbhc M;', '')
    body.insert(4, 'static struct wcd_mbhc M;\n')
    helpers = []
    for name in ('wcd_swch_level_remove', 'wcd_cancel_btn_work', 'wcd_mbhc_hs_elec_irq'):
        if name == 'wcd_swch_level_remove' and re.search(rf'^\w[\w \*]*{name}\([^;]*\)\s*\{{', v2, re.M):
            helpers.append(func(v2, name))
    stubs = 'void wcd_mbhc_elec_hs_report_unplug(struct wcd_mbhc *m) {}\n'
    if 'wcd_mbhc_hs_elec_irq' in adc and not re.search(r'wcd_mbhc_hs_elec_irq\(struct[^;]*\)\s*\{', hdr):
        stubs += 'void wcd_mbhc_hs_elec_irq(struct wcd_mbhc *m, int t, bool e) {}\n'
    body += [stubs, *helpers, func(v2, 'wcd_mbhc_find_plug_and_report'), adc,
             func(v2, 'wcd_mbhc_initialise'), func(v2, 'wcd_mbhc_start'), cfg, post]
    c = out.with_suffix('.c')
    c.write_text('\n'.join(body))
    r = subprocess.run(['cc', '-std=gnu11', '-w', '-Werror=implicit-function-declaration',
                        *cfg_defines, '-o', out, c], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f'{root}: compile failed\n' + r.stderr[:4000])
    r = subprocess.run([out], capture_output=True, text=True, timeout=60, check=True)
    return [line.split('|') for line in r.stdout.splitlines()]

with tempfile.TemporaryDirectory() as d:
    ref = build_and_run(a.ref, ['-DCONFIG_SND_SOC_WCD_MBHC_SLOW_DET=1', '-DCONFIG_SND_SOC_WCD_MBHC_ADC=1', '-DCONFIG_AUDIO_QGKI=1'], Path(d) / 'ref54')
    new = build_and_run(a.tree, ['-DCONFIG_SND_SOC_WCD_MBHC_ADC=1'], Path(d) / 'tree612')
# Deliberate difference, checked for its exact value: 5.4 reads a plug with quiet HPH pins once
# (SLOW_DET), this tree has no SLOW_DET and keeps re-reading every plug for 3 s.
KNOWN = {'mic contact 800 ms late': ('headphone', 'headset')}
bad = 0
print(f'{"plug":32}{"5.4":12}{"6.12":12}')
for (name, f54, h54), (_, f612, h612) in zip(ref, new):
    known = KNOWN.get(name) == (f54, f612)
    wrong = not known and (f54 != f612 or name in KNOWN)
    bad += wrong
    print(f'{name:32}{f54:12}{f612:12}{"DIFFERS" if wrong else "known difference" if known else ""}')
    if a.v or wrong:
        print(f'    reports 5.4 : {h54}\n    reports 6.12: {h612}')
print(f'{bad} of {len(ref)} final states are not as expected')
sys.exit(1 if bad else 0)
