"""test-tdls-peers.py WORK: the TDLS peer list when the answer is late, flushed or never queued. Red without qcacld-0046."""
import sys
from pathlib import Path
from lenhost import *
Q = Path(sys.argv[1])/'qcacld-3.0'; I = Q/'components/tdls/dispatcher/inc/wlan_tdls_public_structs.h'
U = Q/'components/tdls/dispatcher/src/wlan_tdls_ucfg_api.c'; M = Q/'components/tdls/core/src/wlan_tdls_main.c'; O = Q/'os_if/tdls/src/wlan_cfg80211_tdls.c'
new = [n for n in ('tdls_get_all_peers_flush_callback',) if n in U.read_text()]; newo = [n for n in ('tdls_set_user_cmd_buf',) if n in O.read_text()]
run(r'''
#include <stdarg.h>
#include <errno.h>
#define osif_err NOLOG
#define osif_debug NOLOG
#define tdls_err NOLOG
#define tdls_notice NOLOG
#define QDF_MAC_ADDR_SIZE 6
#define QDF_MAC_ADDR_FMT "%02x:%02x"
#define QDF_MAC_ADDR_REF(a) (a)[0], (a)[5]
#define WLAN_TDLS_PEER_LIST_SIZE 2
#define TDLS_CAP_SUPPORTED 1
#define TDLS_IS_LINK_CONNECTED(p) 1
#define WAIT_TIME_FOR_TDLS_USER_CMD 11000
#define msecs_to_jiffies(x) (x)
enum { QDF_MODULE_ID_HDD, QDF_MODULE_ID_TDLS, QDF_MODULE_ID_OS_IF, TDLS_CMD_GET_ALL_PEERS, WLAN_TDLS_NB_ID };
enum tdls_event_type { TDLS_EVENT_MGMT_TX_ACK_CNF, TDLS_EVENT_ADD_PEER, TDLS_EVENT_DEL_PEER, TDLS_EVENT_DISCOVERY_REQ, TDLS_EVENT_TEARDOWN_REQ, TDLS_EVENT_SETUP_REQ, TDLS_EVENT_USER_CMD, TDLS_EVENT_ANTENNA_SWITCH };
typedef int spinlock_t; /* 7: ready, 1: held */ struct completion { int done; };
#define spin_lock_init(l) (*(l) = 7)
#define spin_lock(l) do { CHECK(*(l) == 7); *(l) = 1; } while (0)
#define spin_unlock(l) do { CHECK(*(l) == 1); *(l) = 7; } while (0)
#define init_completion(c) ((c)->done = 0)
#define QDF_STATUS_E_FAULT 99
#define complete(c) ((c)->done = 1)
#define reinit_completion(c) ((c)->done = 0)
static int scnprintf(char *b, size_t n, const char *f, ...) { va_list a; va_start(a, f); int r = n ? vsnprintf(b, n, f, a) : 0; va_end(a); return n && r >= (int)n ? (int)n - 1 : r; }
#define qdf_scnprintf scnprintf
static long strscpy(char *d, const char *s, size_t n) { size_t l = strnlen(s, n); if (!n) return -7; if (l == n) l--; memcpy(d, s, l); d[l] = 0; return l; }
struct vdev_osif_priv { struct osif_tdls_vdev *osif_tdls; }; struct wlan_objmgr_vdev { int ref; struct vdev_osif_priv *os; };
static int vdev_ref(struct wlan_objmgr_vdev *v) { v->ref++; return 0; }
#define wlan_objmgr_vdev_try_get_ref(v, i) vdev_ref(v)
#define wlan_objmgr_vdev_release_ref(v, i) ((v)->ref--)
#define wlan_vdev_get_ospriv(v) ((v)->os)
#define wlan_vdev_is_up(v) QDF_STATUS_SUCCESS
#define wlan_cfg80211_update_tdls_peers_rssi(v)
#define wlan_cfg80211_tdls_indicate_discovery(i)
#define wlan_cfg80211_tdls_indicate_teardown(i)
#define wlan_cfg80211_tdls_indicate_setup(i)
struct scheduler_msg { void *bodyptr; QDF_STATUS (*callback)(struct scheduler_msg *), (*flush_callback)(struct scheduler_msg *); int type; };
static struct scheduler_msg q[4]; static int qn, refuse, stall, live;
static QDF_STATUS scheduler_post_message(int a, int b, int c, struct scheduler_msg *m) { if (refuse) return QDF_STATUS_E_FAILURE; q[qn++] = *m; return 0; }
static void run_one(void) { struct scheduler_msg m = q[0]; if (!qn) return; memmove(q, q + 1, sizeof(*q) * --qn); m.callback(&m); }
static unsigned long wait_for_completion_timeout(struct completion *c, int t) { if (!stall) run_one(); return c->done; }
struct qdf_mac { uint8_t bytes[6]; }; typedef struct node { struct node *next; } qdf_list_node_t; typedef struct { qdf_list_node_t *head; } qdf_list_t;
struct tdls_peer { qdf_list_node_t node; struct qdf_mac peer_mac; int tdls_support, rssi; };
#define qdf_container_of(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
#define qdf_list_peek_front(l, n) ((*(n) = (l)->head) ? 0 : 1)
#define qdf_list_peek_next(l, c, n) ((*(n) = (c)->next) ? 0 : 1)
struct tdls_vdev_priv_obj { qdf_list_t peer_list[WLAN_TDLS_PEER_LIST_SIZE]; } tv;
#define wlan_vdev_get_tdls_vdev_obj(v) (&tv)
''' + struct(I, 'tdls_osif_indication') + struct(I, 'tdls_get_all_peers') + struct(Q/'os_if/tdls/inc/wlan_cfg80211_tdls.h', 'osif_tdls_vdev') + r'''
struct tdls_soc_priv_obj { void (*tdls_event_cb)(void *, enum tdls_event_type, struct tdls_osif_indication *); void *tdls_evt_cb_data; } soc;
#define wlan_vdev_get_tdls_soc_obj(v) (&soc)
''' + fn(M, '__tdls_get_all_peers_from_list', 'tdls_get_all_peers_from_list') + '''
static QDF_STATUS tdls_process_cmd(struct scheduler_msg *m) { tdls_get_all_peers_from_list(m->bodyptr); return 0; }
''' + fn(U, *new, 'ucfg_tdls_get_all_peers') + fn(O, *newo, 'wlan_cfg80211_tdls_osif_priv_init', 'wlan_cfg80211_tdls_event_callback', 'wlan_cfg80211_tdls_get_all_peers') + r'''
static struct vdev_osif_priv os; static struct wlan_objmgr_vdev v = { 1, &os }; static struct tdls_peer pe = { {0}, {{2, 0, 0, 0, 0, 9}}, 1, -40 };
static int get(char *b, int n) { return wlan_cfg80211_tdls_get_all_peers(&v, b, n); }
static bool has(const char *b, int r) { return r == strlen(b) && strstr(b, "MAC") && strstr(b, "02:09   Y  Y  -40\n"); }
int main(void) {
    wlan_cfg80211_tdls_osif_priv_init(&v);
    soc.tdls_event_cb = wlan_cfg80211_tdls_event_callback; tv.peer_list[1].head = &pe.node; char *b = malloc(2048), *c = malloc(100);
    T("valid: list with one peer", int r = get(b, 2048); CHECK(has(b, r)); CHECK(v.ref == 1 && !qn); r = get(b, 2048); CHECK(has(b, r)););
    T("valid: short buffer", int r = get(c, 60); CHECK(r == strlen(c) && r < 60 && strstr(c, "MAC")););
    T("late answer after the caller is gone", stall = 1; int r = get(b, 2048); CHECK(r > 0 && strstr(b, "timed out")); free(b); run_one(); CHECK(v.ref == 1 && !os.osif_tdls->tdls_user_cmd_comp.done););
    T("late answer, then a caller with a short buffer", stall = 1; get(b, 2048); free(b); stall = 0; int r = get(c, 60); CHECK(r == strlen(c) && r < 60); run_one(); CHECK(v.ref == 1 && !qn););
    T("queue flushed after the timeout", stall = 1; get(b, 2048); CHECK(q[0].flush_callback && v.ref == 2); q[0].flush_callback(&q[0]); CHECK(v.ref == 1););
    T("message not queued: no wait", refuse = 1; int r = get(b, 2048); CHECK(r > 0 && strstr(b, "failed") && v.ref == 1););
    T("late answer after a request that was not queued", stall = 1; get(b, 2048); refuse = 1; get(b, 2048); free(b); run_one(); CHECK(v.ref == 1););
    return !!bad; }
''')
