"""test-position-lengths.py WORK: position service requests shorter than what is read. Red without cmn-0904."""
import sys
from pathlib import Path
from lenhost import *
C = Path(sys.argv[1])/'qca-wifi-host-cmn'; M = C/'umac/wifi_pos/src/wifi_pos_main.c'
loop = cut(fn(M, 'wifi_pos_process_data_req'), '\tif (req->field_info_buf)', '\tswitch (sub_type)')
run(struct(C/'umac/wifi_pos/inc/wifi_pos_utils_pub.h', 'wifi_pos_user_defined_caps') + r'''
#define wifi_pos_err NOLOG
#define wifi_pos_debug NOLOG
#define osif_err NOLOG
enum { META_DATA_SUB_TYPE = 1, META_DATA_CHANNEL_MHZ, META_DATA_PDEV, META_DATA_CENTER = 9 };
enum { WIFI_POS_CMD_SET_CAPS = 5, WIFI_POS_CMD_OEM_DATA = 7, WIFI_POS_RSP_V2_NL = 2 };
enum { OEM_ERR_INVALID_MESSAGE_TYPE = 11, OEM_ERR_INVALID_MESSAGE_LENGTH };
enum { CLD80211_ATTR_CMD = 4, CLD80211_ATTR_CMD_TAG_DATA, CLD80211_ATTR_META_DATA, CLD80211_ATTR_MAX = 6 };
struct wlan_objmgr_psoc { int x; };
struct fld { uint32_t id, offset, length; }; struct flds { uint32_t count; struct fld fields[4]; };
struct wifi_pos_req_msg { uint32_t msg_type, pid; uint8_t *buf; uint32_t buf_len; struct flds *field_info_buf; int rsp_version; };
static int sent;
static void rsp(struct wlan_objmgr_psoc *p, uint32_t pid, uint32_t cmd, uint32_t len, uint8_t *b) { sent++; }
struct wifi_pos_psoc_priv_obj { uint32_t app_pid; int ftm_rr, lci_capability; void (*wifi_pos_send_rsp)(struct wlan_objmgr_psoc *, uint32_t, uint32_t, uint32_t, uint8_t *); } obj = { .wifi_pos_send_rsp = rsp };
#define wifi_pos_get_psoc_priv_obj(p) (&obj)
#define qdf_status_to_os_return(s) (s)
#define wifi_pos_get_host_pdev_id(p, t, h) (*(h) = (t), QDF_STATUS_SUCCESS)
struct nlattr { uint16_t len, type; };
#define nla_len(a) ((int)(a)->len - 4)
#define nla_data(a) ((void *)((a) + 1))
static uint32_t nla_get_u32(struct nlattr *a) { uint32_t v; memcpy(&v, nla_data(a), 4); return v; }
static int wlan_cfg80211_nla_parse(struct nlattr **tb, int max, const void *d, int len, const void *pol) {
    memset(tb, 0, (max + 1) * sizeof(*tb));
    while (len >= 4) { struct nlattr *a = (void *)d; int n = (a->len + 3) & ~3; if (a->len < 4 || a->len > len) break; if (a->type <= max) tb[a->type] = a; d += n; len -= n; }
    return 0; }
#define map_cld_vendor_sub_cmd_to_wifi_pos_cmd(v) (v)
#define wifi_pos_parse_nla_oemdata_req(...) 0
''' + fn(M, 'wifi_pos_process_set_cap_req') + fn(C/'os_if/linux/wifi_pos/src/os_if_wifi_pos.c', 'wifi_pos_parse_nla_req') + r'''
static int fields(struct wifi_pos_req_msg *req, uint32_t *st, uint32_t *ch, uint32_t *pd) {
    typeof(req->field_info_buf->count) idx; struct wlan_objmgr_psoc *psoc = NULL; QDF_STATUS status;
    uint32_t sub_type = 0, channel_mhz = 0, host_pdev_id = 0, tgt_pdev_id = 0, offset;
''' + loop + r'''
    *st = sub_type; *ch = channel_mhz; *pd = host_pdev_id; return 0; }
static void caps(int n, int want) { uint32_t w[2] = {3, 0}; struct wifi_pos_req_msg r = { .buf = n < 0 ? NULL : box(w, n), .buf_len = n < 0 ? 0 : n };
    CHECK(wifi_pos_process_set_cap_req(NULL, &r) == want); CHECK(sent == !want && obj.ftm_rr == !want && obj.lci_capability == !want); }
static void cmd(int len, int want) { uint8_t m[8] = {len + 4, 0, CLD80211_ATTR_CMD, 0, 5}; struct wifi_pos_req_msg r = {0};
    CHECK(wifi_pos_parse_nla_req(box(m, len + 4), len + 4, 1, &r) == want); if (!want) CHECK(r.msg_type == 5); }
static void data(int n, uint32_t id, uint32_t off, int want, uint32_t st) { uint32_t w[4] = {21, 2412, 1, 77}, a, b, c; struct flds f = { 1, {{ id, off, 4 }} };
    struct wifi_pos_req_msg r = { .buf = box(w, n), .buf_len = n, .field_info_buf = &f }; CHECK(fields(&r, &a, &b, &c) == want); if (!want) CHECK(a + b + c == st); }
int main(void) {
    T("valid: set capabilities", caps(8, 0););
    T("set capabilities without data", caps(-1, 1););
    T("set capabilities with 2 bytes", caps(2, 1););
    T("valid: command attribute", cmd(4, 0););
    T("command attribute with 1 byte", cmd(1, OEM_ERR_INVALID_MESSAGE_LENGTH););
    T("command attribute with no value", cmd(0, OEM_ERR_INVALID_MESSAGE_LENGTH););
    T("valid: sub type at 0", data(16, META_DATA_SUB_TYPE, 0, 0, 21););
    T("valid: pdev as the last word", data(12, META_DATA_PDEV, 8, 0, 1););
    T("valid: a field the driver does not read may point anywhere", data(4, META_DATA_CENTER, 4000, 0, 0););
    T("sub type offset one past the last word", data(16, META_DATA_SUB_TYPE, 13, 1, 0););
    T("channel offset far outside", data(16, META_DATA_CHANNEL_MHZ, 0xfffffffeu, 1, 0););
    T("sub type with 2 bytes of data", data(2, META_DATA_SUB_TYPE, 0, 1, 0););
    return !!bad; }
''')
