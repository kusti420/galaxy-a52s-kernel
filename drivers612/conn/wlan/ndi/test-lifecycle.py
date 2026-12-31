#!/usr/bin/env python3
# test-lifecycle.py SOURCE_DIR : creation and removal of the NAN data interface, run with the driver's own functions on a model of cfg80211's locks and netdevs
import pathlib, re, subprocess, sys, tempfile
sys.dont_write_bytecode = True
R = pathlib.Path(__file__).resolve().parent; S = pathlib.Path(sys.argv[1])/'qcacld-3.0'
T = tempfile.TemporaryDirectory(); TMP = pathlib.Path(T.name)
TOKEN = re.compile(r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', re.S)


def extract(source, path, name, declaration=None):
    if declaration:
        pattern = rf"^struct {name}\s*\{{"
    else:
        pattern = rf"^[A-Za-z_][\w\s*]*?\b{re.escape(name)}\s*\([^;{{}}]*\)\s*\{{"
    clean = TOKEN.sub(lambda match: re.sub(r"[^\n]", " ", match[0]), source)
    match = re.search(pattern, clean, re.M)
    if not match:
        raise ValueError(f"{path}: missing {name}")
    depth = 1
    for brace in re.finditer(r"[{}]", clean[match.end():]):
        depth += 1 if brace[0] == "{" else -1
        if not depth:
            line = source.count("\n", 0, match.start()) + 1
            body = source[match.start():match.end() + brace.end()]
            return f'#line {line} "{path}"\n{body}' + (";" if declaration else "") + "\n"
    raise ValueError(f"{path}: unfinished {name}")


O, D, M = 'os_if/nan/src/os_if_nan.c', 'core/hdd/src/wlan_hdd_nan_datapath.c', 'core/hdd/src/wlan_hdd_main.c'
FN = [(M, 'hdd_register_netdevice'), (M, 'hdd_unregister_netdevice'), (D, 'hdd_ndi_has_vdev'), (D, 'hdd_ndi_set_remove'), (D, 'hdd_close_ndi'),
 (O, 'osif_nla_str'), (O, 'osif_net_dev_from_vdev'), (O, 'osif_net_dev_from_ifname'), (O, 'os_if_nan_ndi_open'), (O, '__os_if_nan_process_ndi_create'), (O, 'os_if_nan_process_ndi_create'),
 (O, '__os_if_nan_process_ndi_delete'), (O, 'os_if_nan_process_ndi_delete'), (O, 'os_if_nan_process_ndp_cmd'), (D, '__wlan_hdd_cfg80211_process_ndp_cmd'),
 (D, 'hdd_ndi_next_remove'), (D, 'hdd_ndi_remove_one'), (D, 'hdd_ndi_reap'), (D, 'hdd_ndi_reap_work'), (D, 'hdd_ndi_off_work'), (D, 'hdd_ndi_ctx_init'), (D, 'hdd_ndi_ctx_close'),
 (D, 'hdd_ndi_iface_closed'), (D, 'hdd_ndi_window_open'), (D, 'hdd_ndi_window_close'), (D, 'hdd_ndi_create_with_rtnl'), (D, 'hdd_ndi_parse_cmd'), (D, 'wlan_hdd_cfg80211_process_ndp_cmd'),
 (D, '__hdd_ndi_open'), (D, 'hdd_ndi_open'), (D, 'hdd_ndi_set_mode'), (D, 'hdd_ndi_start'), (D, 'hdd_delete_ndi_intf'), (D, 'hdd_ndi_delete'), (D, 'hdd_ndi_close')]
STUB = {'hdd_ndi_ctx_init': 'void hdd_ndi_ctx_init(struct hdd_context *h) { (void)h; }', 'hdd_ndi_ctx_close': 'void hdd_ndi_ctx_close(struct hdd_context *h) { (void)h; }',
 'hdd_ndi_iface_closed': 'void hdd_ndi_iface_closed(struct hdd_context *h) { (void)h; }'}
NEW = {'hdd_ndi_has_vdev', 'hdd_ndi_set_remove', 'hdd_ndi_next_remove', 'hdd_ndi_remove_one', 'hdd_ndi_reap', 'hdd_ndi_reap_work', 'hdd_ndi_off_work', 'hdd_ndi_ctx_init', 'hdd_ndi_ctx_close',
 'hdd_ndi_iface_closed', 'hdd_ndi_window_open', 'hdd_ndi_window_close', 'hdd_ndi_create_with_rtnl', 'hdd_ndi_parse_cmd', '__hdd_ndi_open'}
# where the driver has to call them; the model calls them itself: function, call, what must come later
CALLS = [('hdd_context_init', 'hdd_ndi_ctx_init(hdd_ctx);', None), ('hdd_wlan_exit', 'hdd_ndi_ctx_close(hdd_ctx);', 'hdd_stop_all_adapters('),
 ('hdd_wlan_exit', 'hdd_ndi_ctx_close(hdd_ctx);', 'hdd_close_all_adapters('), ('hdd_stop_no_trans', 'hdd_ndi_iface_closed(hdd_ctx);', None)]
def calls(src):
    out = []
    for f, call, later in CALLS:
        body = extract(src, M, f); at = body.find(call)
        if at < 0 or (later and at > body.index(later)): out.append(f'{f}: {call}' + (f' before {later}' if later else ''))
    return out
def build(tag, muts=()):
    src = {f: (S/f).read_text() for f in (O, D, M)}
    for f, old, new in muts:
        assert src[f].count(old) == 1, (tag, old, src[f].count(old)); src[f] = src[f].replace(old, new)
    out = ['#include "model.h"\nint hdd_ndi_open(const char *, bool); int hdd_ndi_set_mode(const char *); int hdd_ndi_start(char *, uint16_t); int hdd_ndi_delete(uint8_t, char *, uint16_t); void hdd_ndi_close(uint8_t); void hdd_ndi_ctx_init(struct hdd_context *); void hdd_ndi_ctx_close(struct hdd_context *); void hdd_ndi_iface_closed(struct hdd_context *);\n']
    miss = []
    for f, n in FN:
        if n == 'hdd_ndi_set_remove' and 'enum hdd_ndi_remove {' in src[f]: out.append(re.search(r'enum hdd_ndi_remove \{.*?\};\n', src[f], re.S)[0] + '#define HDD_NDI_RETRY_MS 1000\n' + re.search(r'#define HDD_NDI_OFF_MS \d+\n', src[f])[0])
        try: out.append(extract(src[f], f, n))
        except ValueError: miss.append(n); out.append('\n' + STUB.get(n, '') + '\n')
    # without the fix all of it is missing: the old driver runs the same cases and has to fail them
    assert not miss or set(miss) == NEW, miss
    c = TMP/f'{tag}.c'; c.write_text(''.join(out) + '#line 1 "cases.h"\n#include "cases.h"\n'); x = c.with_suffix('')
    p = subprocess.run(['clang', '-std=gnu11', '-Wall', '-Wno-unused', '-Wno-unused-function', '-Werror=implicit-function-declaration', '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-g', '-pthread', '-I', R, '-o', x, c], capture_output=True, text=True)
    if p.returncode: sys.exit(p.stderr[:6000])
    return x
def run(x, case):
    p = subprocess.run([x, case], capture_output=True, text=True, env={'ASAN_OPTIONS': 'detect_leaks=0'}, timeout=20)
    return p.returncode, (p.stdout.strip().splitlines() or p.stderr.strip().splitlines()[:3] or ['?'])[-1]
cases = re.findall(r'CASE\("([\w-]+)"\)', (R/'cases.h').read_text()); cases.insert(0, 'create-delete-twice')
bad = 0
g = build('green')
main = (S/M).read_text(); lost = calls(main); bad += len(lost)
for l in lost: print('not called:', l)
for c in cases:
    r, m = run(g, c); bad += r != 0
    if r: print(f'{c:24} {m[:150]}')
MUT = {
 'close-under-wiphy': [(D, '\tif (owned)\n\t\tdev_close(dev);\n\n\twiphy_lock(hdd_ctx->wiphy);\n', '\twiphy_lock(hdd_ctx->wiphy);\n\tif (owned)\n\t\tdev_close(dev);\n')],
 'rtnl-unlock-under-wiphy': [(D, '\trtnl_unlock();\n\twiphy_lock(hdd_ctx->wiphy);\n\tif (atomic', '\twiphy_lock(hdd_ctx->wiphy);\n\trtnl_unlock();\n\tif (atomic')],
 'rtnl-under-wiphy': [(D, '\twiphy_unlock(hdd_ctx->wiphy);\n\trtnl_lock();\n', '\trtnl_lock();\n')],
 'owner-ignored': [(D, '\tbool owned = adapter->ndi_owned;', '\tbool owned = true;')],
 'close-in-callback': [(D, '\thdd_ndi_set_remove(hdd_ctx, adapter, HDD_NDI_FAILED);', '\thdd_close_ndi(adapter);')],
 'delete-keeps-netdev': [(D, '\thdd_deinit_adapter(hdd_ctx, adapter, true);\n\thdd_ndi_set_remove(hdd_ctx, adapter, HDD_NDI_STOPPED);\n\n\thdd_exit();\n\n', '\thdd_deinit_adapter(hdd_ctx, adapter, true);\n\n')],
 'reference-kept': [(D, "\tdev_put(dev);\n\n\tif (ret)\n\t\thdd_ndi_reap(hdd_ctx);\n\thdd_ndi_window_close(hdd_ctx);\n", "\tif (ret)\n\t\thdd_ndi_reap(hdd_ctx);\n\thdd_ndi_window_close(hdd_ctx);\n\tdev_put(dev);\n")],
 'sync-leak': [(D, '\tosif_vdev_sync_trans_stop(vdev_sync);\n\tosif_vdev_sync_destroy(vdev_sync);\n\n\tif (!hdd_is_any', '\tosif_vdev_sync_trans_stop(vdev_sync);\n\n\tif (!hdd_is_any')],
 'off-without-look': [(D, '\t\t\ton = true;', '\t\t\ton = false;')],
 'no-recheck-after-gap': [(D, 'dev->reg_state != NETREG_REGISTERED || !netif_running(dev)', 'false')],
}
if bad: print(f'FAIL {bad} of {len(cases)} cases and {len(CALLS)} calls'); sys.exit(1)
MUT |= {
 'unload-does-not-wait': [(D, '\twait_event(hdd_ctx->ndi_window_wq,\n\t\t   !atomic_read(&hdd_ctx->ndi_windows));\n', '')],
 'unload-keeps-off-worker': [(D, '\tcancel_delayed_work_sync(&hdd_ctx->ndi_off_work);\n', '')],
 'unload-keeps-reap-worker': [(D, '\tcancel_delayed_work_sync(&hdd_ctx->ndi_reap_work);\n', '')],
 'unload-ends-before-command': [(D, '\t/* the last command still holds the wiphy lock until it returned */\n\twiphy_lock(hdd_ctx->wiphy);\n\twiphy_unlock(hdd_ctx->wiphy);\n', '')],
 'unload-is-not-woken': [(D, '\tif (atomic_dec_and_test(&hdd_ctx->ndi_windows))\n\t\twake_up(&hdd_ctx->ndi_window_wq);\n', '\t(void)atomic_dec_and_test(&hdd_ctx->ndi_windows);\n')],
 'window-opens-while-closing': [(D, '\tif (READ_ONCE(hdd_ctx->ndi_closing))\n\t\treturn -ENODEV;\n', '')],
}
for f, call, later in CALLS:
    body = extract(main, M, f).split('\n', 1)[1]; assert main.count(body) == 1 and call in body, f
    for what, new in (('without', body.replace(call, '')), ('late', body.replace(call, '').rstrip()[:-1] + call + '\n}\n')):
        if what == 'late' and later is None: continue
        hit = calls(main.replace(body, new)); bad += not hit; print(f'mutation {what} {f}: {call} {"RED" if hit else "NOT DETECTED"}')
for name, m in MUT.items():
    x = build('m-' + name, m); red = [(c, o) for c in cases for r, o in [run(x, c)] if r]
    bad += not red; print(f'mutation {name:24} {"RED" if red else "NOT DETECTED"} {len(red)}: {red[0][0] + ": " + red[0][1][:90] if red else ""}')
print('PASS' if not bad else f'FAIL {bad}', len(cases), 'cases', len(MUT), 'mutations'); sys.exit(bool(bad))
