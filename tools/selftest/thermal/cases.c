#include "sec_battery.h"
#include "sb_full_soc.h"
#include "values.h"

void say(const char *);
void finish(unsigned long) __attribute__((noreturn));
void cases(void);
int muic_set_hiccup_mode(int value);

#define REQUIRE(test)                                                       \
	do {                                                                \
		if (!(test)) {                                              \
			say("FAIL " __stringify(__LINE__) ": " #test "\n"); \
			finish(1);                                          \
		}                                                           \
	} while (0)

/* The test records the actual driver's requests to the vote and status services. */
struct vote_record {
	int enabled;
	int value;
};
enum channel { CHGEN, FCC, FV, IV, TOPOFF, INPUT, DC_FV, CHANNELS };
static struct vote_record records[CHANNELS];
static struct vote_record connector_voltage;
static struct sec_battery_info bat;
static sec_battery_platform_data_t pdata;
static bool full;
static int hiccup;

void _sec_vote(struct sec_vote *vote, int id, int en, int value,
	       const char *function, int line)
{
	struct vote_record *record = (void *)vote;
	REQUIRE(record >= records && record < records + ARRAY_SIZE(records));
	if (id == VOTER_MUIC_ABNORMAL && record == &records[IV]) {
		connector_voltage.enabled = en;
		connector_voltage.value = value;
	} else if (id == VOTER_SWELLING) {
		record->enabled = en;
		record->value = value;
	} else {
		REQUIRE(id == VOTER_CHANGE_CHGMODE || id == VOTER_FULL_CHARGE);
	}
}

int get_sec_voter_status(struct sec_vote *vote, int id, int *v)
{
	REQUIRE(id == VOTER_SWELLING && vote == bat.chgen_vote);
	*v = ((struct vote_record *)vote)->value;
	return 0;
}

void sec_bat_set_current_event(struct sec_battery_info *b, unsigned int v,
			       unsigned int mask)
{
	b->current_event = (b->current_event & ~mask) | (v & mask);
}

void sec_bat_set_charging_status(struct sec_battery_info *b, int v)
{
	b->status = v;
}
void sec_bat_set_health(struct sec_battery_info *b, int v)
{
	b->health = v;
}
unsigned int sec_bat_get_lpmode(void)
{
	return 0;
}
int muic_set_hiccup_mode(int v)
{
	hiccup = v;
	return 0;
}
bool is_full_capacity(struct sb_full_soc *fs)
{
	return false;
}
bool sec_bat_check_fullcharged(struct sec_battery_info *b)
{
	return full;
}
const char *sb_get_ct_str(int ct)
{
	return "USB_CDP";
}
int _printk(const char *fmt, ...)
{
	return 0;
}

static void reset(void)
{
	__builtin_memset(&bat, 0, sizeof(bat));
	__builtin_memset(records, 0, sizeof(records));
	connector_voltage = (struct vote_record){ 0 };
	bat.pdata = &pdata;
	bat.cable_type = SEC_BATTERY_CABLE_USB_CDP;
	bat.status = POWER_SUPPLY_STATUS_CHARGING;
	bat.health = POWER_SUPPLY_HEALTH_GOOD;
	bat.thermal_zone = BAT_THERMAL_NORMAL;
	bat.temperature = 250;
	bat.voltage_now = 3900;
	bat.capacity = 50;
	bat.overheatlimit_threshold = DT_overheatlimit_threshold;
	bat.overheatlimit_recovery = DT_overheatlimit_recovery;
	bat.chgen_vote = (void *)&records[CHGEN];
	bat.fcc_vote = (void *)&records[FCC];
	bat.fv_vote = (void *)&records[FV];
	bat.iv_vote = (void *)&records[IV];
	bat.topoff_vote = (void *)&records[TOPOFF];
	bat.input_vote = (void *)&records[INPUT];
	bat.dc_fv_vote = (void *)&records[DC_FV];
	full = false;
	hiccup = 0;
	sec_bat_set_threshold(&bat, bat.cable_type);
}

static void step(int temp, int zone)
{
	bat.temperature = temp;
	sec_bat_thermal_check(&bat);
	REQUIRE(bat.thermal_zone == zone);
}
static void mode(int value)
{
	REQUIRE(records[CHGEN].enabled && records[CHGEN].value == value);
}

void cases(void)
{
#define SET_DT(k) pdata.k = DT_##k
	SET_DT(wire_cold_cool3_thresh);
	SET_DT(wire_cool3_cool2_thresh);
	SET_DT(wire_cool2_cool1_thresh);
	SET_DT(wire_cool1_normal_thresh);
	SET_DT(wire_normal_warm_thresh);
	SET_DT(wire_warm_overheat_thresh);
	SET_DT(wire_warm_current);
	SET_DT(wire_cool3_current);
	SET_DT(wire_cool2_current);
	SET_DT(wire_cool1_current);
	SET_DT(high_temp_float);
	SET_DT(low_temp_float);
	SET_DT(swelling_high_rechg_voltage);
	SET_DT(temp_check_count);
	SET_DT(full_check_current_2nd);
	pdata.bat_thm_info.check_type = DT_temp_check_type;
	pdata.usb_thm_info.check_type = DT_usb_temp_check_type;
	pdata.buck_recovery_margin =
		50; /* DT-parser fallback; property absent. */
	pdata.low_temp_cool3_float = pdata.low_temp_float;
	REQUIRE(DT_temp_check_count == 1);
	reset();
	step(181, BAT_THERMAL_NORMAL);
	step(180, BAT_THERMAL_COOL1);
	mode(SEC_BAT_CHG_MODE_CHARGING);
	REQUIRE(records[FCC].value == 2700);
	step(151, BAT_THERMAL_COOL1);
	step(150, BAT_THERMAL_COOL2);
	REQUIRE(records[FCC].value == 1047);
	step(51, BAT_THERMAL_COOL2);
	step(50, BAT_THERMAL_COOL3);
	REQUIRE(records[FCC].value == 437);
	step(1, BAT_THERMAL_COOL3);
	step(0, BAT_THERMAL_COLD);
	mode(SEC_BAT_CHG_MODE_CHARGING_OFF);
	REQUIRE(bat.status == POWER_SUPPLY_STATUS_NOT_CHARGING &&
		bat.health == POWER_SUPPLY_HEALTH_COLD);
	step(19, BAT_THERMAL_COLD);
	step(20, BAT_THERMAL_COOL3);
	mode(SEC_BAT_CHG_MODE_CHARGING);
	REQUIRE(bat.status == POWER_SUPPLY_STATUS_CHARGING &&
		bat.health == POWER_SUPPLY_HEALTH_GOOD);
	step(69, BAT_THERMAL_COOL3);
	step(70, BAT_THERMAL_COOL2);
	step(169, BAT_THERMAL_COOL2);
	step(170, BAT_THERMAL_COOL1);
	step(199, BAT_THERMAL_COOL1);
	step(200, BAT_THERMAL_NORMAL);
	REQUIRE(!records[CHGEN].enabled && !records[FCC].enabled);
	say("PASS wired cold-side thresholds 180/150/50/0, hysteretic recovery 20/70/170/200, charging stop and restart\n");

	reset();
	step(419, BAT_THERMAL_NORMAL);
	step(420, BAT_THERMAL_WARM);
	mode(SEC_BAT_CHG_MODE_CHARGING);
	REQUIRE(records[FCC].enabled && records[FCC].value == 1563 &&
		records[FV].enabled && records[FV].value == 4150);
	REQUIRE(records[TOPOFF].enabled && records[TOPOFF].value == 225);
	step(499, BAT_THERMAL_WARM);
	step(500, BAT_THERMAL_OVERHEAT);
	mode(SEC_BAT_CHG_MODE_CHARGING_OFF);
	REQUIRE(bat.status == POWER_SUPPLY_STATUS_NOT_CHARGING &&
		bat.health == POWER_SUPPLY_HEALTH_OVERHEAT);
	step(481, BAT_THERMAL_OVERHEAT);
	step(480, BAT_THERMAL_WARM);
	mode(SEC_BAT_CHG_MODE_CHARGING);
	REQUIRE(bat.status == POWER_SUPPLY_STATUS_CHARGING &&
		bat.health == POWER_SUPPLY_HEALTH_GOOD);
	step(401, BAT_THERMAL_WARM);
	step(400, BAT_THERMAL_NORMAL);
	REQUIRE(!records[CHGEN].enabled && !records[FV].enabled);
	say("PASS warm/overheat 420/500, recovery 480/400, stop/restart and warm FCC/FV\n");

	reset();
	bat.voltage_now = 4151;
	step(500, BAT_THERMAL_OVERHEAT);
	mode(SEC_BAT_CHG_MODE_BUCK_OFF);
	bat.voltage_now = 4100;
	step(500, BAT_THERMAL_OVERHEAT);
	mode(SEC_BAT_CHG_MODE_BUCK_OFF);
	bat.voltage_now = 4099;
	step(500, BAT_THERMAL_OVERHEAT);
	mode(SEC_BAT_CHG_MODE_CHARGING_OFF);
	reset();
	bat.voltage_now = 4150;
	step(500, BAT_THERMAL_OVERHEAT);
	mode(SEC_BAT_CHG_MODE_CHARGING_OFF);
	reset();
	bat.voltage_now = 4000;
	step(420, BAT_THERMAL_WARM);
	mode(SEC_BAT_CHG_MODE_CHARGING);
	reset();
	bat.voltage_now = 4001;
	step(420, BAT_THERMAL_WARM);
	mode(SEC_BAT_CHG_MODE_CHARGING_OFF);
	reset();
	bat.voltage_now = 4150;
	step(420, BAT_THERMAL_WARM);
	mode(SEC_BAT_CHG_MODE_CHARGING_OFF);
	reset();
	bat.voltage_now = 4151;
	step(420, BAT_THERMAL_WARM);
	mode(SEC_BAT_CHG_MODE_BUCK_OFF);
	bat.voltage_now = 4100;
	step(420, BAT_THERMAL_WARM);
	mode(SEC_BAT_CHG_MODE_BUCK_OFF);
	bat.voltage_now = 4099;
	step(420, BAT_THERMAL_WARM);
	mode(SEC_BAT_CHG_MODE_CHARGING_OFF);
	bat.voltage_now = 4001;
	step(420, BAT_THERMAL_WARM);
	mode(SEC_BAT_CHG_MODE_CHARGING_OFF);
	bat.voltage_now = 4000;
	step(420, BAT_THERMAL_WARM);
	mode(SEC_BAT_CHG_MODE_CHARGING);
	full = true;
	step(420, BAT_THERMAL_WARM);
	mode(SEC_BAT_CHG_MODE_CHARGING_OFF);
	say("PASS 4150/4151mV hot buck cutoff, 4100/4099mV buck recovery, 4001/4000mV warm recharge, stubbed full-charge input\n");

	reset();
	step(699, BAT_THERMAL_OVERHEAT);
	step(700, BAT_THERMAL_OVERHEATLIMIT);
	mode(SEC_BAT_CHG_MODE_BUCK_OFF);
	REQUIRE(bat.status == POWER_SUPPLY_STATUS_NOT_CHARGING &&
		bat.health == POWER_SUPPLY_EXT_HEALTH_OVERHEATLIMIT &&
		hiccup == 1);
	REQUIRE(connector_voltage.enabled &&
		connector_voltage.value == SEC_INPUT_VOLTAGE_5V);
	step(681, BAT_THERMAL_OVERHEATLIMIT);
	step(680, BAT_THERMAL_OVERHEAT);
	mode(SEC_BAT_CHG_MODE_CHARGING_OFF);
	say("PASS USB thermistor disabled in shipped DT: battery-temperature overheat-limit 700/680, hiccup request recorded\n");
	reset();
	pdata.temp_check_count =
		2; /* Synthetic coverage distinct from shipped count=1. */
	step(420, BAT_THERMAL_NORMAL);
	REQUIRE(bat.bat_thm_count == 1 && !records[CHGEN].enabled);
	step(250, BAT_THERMAL_NORMAL);
	REQUIRE(bat.bat_thm_count == 1);
	step(500, BAT_THERMAL_OVERHEAT);
	REQUIRE(bat.bat_thm_count == 0);
	mode(SEC_BAT_CHG_MODE_CHARGING_OFF);
	say("PASS synthetic count=2: pending count survives normal sample and different destination; shipped count=1 qualifies first crossing\n");
}
