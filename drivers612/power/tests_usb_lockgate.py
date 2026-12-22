#!/usr/bin/env python3
"""Host test: no OTG 5 V while USB host is blocked, the turn-off always works, and unlocking gives power and
the host back without a replug. Real sm5714_vbus_turn_on_ctrl() and real set_notify_disable() NONE cases."""
import re, subprocess, tempfile
from pathlib import Path
D = Path(__file__).resolve().parent / 'src/usb'
def func(text, head):
    a = text.index(head); return text[a:text.index('\n}\n', a) + 3]
vbus = func((D / 'typec/sm/sm5714/sm5714_typec.c').read_text(), 'void sm5714_vbus_turn_on_ctrl(struct sm5714_phydrv_data *usbpd_data,\n\tbool enable)\n{')
hdr = (D / 'notify/a52_usb_lockrestrict.h').read_text()
undef = re.search(r'^#undef CONFIG_DISABLE_LOCKSCREEN_USB_RESTRICTION', hdr, re.M).group(0)
store = func((D / 'notify/usb_notify.c').read_text(), 'static int set_notify_disable(struct usb_notify_dev *udev, int disable)\n{')
cases = re.findall(r'\tcase NOTIFY_BLOCK_TYPE_NONE:\n.*?(?=\n\t}\n)', store, re.S)
assert len(cases) == 2, 'samsung and aosp unlock paths'
STUB = r'''
#define CONFIG_DISABLE_LOCKSCREEN_USB_RESTRICTION 1	/* drivers612/power/Kbuild */
''' + undef + r'''
#define CONFIG_USB_HOST_NOTIFY 1
#define IS_ENABLED(x) 1
#include <assert.h>
#include <stdio.h>
#include <stdbool.h>
#define pr_info(...) do {} while (0)
#define pr_err(...) do {} while (0)
#define NOTIFY_BLOCK_TYPE_HOST 1
#define PE_PRS_SNK_SRC_Source_on 1
#define PE_SRC_Transition_to_default 2
#define POWER_SUPPLY_PROP_ONLINE 0
#define HNOTIFY_SOURCE 1
#define NOTIFY_EVENT_NEED_HOST 1
#define NOTIFY_EVENT_NEED_VBUSDRIVE 2
#define VIRT_EVENT(x) (x)
enum { EV_NONE, EV_HOST, NOTIFY_EVENT_DRIVE_VBUS, NOTIFY_EVENT_ALL_DISABLE, NOTIFY_EVENT_DISABLED, EXTERNAL_NOTIFY_HOSTBLOCK_EARLY, EXTERNAL_NOTIFY_POSSIBLE_USB, NOTIFY_EVENT_RESERVE_BOOSTER };
union power_supply_propval { int intval; };
static int vbus, host, blocked, attached;
static int set_prop(void *p, int k, const union power_supply_propval *v) { vbus = v->intval; return 0; }
static struct pd { int (*set_property)(void *, int, const union power_supply_propval *); } desc = { set_prop };
struct power_supply { struct pd *desc; }; static struct power_supply otg = { &desc };
#define get_power_supply_by_name(n) (&otg)
struct sm5714_policy_data { int state; }; struct sm5714_usbpd_data { struct sm5714_policy_data policy; };
struct sm5714_phydrv_data { void *dev; bool is_otg_vboost; }; static struct sm5714_usbpd_data pdd;
#define dev_get_drvdata(d) (&pdd)
struct otg_notify { int booting_delay_sec, auto_drive_vbus, unsupport_host; }; static struct otg_notify otgn;
#define get_otg_notify() (&otgn)
#define is_blocked(n, t) (blocked)
#define check_usb_killer(d) 0
#define send_usb_restrict_uevent(x) do {} while (0)
#define store_usblog_notify(a, b, c) do {} while (0)
#define send_external_notify(a, b) do {} while (0)
static struct { int restricted, skip_possible_usb, c_type; struct { int power_role; } typec_status; } un, *u_notify = &un;
static int check_event_type(int e) { return e == EV_HOST ? NOTIFY_EVENT_NEED_HOST | NOTIFY_EVENT_NEED_VBUSDRIVE : 0; }
#define is_host_cable_block(n) (un.c_type == EV_HOST)
#define is_client_cable_block(n) 0
#define event_string(e) ""
static void send_otg_notify(struct otg_notify *n, int ev, int en)
{
	if (ev == NOTIFY_EVENT_ALL_DISABLE) blocked = en;
	else if (ev == NOTIFY_EVENT_DRIVE_VBUS) vbus = en;	/* usb_notify -> otg_accessory_power() */
	else if (ev == EV_HOST) host = en;
}
'''
UNLOCK = ''.join('static void unlock_%d(void)\n{\n\tstruct otg_notify *n = &otgn; unsigned long usb_notify; int usb_notify_state;\n\tswitch (NOTIFY_BLOCK_TYPE_HOST) {\n\tcase NOTIFY_BLOCK_TYPE_HOST:;\n'
                 % i + c.replace('case NOTIFY_BLOCK_TYPE_NONE:', '', 1) + '\n\t}\nskip:\n\treturn;\n}\n' for i, c in enumerate(cases))
MAIN = r'''
int main(void)
{
	static struct sm5714_phydrv_data d;
	void (*unlock[])(void) = { unlock_0, unlock_1 };
	for (int i = 0; i < 2; i++) {		/* a52sxq.userspace=samsung, aosp */
		/* stick plugged while locked: no 5 V; unlock powers it and starts the host */
		blocked = 1; vbus = host = 0; un.typec_status.power_role = HNOTIFY_SOURCE; un.c_type = EV_HOST;
		sm5714_vbus_turn_on_ctrl(&d, 1); assert(!vbus && "5 V supplied while host is blocked");
		unlock[i](); assert(vbus && host);
		/* in use, then blocked: unplug must switch 5 V off */
		blocked = 1; sm5714_vbus_turn_on_ctrl(&d, 0); assert(!vbus && !d.is_otg_vboost);
		/* blocking off (never blocked): as before */
		blocked = 0; sm5714_vbus_turn_on_ctrl(&d, 1); assert(vbus); sm5714_vbus_turn_on_ctrl(&d, 0); assert(!vbus);
		/* unlock with nothing attached / phone charging from a source: no 5 V */
		blocked = 1; un.typec_status.power_role = 0; un.c_type = EV_NONE; vbus = 0; unlock[i](); assert(!vbus);
	}
	puts("PASS usb lockgate: refuse on only, off always, unlock restores power and host");
	return 0;
}
'''
with tempfile.TemporaryDirectory() as t:
    c = Path(t, 't.c'); c.write_text(STUB + vbus + UNLOCK + MAIN)
    subprocess.run(['cc', '-w', '-o', t + '/t', str(c)], check=True)
    subprocess.run([t + '/t'], check=True, timeout=10)
