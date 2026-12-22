"""Host fault injection on the real GPARA reader and on_pre ID selection."""
import subprocess
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
src = (root / "techpack/display-drivers/msm/samsung/ss_dsi_panel_common.c").read_text()
reader = src[src.index("int ss_panel_data_read_gpara("):src.index("int ss_panel_data_read(")]
start = src.index("if (vdd->manufacture_id_dsi == PBA_ID ||", src.index("int ss_panel_on_pre("))
selection = src[start:src.index("/* Read panel status", start)]
code = r"""
#include <errno.h>
#include <stdio.h>
#include <stdbool.h>
#include <string.h>
#include <assert.h>
typedef unsigned char u8;
#define LCD_DEBUG(...) ((void)0)
#define LCD_INFO(...) ((void)0)
#define LCD_ERR(...) ((void)0)
#define likely(x) (x)
#define IS_ERR_OR_NULL(x) (!(x))
#define SS_IS_CMDS_NULL(x) (!(x) || !(x)->count)
#define MAX_LEN_RX_BUF 64
#define RX_SIZE_LIMIT 10
#define PBA_ID 0xffffff
#define SUPPORT_PANEL_REVISION 20
#define PRIMARY_DISPLAY_NDX 0
#define scnprintf snprintf
enum { LEVEL0_KEY=1, LEVEL1_KEY=2, LEVEL2_KEY=4, POC_KEY=8 };
enum { TX_REG_READ_POS, RX_MANUFACTURE_ID, RX_MANUFACTURE_ID0, RX_MANUFACTURE_ID1,
 RX_MANUFACTURE_ID2, RX_FLASH_GAMMA, RX_POC_READ, TX_LEVEL0_KEY_ENABLE,
 TX_LEVEL1_KEY_ENABLE, TX_LEVEL2_KEY_ENABLE, TX_POC_KEY_ENABLE,
 TX_LEVEL0_KEY_DISABLE, TX_LEVEL1_KEY_DISABLE, TX_LEVEL2_KEY_DISABLE,
 TX_POC_KEY_DISABLE, TX_MANUFACTURE_ID_READ_PRE, TX_MANUFACTURE_ID_READ_POST };
struct cmd {struct {int rx_len, tx_len; u8 *rx_buf;} msg; u8 ss_txbuf[4];};
struct dsi_panel_cmd_set {int count, read_startoffset; struct cmd *cmds;};
struct samsung_display_driver_data {
 int ndx, manufacture_id_dsi, panel_revision;
 bool two_byte_gpara, pointing_gpara, is_factory_mode;
 struct {bool samsung_anapass_power_seq, samsung_support_factory_panel_swap;} dtsi_data;
 struct {void (*samsung_panel_revision)(struct samsung_display_driver_data *);} panel_func;
};
static struct cmd cmd[20];
static struct dsi_panel_cmd_set sets[20];
static int fault, keys, selected, boot, seq, posfail;
static int get_lcd_attached(const char *s) {return boot;}
#define get_lcd_attached_secondary(x) 0x800001
static void rev(struct samsung_display_driver_data *v) {selected = v->manufacture_id_dsi;}
#define ss_is_read_cmd(x) 1
#define ss_get_cmds(v,t) (&sets[t])
static int ss_send_cmd(struct samsung_display_driver_data *v, int t) {
 if (t==TX_LEVEL1_KEY_ENABLE) keys++;
 if (t==TX_LEVEL1_KEY_DISABLE) keys--;
 if (t==TX_REG_READ_POS && ++seq==posfail) return -EIO;
 if (t==fault) return -EIO;
 if (t==RX_MANUFACTURE_ID) memcpy(cmd[t].msg.rx_buf,"\x80\x00\x0a",3);
 if (t>=RX_MANUFACTURE_ID0 && t<=RX_MANUFACTURE_ID2)
   *cmd[t].msg.rx_buf = (u8[]){0x80,0,10}[t-RX_MANUFACTURE_ID0];
 return 0;
}
""" + reader + r"""
#define ss_panel_data_read ss_panel_data_read_gpara
static void probe(struct samsung_display_driver_data *vdd) {
 int lcd_id_cmdline;
""" + selection + r"""
}
int main(void) {
 struct samsung_display_driver_data v={.two_byte_gpara=true, .pointing_gpara=true,
 .panel_func.samsung_panel_revision=rev};
 for(int i=0;i<20;i++) sets[i]=(struct dsi_panel_cmd_set){1,0,&cmd[i]},cmd[i].msg.rx_len=1;
 cmd[RX_MANUFACTURE_ID].msg.rx_len=3;

 int errors=0, checks=0;
 for(int n=0;n<20;n++) for(int mode=0;mode<4;mode++) for(int joint=0;joint<2;joint++) {
   v.ndx = mode==1;
   v.is_factory_mode = mode==2;
   v.dtsi_data.samsung_support_factory_panel_swap = v.is_factory_mode;
   boot = mode==3 ? PBA_ID : 0x800007;
   int fallback = mode==1 ? 0x800001 : mode==2 ? PBA_ID : boot;
   sets[RX_MANUFACTURE_ID].count=joint;
   for(int f=0;f<=(joint?2:6);f++) {
     fault = f%2 ? (joint ? RX_MANUFACTURE_ID : RX_MANUFACTURE_ID0+f/2) : -1;
     posfail = f%2 ? 0 : f/2;
     seq=0; selected=0; v.manufacture_id_dsi=PBA_ID;
     probe(&v);
     if(selected!=(f?fallback:0x80000a) || keys) errors++;
     checks++;
   }
 }
 printf("%d failures of %d panel ID checks\n",errors,checks);
 return !!errors;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "panel"
    subprocess.run(["cc", "-std=gnu11", "-Werror", "-x", "c", "-", "-o", exe],
                   input=code, text=True, check=True)
    raise SystemExit(subprocess.run([exe]).returncode)
