"""Compile the driver's actual request and notification functions against a delayed queue."""
from pathlib import Path
import subprocess
import tempfile

source = Path(__file__).with_name('a52sxq_sd_ioerror.c').read_text()
code = source[source.index('#define SD_HOST_DEV'):source.index('static struct tracepoint *sd_tp;')]
code += source[source.index('static int sd_test_set'):source.index('static const struct kernel_param_ops sd_test_ops')]
prelude = r"""
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
#include <stdlib.h>
typedef uint32_t u32;
typedef uint64_t u64;
typedef int spinlock_t;
struct kernel_param {};
struct work_struct {};
struct kind { const char *name; };
struct device { const char *name; struct kind *class, *bus; int kobj, refs; };
struct mmc_card { int type; struct device dev; u32 raw_cid[4]; };
struct mmc_host { struct device *parent; struct mmc_card *card; };
struct mmc_command { int opcode, error; u32 resp[4]; };
struct mmc_request { struct mmc_command *cmd, *data, *stop; };
#define __SPIN_LOCK_UNLOCKED(x) 0
#define DECLARE_WORK(name,fn) int name __attribute__((unused))
#define pr_info(...)
#define pr_err(...)
#define pr_warn(...)
#define dev_name(d) ((d)->name)
#define container_of(p,t,m) ((t *)((char *)(p) - offsetof(t,m)))
#define READ_ONCE(v) (v)
#define WRITE_ONCE(v,w) ((v)=(w))
#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))
#define sysfs_emit(buf,...) sprintf(buf,__VA_ARGS__)
#define sysfs_streq(a,b) (!strcmp(a,b))
#define KOBJ_CHANGE 1
#define MMC_TYPE_SD 1
#define MMC_STOP_TRANSMISSION 12
#define MMC_SEND_STATUS 13
#define MMC_READ_SINGLE_BLOCK 17
#define MMC_READ_MULTIPLE_BLOCK 18
#define MMC_WRITE_BLOCK 24
#define MMC_WRITE_MULTIPLE_BLOCK 25
#define R1_ERROR (1<<19)
#define R1_CC_ERROR (1<<20)
#define R1_CARD_ECC_FAILED (1<<21)
#define R1_WP_VIOLATION (1<<26)
#define R1_OUT_OF_RANGE (1U<<31)
static int locks, depth, sends, lookups, fail, swap_stage;
static bool queued;
static const char *scenario;
#define CHECK(c) do { if (!(c)) { fprintf(stderr, "%s:%d: %s failed\n", scenario, __LINE__, #c); exit(1); } } while (0)
#define spin_lock_irqsave(l,f) do { (f)=0; locks++; CHECK(!depth++); } while (0)
#define spin_unlock_irqrestore(l,f) do { (void)(f); CHECK(!--depth); } while (0)
#define schedule_work(w) (queued=true)
static struct kind bus={"mmc"}, cls={"mmc_host"};
static struct device slot={.name="8804000.sdhci"}, other={.name="other"}, hostdev={.class=&cls}, sec;
static struct mmc_card a={MMC_TYPE_SD,{.bus=&bus},{0,1,2,3}}, b={MMC_TYPE_SD,{.bus=&bus},{0,1,2,4}};
static struct mmc_host host={&slot,&a};
static struct mmc_command cmd={.opcode=17}, data;
static struct mmc_request req={&cmd,&data,NULL};
static char payload[32];
static void swap(void) { abort(); }
static int yes, no;
static struct device *ref(struct device *d) { CHECK(!depth); if (d) d->refs++; return d; }
static void put_device(struct device *d) { CHECK(!depth); if (d) CHECK(--d->refs>=0); }
#define platform_bus_type bus
struct device *bus_find_device_by_name(void *p, void *s, const char *n)
{
	lookups++;
	CHECK(!strcmp(n,slot.name));
	return ref(&slot);
}
struct device *device_find_child(struct device *p, void *x, int (*match)(struct device *,void *))
{
	struct device *d=p==&slot ? &hostdev : host.card ? &host.card->dev : NULL;
	return ref(d && match(d,x) ? d : NULL);
}
struct device *sec_dev_get_by_name(const char *n)
{
	if (swap_stage==1) swap();
	return ref(&sec);
}
static int kobject_uevent_env(int *k, int action, char **env)
{
	CHECK(!depth && !strcmp(env[0],"DEVNAME=sdcard"));
	sends++;
    yes += !strcmp(env[1],"IOERROR=YES");
    no += !strcmp(env[1],"IOERROR=NoCard");
	strcpy(payload,env[1]);
	if (swap_stage==2) swap();
	return fail;
}
"""
driver = r"""
int main(void) {
    scenario = "compat";
    cmd.opcode = 24;

    struct mmc_command c = {24,0,{R1_WP_VIOLATION}};
    struct mmc_request r = {&c};
    for (int i=0;i<99;i++) sd_req_done(NULL,&host,&r);
    if (queued || sd_err.wp != 99) return 2;
    sd_req_done(NULL,&host,&r);
    if (!queued || sd_test_set("bogus",NULL) != -EINVAL) return 3;
    if (sd_test_set("NoCard",NULL)) return 4;
    queued = false;
    sd_ioerror_fn(NULL);
    printf("YES=%d NoCard=%d\n",yes,no);
    c.resp[0] = 0;
    sd_req_done(NULL,&host,&r);
    if (sd_err.wp != 100) return 5;
    host.card = &b;
    sd_req_done(NULL,&host,&r);
    printf("replacement wp=%u noti=%u\n",sd_err.wp,sd_err.noti);
    int overlap = yes != 1 || no != 1 || sd_err.wp || sd_err.noti;
    const int sent = yes;
    c.resp[0] = R1_WP_VIOLATION;
    for (int i=0;i<100;i++) sd_req_done(NULL,&host,&r);
    if (!queued) return 7;
    host.card = &a;
    c.resp[0] = 0;
    sd_req_done(NULL,&host,&r);
    sd_ioerror_fn(NULL);
    printf("stale sends=%d wp=%u noti=%u\n",yes-sent,sd_err.wp,sd_err.noti);
    if (yes != sent || sd_err.noti || sd_err.wp) return 8;
    yes = no = queued = 0;
    if (sd_test_set("NoCard",NULL)) return 9;
    c.resp[0] = R1_WP_VIOLATION;
    for (int i=0;i<100;i++) sd_req_done(NULL,&host,&r);
    if (!queued) return 10;
    queued=false;
    sd_ioerror_fn(NULL);
    printf("reverse YES=%d NoCard=%d\n",yes,no);
    int reverse = yes != 1 || no != 1;
    fail = -EIO;
    int rc = sd_test_set("NO",NULL);
    printf("failed diagnostic rc=%d expected=%d\n",rc,-EIO);
    return overlap || reverse || rc != -EIO;
}
"""
if 'struct sd_counts {' in source:
    driver = driver.replace('sd_err.wp','sd_err.counts.wp').replace('sd_err.noti','sd_err.counts.noti')
with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
    binary = Path(tmp) / 'events'
    subprocess.run(['cc','-std=c11','-Werror','-x','c','-','-o',binary],
                   input=prelude + code + driver, text=True, check=True)
    raise SystemExit(subprocess.run([binary]).returncode)
