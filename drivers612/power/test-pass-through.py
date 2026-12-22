#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0
"""Plant sysfs requests at the two unlocked boundaries of Samsung vote cleanup."""
from pathlib import Path
import subprocess
import tempfile

common = Path(__file__).resolve().parent / "src/battery/common"
attrs = (common / "sb_oneui_attrs.c").read_text()
driver = (common / "sec_battery.c").read_text()
votes = (common / "sec_battery_vote.h").read_text()
source = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <sys/types.h>
#define DEFINE_MUTEX(x) int x
#define mutex_lock(p) do { assert(!*(p)); *(p)=1; } while (0)
#define mutex_unlock(p) do { assert(*(p)); *(p)=0; } while (0)
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x,v) ((x)=(v))
#define pr_info(...)
#define __pm_stay_awake(...)
#define queue_delayed_work(...)
#define scnprintf snprintf
#define PAGE_SIZE 16
#define dev_get_drvdata(d) ((d)->psy)
#define power_supply_get_drvdata(p) ((p)->battery)
enum { POWER_SUPPLY_STATUS_CHARGING, POWER_SUPPLY_STATUS_NOT_CHARGING,
       POWER_SUPPLY_HEALTH_GOOD, BATT_MISC_EVENT_FULL_CAPACITY=4,
       SEC_BAT_CHG_MODE_CHARGING_OFF };
enum { SEC_BATTERY_CABLE_NONE, SEC_BATTERY_CABLE_OTG, SEC_BATTERY_CABLE_POWER_SHARING,
       SEC_BATTERY_CABLE_UNKNOWN, CABLE_PD };
#define SEC_BATTERY_CABLE_CHECK_NOINCOMPATIBLECHARGE 2
#define SEC_BAT_CURRENT_EVENT_USB_SUSPENDED 4
#define is_slate_mode(b) ((b)->current_event & 1)
#define is_nocharge_type(x) ((x) <= SEC_BATTERY_CABLE_POWER_SHARING)
#define USB_CURRENT_NONE 0
struct platform { int cable_check_type; };
struct sec_battery_info {
    int status, health, misc_event, chgen_vote, cable_type, current_event, prev_usb_conf;
    struct platform *pdata;
};
struct power_supply { struct sec_battery_info *battery; };
struct device { struct power_supply *psy; };
struct device_attribute;
#define sec_bat_set_charging_status(b,s) ((b)->status=(s))
"""
source += votes[votes.index("#define FOREACH_VOTER"):votes.index("enum {")]
source += r"""
static bool enabled[VOTER_MAX];
#define sec_vote(field,id,on,val) do { if (!__builtin_strcmp(#field, "battery->chgen_vote")) enabled[id]=on; } while (0)
"""
source += attrs[attrs.index("static DEFINE_MUTEX(pt_lock)"):attrs.index("static ssize_t sub_bat_temp_raw_show")]
source += r"""
static struct platform platform;
static struct sec_battery_info info = {.pdata=&platform};
static struct power_supply psy = {&info};
static struct device dev = {&psy};
static void request(bool on)
{
    pass_through_store(&dev, NULL, on ? "1" : "0", 1);
    assert(!pt_lock);
}
static bool check(bool expected)
{
    char buf[PAGE_SIZE];
    pass_through_show(&dev, NULL, buf);
    info.status = POWER_SUPPLY_STATUS_CHARGING;
    bool held = sb_oneui_pass_through_hold(&info);
    return held == expected && buf[0] == '0'+expected &&
           enabled[VOTER_PASS_THROUGH] == expected &&
           (info.status == POWER_SUPPLY_STATUS_NOT_CHARGING) == expected &&
           enabled[VOTER_SLATE] && enabled[VOTER_FULL_CAPACITY];
}
"""
work = driver.split("void sec_bat_cable_work(", 1)[1].split("end_of_cable_work:", 1)[0]
for name in ("nocharge_type", "slate_mode", "usb_suspend"):
    body = driver.split("static void cw_" + name + "(", 1)[1].split("\n}", 1)[0]
    hook = "sb_oneui_pass_through_cable_removed(battery);"
    sweep = ""
    if name != "usb_suspend":
        i = body.index("for (")
        assert body.index(hook) < i
        sweep = body[i:body.index("\n\t}", i)+3]
    source += f"""
