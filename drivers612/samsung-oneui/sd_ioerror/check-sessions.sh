#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Replay real tracepoint, worker and parameter callbacks with a synthetic MMC tree.
set -eu
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
{
cat <<'C'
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
static void swap(void);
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
	return fail == -ENODEV ? NULL : ref(&sec);
}
static int kobject_uevent_env(int *k, int action, char **env)
{
	CHECK(!depth && !strcmp(env[0],"DEVNAME=sdcard"));
	sends++;
	strcpy(payload,env[1]);
	if (swap_stage==2) swap();
	return fail;
}
C
sed -n '/^#define SD_HOST_DEV/,/^static struct tracepoint /{ /^static struct tracepoint /!p; }
	/^static int sd_.*(.*kernel_param /,/^}$/p' a52sxq_sd_ioerror.c
cat <<'C'
static void issue(int err, u32 status)
{
	data.error=err;
	cmd.resp[0]=status;
	sd_req_done(NULL,&host,&req);
}
static void swap(void) { host.card=&b; issue(0,0); }
static void drain(void)
{
	if (!queued) return;
	queued=false;
	sd_ioerror_fn(NULL);
}
static int noti(void) { char out[64]; sd_noti_get(out,NULL); return atoi(out); }
static int crc(void) {
	char out[256];
	sd_data_get(out,NULL);
	const char *v=strstr(out,"\"CRC\":\"");
	CHECK(v);
	return atoi(v+7);
}
static void threshold(u32 bit, int n) {
	for (int i=1;i<n;i++) issue(0,bit);
	CHECK(!queued);
	issue(0,bit);
	CHECK(queued);
}
#define CASE(n) (!strcmp(scenario,n))
int main(int argc, char **argv)
{
	scenario=argv[1];
	issue(-EILSEQ,0);
	CHECK(crc()==1);
	if (CASE("clean")) {
		locks=lookups=0;
		for (int i=0;i<10000;i++) issue(0,0);
		CHECK(!locks && !lookups && crc()==1);
	} else if (CASE("other")) {
		host.parent=&other; host.card=&b;
		issue(-EILSEQ,0);
		host.parent=&slot; host.card=&a;
		CHECK(crc()==1);
	} else if (CASE("reuse")) {
		a.raw_cid[3]++;
		issue(0,0);
		CHECK(crc()==0);
	} else if (CASE("reinsert")) {
		host.card=NULL; cmd.opcode=55; issue(0,0);
		host.card=&a; cmd.opcode=17; issue(0,0);
		CHECK(crc()==0);
	} else if (CASE("cleanB")) {
		swap(); CHECK(crc()==0);
		issue(-EILSEQ,0); CHECK(crc()==1);
	} else if (CASE("removed")) {
		host.card=NULL; CHECK(crc()==0);
	} else if (CASE("thresholds")) {
		threshold(R1_ERROR,1000); drain();
		threshold(R1_CARD_ECC_FAILED,1000); drain();
		threshold(R1_WP_VIOLATION,100); drain();
		threshold(R1_OUT_OF_RANGE,100); drain();
		CHECK(sends==4 && noti()==4 && !strcmp(payload,"IOERROR=YES"));
	} else if (CASE("nocard")) {
		host.card=NULL;
		CHECK(!sd_test_set("NoCard",NULL)); drain();
		CHECK(sends==1 && noti()==1 && !strcmp(payload,"IOERROR=NoCard"));
	} else if (CASE("testswap")) {
		CHECK(!sd_test_set("NO",NULL)); swap(); drain();
		CHECK(sends==1 && !noti() && !strcmp(payload,"IOERROR=NO"));
	} else if (CASE("resume")) {
		cmd.opcode=55; issue(-EILSEQ,0);
		CHECK(crc()==1);
	} else if (CASE("unrelated")) {
		host.parent=&other; host.card=NULL; issue(0,0);
		host.parent=&slot; host.card=&a; CHECK(crc()==1);
	} else if (CASE("firsterror")) {
		host.card=&b; issue(-EILSEQ,0);
		CHECK(crc()==1);
	} else if (CASE("reusequeued")) {
		threshold(R1_WP_VIOLATION,100);
		host.card=NULL; issue(0,0); host.card=&a; issue(0,0);
		drain(); CHECK(!noti() && !sends);
	} else if (CASE("reverse")) {
		CHECK(!sd_test_set("NoCard",NULL));
		threshold(R1_WP_VIOLATION,100);
		drain();
		CHECK(sends==2 && noti()==2 && !strcmp(payload,"IOERROR=YES"));
	} else if (CASE("interleave")) {
		threshold(R1_WP_VIOLATION,100);
		CHECK(!sd_test_set("NoCard",NULL));
		CHECK(queued && sends==1 && !strcmp(payload,"IOERROR=NoCard"));
		CHECK(!sd_test_set("NO",NULL));
		CHECK(queued && sends==2 && !strcmp(payload,"IOERROR=NO"));
		drain();
		CHECK(sends==3 && noti()==3 && !strcmp(payload,"IOERROR=YES"));
	} else if (CASE("errno") || CASE("nodev")) {
		fail=CASE("errno") ? -EIO : -ENODEV;
		CHECK(sd_test_set("YES",NULL)==fail);
		CHECK(!queued && !noti());
	} else if (CASE("test")) {
		CHECK(sd_test_set("bad",NULL)==-EINVAL && !queued);
		CHECK(!sd_test_set("NoCard",NULL)); drain();
		CHECK(sends==1 && noti()==1 && !strcmp(payload,"IOERROR=NoCard"));
	} else {
		threshold(R1_WP_VIOLATION,100);
		if (CASE("queued")) swap();
		if (CASE("gone")) host.card=NULL;
		if (CASE("lookup")) swap_stage=1;
		if (CASE("sending")) swap_stage=2;
		if (CASE("failed")) fail=1;
		if (CASE("requeue")) { swap(); for (int i=0; i<100; i++) issue(0,R1_WP_VIOLATION); }
		drain();
		CHECK(noti()==(int)CASE("requeue"));
		CHECK(sends==(CASE("sending")||CASE("failed")||CASE("requeue")));
	}
	CHECK(!depth && !slot.refs && !hostdev.refs && !a.dev.refs && !b.dev.refs && !sec.refs);
	printf("PASS %s\n",scenario);
}
C
} >"$tmp/test.c"
cc -Wall -Werror -std=gnu11 "$tmp/test.c" -o "$tmp/test"
rc=0
for c in reverse interleave errno nodev clean other thresholds test failed nocard testswap resume unrelated firsterror reusequeued cleanB reuse reinsert removed queued gone lookup sending requeue; do
	"$tmp/test" "$c" || rc=1
done
exit "$rc"
