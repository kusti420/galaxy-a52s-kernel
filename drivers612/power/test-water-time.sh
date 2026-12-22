#!/bin/sh
# Exercise the driver's actual callbacks with independent calendar and boot clocks.
set -eu
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
source=src/usb/typec/manager/usb_typec_manager_hwparam.c
cat > "$tmp/test.c" <<'C'
#include <stdio.h>
#include <stdbool.h>
#include <string.h>
#define IS_ENABLED(x) (x)
#define MODULE_AUTHOR(x)
#define MODULE_LICENSE(x)
#define MODULE_DESCRIPTION(x)
#define DEFINE_SPINLOCK(x) int x
#define spin_lock_irqsave(x,f) ((void)(x), (f)=0)
#define spin_unlock_irqrestore(x,f) ((void)(x),(void)(f))
#define INIT_DELAYED_WORK(w,f) ((void)(f))
#define schedule_delayed_work(w,t) ((void)0)
struct timespec64 { long tv_sec; };
struct delayed_work { int dummy; };
struct work_struct;
static long boot, wall;
static int lp;
#define ktime_get_real_ts64(t) ((t)->tv_sec=wall)
#define ktime_get_boottime_seconds() boot
#define is_lpcharge_pdic_param() lp
enum { USB_SPEED_HIGH, USB_SPEED_SUPER, USB_CCIC_WATER_INT_COUNT,
 USB_CCIC_DRY_INT_COUNT, USB_CLIENT_SUPER_SPEED_COUNT, USB_CLIENT_HIGH_SPEED_COUNT,
 USB_CCIC_WATER_TIME_DURATION, USB_CCIC_WATER_VBUS_COUNT, USB_CCIC_WATER_LPM_VBUS_COUNT,
 USB_CCIC_WATER_VBUS_TIME_DURATION, USB_CCIC_WATER_LPM_VBUS_TIME_DURATION };
C
sed '/^#include/d' "$source" >> "$tmp/test.c"
cat >> "$tmp/test.c" <<'C'
static int failures, checks;
static void check(int key, unsigned long expected)
{
 unsigned long got = manager_hw_param_update(key);
 checks++;
 if (got != expected) {
  fprintf(stderr,"case %d key %d expected %lu got %lu\n", checks,key,expected,got);
  failures++;
 }
}
int main(void)
{
 long jumps[]={0,-3600,3600,86400};
 for (lp=0;lp<2;lp++) {
  int seconds=lp?USB_CCIC_WATER_LPM_VBUS_TIME_DURATION:USB_CCIC_WATER_VBUS_TIME_DURATION;
  int charges=lp?USB_CCIC_WATER_LPM_VBUS_COUNT:USB_CCIC_WATER_VBUS_COUNT;
  for (int i=0;i<4;i++) {
   manager_hw_param_init();
   boot=100; wall=1790000000;
   water_dry_time_update(1); wVbus_time_update(1);
   boot+=120; wall+=120+jumps[i];
   water_dry_time_update(0); wVbus_time_update(0);
   check(USB_CCIC_WATER_TIME_DURATION,2);
   check(seconds,CONFIG_BATTERY_SAMSUNG?120:0);
   check(charges,1); check(charges,0);
   check(USB_CCIC_WATER_INT_COUNT,1); check(USB_CCIC_DRY_INT_COUNT,1);
  }
  water_dry_time_update(1); wVbus_time_update(1);
  boot+=59; wall-=900;
  check(USB_CCIC_WATER_TIME_DURATION,0);
  check(lp?USB_CCIC_WATER_VBUS_TIME_DURATION:USB_CCIC_WATER_LPM_VBUS_TIME_DURATION,0);
  check(seconds,CONFIG_BATTERY_SAMSUNG?59:0);
  boot+=86401; wall+=86401;
  water_dry_time_update(0); wVbus_time_update(0);
  boot+=180; wall+=180;
  water_dry_time_update(0); wVbus_time_update(0);
  check(USB_CCIC_WATER_TIME_DURATION,1441);
  check(USB_CCIC_WATER_TIME_DURATION,0);
  check(seconds,CONFIG_BATTERY_SAMSUNG?86401:0); check(seconds,0);
 }
 printf("battery=%d checks=%d failures=%d\n",CONFIG_BATTERY_SAMSUNG,checks,failures);
 return failures!=0;
}
C
for battery in 1 0; do
 "${CC:-cc}" -DCONFIG_BATTERY_SAMSUNG=$battery -Wall -Werror "$tmp/test.c" -o "$tmp/test"
 "$tmp/test"
done