static void {name}(struct sec_battery_info *battery, int when) {{
    int i, j;
    if (!when) request(true);
    {hook if hook in body else ''}
    if (when == 1) request(true);
    {sweep}
    if (when == 2) request(true);
}}
"""
# Replay the real cable classification, skip and attach arm. Stub out PD and
# AFC setup only. Set cable_type here as cw_check_cable_switch does for PD.
if "static bool cw_no_charge_source(" in driver:
    source += driver[driver.index("static bool cw_no_charge_source("):driver.index("static bool cw_check_skip_condition(")]
skip = work[work.index("if (cw_check_skip_condition("):work.index("/* to clear this value")]
route = work.split("battery->pdata->check_cable_result_callback(battery->cable_type);",1)[1]
route = route.split("if (!battery->is_recharging",1)[0].rstrip()
if route.endswith("else"):
    route += " {}"
else:
    route += "}"
source += r"""
#define cw_check_skip_condition(b,t) ((b)->cable_type==(t) && !(b)->current_event)
#define cw_nocharge_type(b) nocharge_type(b,3)
#define cw_usb_suspend(b) usb_suspend(b,3)
#define cw_slate_mode(b) slate_mode(b,3)
static void cable(struct sec_battery_info *battery, int current_cable_type) {
    int monitor_work_delay;
""" + skip + "battery->cable_type=current_cable_type;" + route + r"""
run_monitor_work:
end_of_cable_work:
    return;
}
static void attach(struct sec_battery_info *battery)
{
    battery->cable_type = SEC_BATTERY_CABLE_NONE;
    cable(battery, CABLE_PD);
}
int main(void)
{
    void (*end[])(struct sec_battery_info *,int) = {nocharge_type,slate_mode,usb_suspend};
    int failed=0;
    enabled[VOTER_SLATE] = enabled[VOTER_FULL_CAPACITY] = true;
    enabled[VOTER_CHG_TEMP] = true;
    request(true);
    if (!check(false)) { puts("boot accepted enable"); failed++; }
    request(false);
    info.cable_type = CABLE_PD;
    cable(&info, CABLE_PD);
    request(true);
    if (!check(true)) { puts("prepopulated PD skipped activation"); failed++; }
    request(false);
    for (int k=0;k<3;k++) for (int i=0;i<3;i++) {
        attach(&info);
        enabled[VOTER_CHG_TEMP] = true;
        request(true); request(true); assert(check(true));
        request(false); assert(check(false) && enabled[VOTER_CHG_TEMP]);
        end[k](&info,i);
        bool clean = check(false);
        attach(&info);
        if (!clean || !check(false)) {
            printf("end=%d timing=%d flag=%d vote=%d\n",k,i,pt_on,enabled[VOTER_PASS_THROUGH]);
            failed++;
        }
        request(false);
    }
    for (int skipped=0;skipped<2;skipped++) {
        for (int type=0;type<=CABLE_PD;type++) {
            for (int deny=0;deny<2;deny++) {
                platform.cable_check_type = deny ? SEC_BATTERY_CABLE_CHECK_NOINCOMPATIBLECHARGE : 0;
                attach(&info);
                request(true);
                if (skipped) info.cable_type=type;
                cable(&info,type);
                bool allowed = type==CABLE_PD || (type==SEC_BATTERY_CABLE_UNKNOWN && !deny);
                bool ok = check(allowed);
                request(true);
                if (!ok || !check(allowed)) {
                    printf("skip=%d type=%d deny=%d\n",skipped,type,deny);
                    failed++;
                }
                request(false);
            }
        }
    }
    printf("%d/31 failed\n", failed);
    return failed != 0;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "check"
    subprocess.run(["cc", "-fsanitize=undefined", "-fno-sanitize-recover=all",
                    "-x", "c", "-", "-o", exe], input=source, text=True, check=True)
    raise SystemExit(subprocess.run([exe]).returncode)
