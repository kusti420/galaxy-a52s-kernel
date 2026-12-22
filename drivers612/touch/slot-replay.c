#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdbool.h>
#include <stdint.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
#define __packed __attribute__((packed))
#define max(a, b) ((a) > (b) ? (a) : (b))
#define max_t(t, a, b) ((t)(a) > (t)(b) ? (t)(a) : (t)(b))
enum {
    SEC_TS_COORDINATE_ACTION_NONE,
    SEC_TS_COORDINATE_ACTION_PRESS,
    SEC_TS_COORDINATE_ACTION_MOVE,
    SEC_TS_COORDINATE_ACTION_RELEASE,
    SEC_TS_COORDINATE_ACTION_FORCE_RELEASE
};
#define SEC_TS_SUPPORT_TOUCH_COUNT 10
#define SEC_INPUT_STATE_POWER_ON 2
enum {
    ABS_MT_PRESSURE = 1,
    MT_TOOL_FINGER,
    BTN_TOUCH,
    BTN_TOOL_FINGER,
    BTN_PALM,
    ABS_MT_POSITION_X,
    ABS_MT_POSITION_Y,
    ABS_MT_TOUCH_MAJOR,
    ABS_MT_TOUCH_MINOR
};
#include "slot-types.h"
struct wk {
    struct {
        struct {
            void *func;
            int entry;
        } work;
    } work;
};
struct input_dev {
    int x;
};
struct sec_ts_plat_data {
    struct input_dev *input_dev;
    struct sec_ts_coordinate coord[10], prev_coord[10];
    int touch_count, power_state;
    unsigned palm_flag;
    bool support_mt_pressure, fill_slot;
    u8 print_info_cnt_release;
    struct {
        int check_multi, all_finger_count, multi_count;
    } hw_param;
    struct {
        struct {
            void *func;
            int entry;
        } work;
    } interrupt_notify_work;
};
struct device {
    void *platform_data;
};
struct i2c_client {
    struct device dev;
};
struct stm_ts_data {
    struct sec_ts_plat_data *plat_data;
    struct i2c_client *client;
    int game_mode;
};
static char ev[4096];
static int en, slot, down[10], btn, notes;
#define E(...) (en += snprintf(ev + en, sizeof(ev) - en, __VA_ARGS__))
static void input_mt_slot(void *d, int s) {
    slot = s;
    E("s%d ", s);
}
static void input_mt_report_slot_state(void *d, int t, int a) {
    down[slot] = a;
    E("d%d ", a);
}
static void input_report_key(void *d, int k, int v) {
    if (k == BTN_TOUCH)
        btn = v;
    E("k%d=%d ", k, !!v);
}
static void input_report_abs(void *d, int k, int v) { E("a%d=%d ", k, v); }
#define input_err(...) ((void)0)
#define input_info(...) ((void)0)
#define input_dbg(...) ((void)0)
#define IS_ERR_OR_NULL(x) (!(x))
#define list_empty(x) 1
static void schedule_work(void *w) {
    notes++;
    E("N ");
}
static void sec_input_coord_log(struct device *d, u8 t, int a) {}
#include "slot-driver.h"
int main(int argc, char **argv) {
    int mode = atoi(argv[1]);
    static struct sec_ts_plat_data p;
    static struct input_dev id;
    struct i2c_client cl = {{&p}};
    struct stm_ts_data ts = {&p, &cl};
    p.input_dev = &id;
    p.power_state = SEC_INPUT_STATE_POWER_ON;
    p.support_mt_pressure = 1;
    p.interrupt_notify_work.work.func = &p;
    long stuck = 0, wrong = 0, cases = 0;
    for (int seq = 0; seq < 20000; seq++) {
        srand(seq);
        int real[10] = {0};
        int n = 1 + rand() % 60;
        for (int i = 0; i < n + 10; i++) {
            struct stm_ts_event_coordinate e;
            u8 b[sizeof e];
            for (unsigned k = 0; k < sizeof e; k++)
                b[k] = rand();
            memcpy(&e, b, sizeof e);
            int t = i < n ? rand() % 10 : i - n, ty[] = {0, 0, 0, 3, 5, 6},
                type = ty[rand() % 6], a;
            e.tid = t;
            if (i >= n) {
                if (!real[t])
                    continue;
                a = 3;
                real[t] = 0;
            } /* final lift of every finger */
            else if (!real[t]) {
                a = 1;
                real[t] = 1;
            } else {
                a = rand() % 4 ? 2 : 3;
                if (a == 3)
                    real[t] = 0;
            }
            if (mode && i < n) {
                int r = rand() % 12; /* abnormal: duplicate press, empty event,
                                        unknown type, press seen as move */
                if (r == 0 && a == 2)
                    a = 1;
                else if (r == 1 && a == 2)
                    a = 0;
                else if (r == 2 && a == 2)
                    type = (int[]){1, 2, 4, 7, 8}[rand() % 5];
                else if (r == 3 && a == 1)
                    a = 2;
            }
            if (mode && i >= n && rand() % 12 == 0)
                type = (int[]){1, 2, 4, 7, 8}[rand() % 5];
            e.tchsta = a;
            e.ttype_3_2 = type >> 2;
            e.ttype_1_0 = type & 3;
            en = 0;
            ev[0] = 0;
            stm_ts_coordinate_event(&ts, (u8 *)&e);
            if (!mode)
                puts(ev);
            int act = 0;
            for (int k = 0; k < 10; k++) {
                act += down[k];
                if (down[k] != real[k])
                    wrong++;
            }
            if (act != p.touch_count || btn != !!act)
                wrong++;
            cases++;
        }
        int act = 0;
        for (int k = 0; k < 10; k++)
            act += down[k];
        if (act || btn || p.touch_count || p.palm_flag)
            stuck++;
        memset(p.coord, 0, sizeof p.coord);
        memset(p.prev_coord, 0, sizeof p.prev_coord);
        p.touch_count = 0;
        p.palm_flag = 0;
        memset(down, 0, sizeof down);
        btn = 0;
    }
    fprintf(stderr,
            "%ld packets: wrong finger count after %ld, sequences ending with "
            "a finger/button/palm still down %ld of 20000\n",
            cases, wrong, stuck);
    return !cases || wrong || stuck;
}
