#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0
"""Exercise actual SM5714 mode, close, GPIO, sysfs and camera handlers with fake I/O."""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
if (root / "drivers612").exists():
    power = root / "drivers612/power/src/leds54"
    camera = root / "drivers612/camera/work"
else:
    power = root / "drivers/leds"
    camera = root / "techpack/camera"
p = (power / "leds-sm5714-fled.c").read_text()
c = (camera / "drivers/cam_sensor_module/cam_flash/cam_flash_core.c").read_text()


def section(text, start, end):
    a = text.index(start)
    return text[a:text.index(end, a)]


mock = r"""
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/types.h>
typedef uint8_t u8;
typedef unsigned u32;
enum { FLED_MODE_OFF, FLED_MODE_TORCH, FLED_MODE_FLASH, FLED_MODE_EXTERNAL };
enum { SM5714_FLED_MODE_OFF = 1, SM5714_FLED_MODE_MAIN_FLASH, SM5714_FLED_MODE_TORCH_FLASH,
       SM5714_FLED_MODE_PREPARE_FLASH, SM5714_FLED_MODE_CLOSE_FLASH,
       SM5714_FLED_MODE_PRE_FLASH, CAM_FLASH_STATE_START };
#define SM5714_CHARGER_OP_EVENT_FLASH 2
#define SM5714_CHARGER_OP_EVENT_TORCH 1
#define SM5714_CHG_REG_FLEDCNTL1 1
#define SM5714_CHG_REG_FLEDCNTL2 2
#define SM5714_CHG_REG_CNTL2 3
#define pr_info(...)
#define pr_err(...)
#define dev_info(...)
#define dev_err(...)
#define CAM_ERR(...)
#define CAM_INFO(...)
#define mutex_lock(m) CHECK(++locked == 1)
#define mutex_unlock(m) CHECK(--locked == 0)
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL %d %s\n", __LINE__, #x); errors++; } } while (0)
static int muic[3],pd_state[3],handoff,required_vote,vbus_checks;
static int errors,locked,fail,reg,pins[3],held[3],direction,unavailable,events[3];
#define CONFIG_LEDS_SM5714 1
#define IS_REACHABLE(x) 0
#define IS_ENABLED(x) 0
#define CAM_WARN(...)
struct device;
struct device_attribute;
static int destroyed;
static int cam_destroy_device_hdl(int h) { destroyed++; return 0; }
#define delete_request(x) 0
#define CAM_DBG(...)
#define MAX_PER_FRAME_ARRAY 4
#define CAM_FLASH_MAX_LED_TRIGGERS 2
enum cam_flash_flush_type {FLUSH_ALL, FLUSH_REQ};
enum {CAM_RELEASE_DEV, CAM_FLASH_STATE_INIT, CAM_FLASH_STATE_ACQUIRE,
      CAM_FLASH_STATE_CONFIG, CAMERA_SENSOR_FLASH_OP_OFF, CAM_STOP_DEV};
struct cam_flash_frame_setting {
    struct { int request_id,is_settings_valid,count; } cmn_attr;
    int opcode,led_current_ma[2];
};
#define cam_flash_pmic_flush_nrt(f) 0
struct cam_flash_ctrl {
    bool off_pending;
    struct cam_flash_frame_setting per_frame[4];
    struct {
        int (*flush_req)(struct cam_flash_ctrl *,enum cam_flash_flush_type,uint64_t);
        int (*power_ops)(struct cam_flash_ctrl *,bool);
    } func_tbl;
    int flash_state,last_flush_req,streamoff_count;
    struct { int device_hdl,link_hdl,session_hdl; } bridge_intf;
    struct { struct { int is_settings_valid; } streamoff_settings; } i2c_data;
};
struct pdata { struct { int men_pin,fen_pin,used_gpio_ctrl,en_mled,en_fled,pre_fled,
    flash_brightness,preflash_brightness,torch_brightness,sysfs_input_data,factory_current; } led; };
struct sm5714_fled_data { struct pdata *pdata; int vbus_voltage,i2c,flash_on_cnt,torch_on_cnt,flash_prepare_cnt; };
static struct pdata pd = {.led = {.men_pin=1,.fen_pin=2}};
static struct sm5714_fled_data data = {.pdata=&pd}, *g_sm5714_fled=&data;
#define SM5714_CHARGER_OP_EVENT_USB_OTG 4
#define mdelay(n)
static int charger;
static int sm5714_charger_oper_get_current_status(void) { return charger; }
static int sm5714_charger_oper_push_event(int n,int enable) {
    if (enable) charger |= 1<<n;
    else charger &= ~(1<<n);
    CHECK(charger!=0x16);
    if (n!=4) {
        CHECK(events[n]!=enable);
        events[n]=enable;
        CHECK(!(events[1]&&events[2]));
    }
    return 0;
}
static int sm5714_update_reg(int bus,int r,int v,int mask) {
    if (r != 1) return 0;
    if (v && required_vote) CHECK(muic[required_vote]&&pd_state[required_vote]);
    if (fail == 4) { fail=0; return -EIO; }
    if (fail == 1) return -EIO;
    if (fail != 2) reg=v;
    return 0;
}
static int sm5714_read_reg(int bus,int r,u8 *v) { *v=reg; return fail==3 ? -ENXIO : 0; }
static int gpio_request(int n,const char *s) {
    if (unavailable==n || held[n]) return -EBUSY;
    held[n]=1; return 0;
}
static void gpio_free(int n) { CHECK(held[n]); held[n]=0; }
static void gpio_set_value(int n,int v) { CHECK(held[n]); pins[n]=v; CHECK(!(pins[1] && pins[2])); }
static int gpio_direction_output(int n,int v) {
    if (direction==n) return -EINVAL;
    gpio_set_value(n,v); return 0;
}
#define sm5714_muic_get_vbus_voltage() (++vbus_checks,0)
#define muic_request_disable_afc_state()
#define sm5714_request_default_power_src()
static void muic_check_fled_state(int a,int b) { CHECK(muic[b]!=a); muic[b]=a;
    if (handoff) CHECK(muic[1]||muic[2]); }
static void sm5714_usbpd_check_fled_state(int a,int b) { CHECK(pd_state[b]!=a); pd_state[b]=a;
    if (handoff) CHECK(pd_state[1]||pd_state[2]); }
#define EXPORT_SYMBOL_GPL(x)
#define EXPORT_SYMBOL(x)
#define kstrtouint(b,d,p) (*(p)=atoi(b),0)
"""
start = p.index("static void fled_set_enable_push_event(")
driver = p[start:p.index("EXPORT_SYMBOL(sm5714_show)")]
sm = c.index("#elif defined(CONFIG_LEDS_SM5714)\nint cam_flash_off(")
off = section(c[sm:], "int cam_flash_off(", "static int cam_flash_low(")
sysfs = (camera / "drivers/cam_sensor_module/cam_sensor_utils/cam_sysfs_init.c").read_text()
store = section(sysfs, "ssize_t rear_flash_store(", "ssize_t rear_flash_show(")
release = section(c, "int cam_flash_release_dev(", "void cam_flash_shutdown(")
dev = (camera / "drivers/cam_sensor_module/cam_flash/cam_flash_dev.c").read_text()
flush = section(c, "int cam_flash_pmic_flush_request(", "int cam_flash_i2c_flush_request(")
shutdown = section(c, "void cam_flash_shutdown(", "int cam_flash_apply_request(")
command = """
static int release_cmd(struct cam_flash_ctrl *fctrl) {
    int rc=0;
    switch (CAM_RELEASE_DEV) {
""" + section(dev, "case CAM_RELEASE_DEV:", "case CAM_QUERY_CAP:") + """
    }
release_mutex:
    return rc;
}
"""
stop = """
static int stop_cmd(struct cam_flash_ctrl *fctrl) {
    int rc=0;
    switch (CAM_STOP_DEV) {
""" + section(dev, "case CAM_STOP_DEV:", "case CAM_CONFIG_DEV:") + """
    }
release_mutex:
    return rc;
}
"""
tests = r"""
int main(void) {
    struct cam_flash_ctrl camera={0};
    int cases=0;
    for (int mode=1;mode<=2;mode++) for (int bus=1;bus<=3;bus++)
    for (int gpio=0;gpio<5;gpio++) {
        unavailable=gpio<3?gpio:0;
        direction=gpio>=3?gpio-2:0;
        int state=mode==1?SM5714_FLED_MODE_PRE_FLASH:SM5714_FLED_MODE_MAIN_FLASH;
        CHECK(sm5714_fled_mode_ctrl(state,100)==0);
        CHECK(sm5714_fled_mode_ctrl(state,mode<<12)==0);
        CHECK(reg==(gpio?mode:FLED_MODE_EXTERNAL));
        CHECK(events[mode]==1);
        fail=bus;
        camera.flash_state=99;
        CHECK(cam_flash_off(&camera)==(bus==3?-ENXIO:-EIO));
        CHECK(camera.flash_state==99);
        CHECK(!held[1]&&!held[2]&&!pins[1]&&!pins[2]);
        CHECK(events[mode]==1);
        CHECK(data.torch_on_cnt+data.flash_on_cnt==1);
        fail=0;
        CHECK(!cam_flash_off(&camera));
        CHECK(!cam_flash_off(&camera));
        CHECK(!reg && !events[mode] && !locked);
        CHECK(!data.torch_on_cnt&&!data.flash_on_cnt);
        CHECK(camera.flash_state==CAM_FLASH_STATE_START);
        cases++;
    }
    char out[32];
    direction=0;
    for (int gpio=0;gpio<2;gpio++) for (int mode=1;mode<=2;mode++) {
        const char *on=mode==1?"1":"200";
        unavailable=gpio;
        fail=1;
        CHECK(sm5714_store(on)==-EIO);
        CHECK(sm5714_show(out)==-EIO);
        CHECK(!held[1]&&!held[2]&&!pins[1]&&!pins[2]);
        CHECK(events[mode]==1&&muic[mode]==1&&pd_state[mode]==1);
        CHECK(sm5714_store(on)==-EIO);
        fail=0;
        CHECK(!sm5714_store(on));
        CHECK(reg==(gpio?mode:FLED_MODE_EXTERNAL));
        CHECK(!sm5714_store("0"));
        CHECK(!reg&&!events[mode]&&!muic[mode]&&!pd_state[mode]);
    }
    unavailable=0;
    CHECK(!sm5714_store("1"));
    fail=1;
    CHECK(rear_flash_store(NULL,NULL,"0",1)==-EIO);
    CHECK(sm5714_show(out)==-EIO);
    CHECK(pd.led.sysfs_input_data==1 && events[1]==1);
    fail=0;
    CHECK(rear_flash_store(NULL,NULL,"0",1)==1 && !events[1]);
    CHECK(!sm5714_fled_prepare_flash());
    CHECK(!sm5714_store("1"));
    fail=1;
    CHECK(cam_flash_release_dev(&camera)==-EIO && destroyed==1);
    CHECK(pd.led.pre_fled && events[1]==1);
    fail=0;
    CHECK(!sm5714_fled_close_flash());
    CHECK(!pd.led.pre_fled && !events[1] && !data.flash_prepare_cnt && !locked);
    CHECK(!muic[1]&&!muic[2]&&!pd_state[1]&&!pd_state[2]);
    CHECK(!sm5714_fled_prepare_flash());
    CHECK(!sm5714_store("200"));
    CHECK(!sm5714_store("0"));
    CHECK(!events[2]&&muic[2]&&pd_state[2]);
    CHECK(!sm5714_fled_close_flash());
    CHECK(!muic[2]&&!pd_state[2]);
    CHECK(sm5714_show(out)>0 && atoi(out)==0);
    for (int gpio=0;gpio<2;gpio++) for (int mode=1;mode<=2;mode++) {
        const char *on=mode==1?"1":"200", *other=mode==1?"200":"1";
        unavailable=gpio;
        CHECK(!sm5714_store(on));
        fail=3;
        CHECK(sm5714_store("0")==-ENXIO);
        CHECK(sm5714_store(other)==-ENXIO);
        CHECK(events[mode]&&!events[3-mode]);
        fail=0;
        CHECK(!sm5714_store(other));
        CHECK(reg==(gpio?3-mode:FLED_MODE_EXTERNAL));
        CHECK(!events[mode]&&events[3-mode]);
        CHECK(!sm5714_store(on));
        CHECK(reg==(gpio?mode:FLED_MODE_EXTERNAL));
        CHECK(gpio||(!pins[3-mode]&&pins[mode]));
        CHECK(sm5714_show(out)>0 && atoi(out)==atoi(on));
        CHECK(!sm5714_store("0"));
        int state=mode==1?SM5714_FLED_MODE_PRE_FLASH:SM5714_FLED_MODE_MAIN_FLASH;
        CHECK(!sm5714_fled_mode_ctrl(state,mode<<12));
        CHECK(!sm5714_fled_close_flash());
        CHECK(!events[mode]&&!reg);
        CHECK(!sm5714_store(on));
        CHECK(!sm5714_fled_close_flash());
        CHECK(events[mode]);
        CHECK(!sm5714_store("0"));
        camera.func_tbl.flush_req=cam_flash_pmic_flush_request;
        camera.bridge_intf.link_hdl=-1;
        camera.bridge_intf.device_hdl=42;
        camera.flash_state=CAM_FLASH_STATE_CONFIG;
        struct cam_flash_frame_setting *frame=&camera.per_frame[1];
        frame->opcode=CAMERA_SENSOR_FLASH_OP_OFF;
        frame->cmn_attr.request_id=1;
        frame->cmn_attr.is_settings_valid=true;
        CHECK(!sm5714_fled_mode_ctrl(state,mode<<12));
        fail=1;
        CHECK(cam_flash_pmic_flush_request(&camera,FLUSH_ALL,0)==-EIO);
        CHECK(!frame->cmn_attr.is_settings_valid);
        CHECK(cam_flash_pmic_flush_request(&camera,FLUSH_ALL,0)==-EIO);
        fail=0;
        CHECK(!cam_flash_pmic_flush_request(&camera,FLUSH_ALL,0));
        CHECK(!reg&&!events[mode]);
        CHECK(!sm5714_fled_prepare_flash());
        CHECK(!sm5714_fled_mode_ctrl(state,mode<<12));
        frame->cmn_attr.request_id=1;
        frame->cmn_attr.is_settings_valid=true;
        int previous=destroyed;
        fail=1;
        CHECK(release_cmd(&camera)==-EIO);
        CHECK(pd.led.pre_fled&&events[mode]);
        fail=0;
        cam_flash_shutdown(&camera);
        cam_flash_shutdown(&camera);
        CHECK(destroyed==previous+1);
        CHECK(!pd.led.pre_fled&&!events[mode]&&!reg);
        CHECK(!sm5714_fled_close_flash());
        CHECK(!sm5714_store("0"));
        camera.bridge_intf.device_hdl=1;
        camera.flash_state=CAM_FLASH_STATE_CONFIG;
        frame->cmn_attr.request_id=1;
        frame->cmn_attr.is_settings_valid=true;
        CHECK(!sm5714_fled_prepare_flash());
        CHECK(!sm5714_fled_mode_ctrl(state,mode<<12));
        fail=4;
        CHECK(release_cmd(&camera)==-EIO);
        fail=0;
        CHECK(!pd.led.pre_fled&&!events[mode]&&!reg);
        cam_flash_shutdown(&camera);
        CHECK(destroyed==previous+2);
        CHECK(!sm5714_fled_prepare_flash());
        CHECK(!sm5714_fled_mode_ctrl(state,mode<<12));
        int next=mode==1?SM5714_FLED_MODE_MAIN_FLASH:SM5714_FLED_MODE_PRE_FLASH;
        CHECK(!sm5714_fled_mode_ctrl(next,100));
        CHECK(events[mode]&&!events[3-mode]);
        fail=3;
        CHECK(cam_flash_off(&camera)==-ENXIO);
        CHECK(sm5714_fled_mode_ctrl(next,(3-mode)<<12)==-ENXIO);
        CHECK(events[mode]&&!events[3-mode]);
        fail=0;
        CHECK(!sm5714_fled_mode_ctrl(next,(3-mode)<<12));
        CHECK(!events[mode]&&events[3-mode]&&pd.led.pre_fled);
        CHECK(!sm5714_fled_close_flash());
        CHECK(!reg&&!events[3-mode]&&!charger&&!locked);
        camera.flash_state=CAM_FLASH_STATE_START;
        frame->cmn_attr.request_id=1;
        frame->cmn_attr.is_settings_valid=true;
        CHECK(!sm5714_fled_mode_ctrl(state,mode<<12));
        fail=4;
        CHECK(stop_cmd(&camera)==-EIO);
        fail=0;
        CHECK(!reg&&!events[mode]&&camera.flash_state==CAM_FLASH_STATE_START);
        CHECK(!stop_cmd(&camera)&&camera.flash_state==CAM_FLASH_STATE_ACQUIRE);
    }
    for (int gpio=0;gpio<2;gpio++) for (int mode=1;mode<=2;mode++) {
        const char *on=mode==1?"1":"200", *other=mode==1?"200":"1";
        int state=mode==1?SM5714_FLED_MODE_PRE_FLASH:SM5714_FLED_MODE_MAIN_FLASH;
        unavailable=gpio;
        CHECK(!sm5714_fled_mode_ctrl(state,100));
        int before=vbus_checks;
        required_vote=mode;
        CHECK(!sm5714_store(on));
        CHECK(vbus_checks>before);
        CHECK(muic[mode]&&pd_state[mode]);
        handoff=1;
        fail=3;
        CHECK(sm5714_store(other)==-ENXIO);
        CHECK(muic[mode]&&pd_state[mode]&&!muic[3-mode]&&!pd_state[3-mode]);
        fail=0;
        CHECK(!sm5714_store(on));
        required_vote=3-mode;
        CHECK(!sm5714_store(other));
        CHECK(muic[3-mode]&&pd_state[3-mode]&&!muic[mode]&&!pd_state[mode]);
        required_vote=mode;
        CHECK(!sm5714_fled_mode_ctrl(state,mode<<12));
        CHECK(muic[mode]&&pd_state[mode]&&!muic[3-mode]&&!pd_state[3-mode]);
        required_vote=3-mode;
        CHECK(!sm5714_store(other));
        required_vote=mode;
        CHECK(!sm5714_store(on));
        CHECK(muic[mode]&&pd_state[mode]&&!muic[3-mode]&&!pd_state[3-mode]);
        handoff=required_vote=0;
        CHECK(!sm5714_store("0"));
        CHECK(!muic[1]&&!muic[2]&&!pd_state[1]&&!pd_state[2]);
    }
    printf("%d mode/fault/GPIO sequences + 4 fire errors + sysfs + 2 close sequences + 4 mixed/flush/release + 4 supply sequences, %d errors\n",cases,errors);
    return !!errors;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "fled"
    subprocess.run(["cc", "-std=c11", "-Werror=implicit-function-declaration", "-x", "c",
                    "-", "-o", str(exe)], input=mock+driver+off+store+flush+release+shutdown+command+stop+tests, text=True, check=True)
    sys.exit(subprocess.run([exe]).returncode)
