/*
 * leds-sm5714-fled.c - SM5714 Flash-LEDs device driver
 *
 * Copyright (C) 2017 Samsung Electronics Co.Ltd
 *
 * This program is free software; you can redistribute it and/or modify
 * it under the terms of the GNU General Public License version 2 as
 * published by the Free Software Foundation.
 */

#include <linux/slab.h>
#include <linux/delay.h>
#include <linux/of.h>
#include <linux/of_gpio.h>
#include <linux/mfd/sm/sm5714/sm5714.h>
#include <linux/mfd/sm/sm5714/sm5714-private.h>
#include <linux/module.h>
#include <linux/moduleparam.h>
#include <linux/platform_device.h>

#define SM5714_FLED_VERSION "XXX.UA1"

static struct sm5714_fled_data *g_sm5714_fled;
extern void sm5714_request_default_power_src(void);
extern int muic_request_disable_afc_state(void);
extern int sm5714_muic_get_vbus_voltage(void);
extern int muic_check_fled_state(int enable, int mode);   /* mode:1 = FLED_MODE_TORCH, mode:2 = FLED_MODE_FLASH */
extern int sm5714_usbpd_check_fled_state(bool enable, u8 mode);

/*
 * a52sxq 6.12/6.18: the camera techpack (cam_flash_core.c, cam_sysfs_init.c) calls these. Keep
 * the prototypes identical to drivers612/camera/work/compat/linux/mfd/sm/sm5714/sm5714.h and
 * drivers612/camera/deps/sm5714-fled-stub, INCLUDING the parameter names: the GKI builds use
 * gendwarfksyms, whose CRC covers the DWARF parameter names, so "flash_data" instead of
 * "brightness" gives a different CRC and camera.ko (linked against the stub's Module.symvers)
 * would be refused ("disagrees about version of symbol sm5714_fled_mode_ctrl").
 */
int32_t sm5714_fled_mode_ctrl(int state, uint32_t brightness);
ssize_t sm5714_store(const char *buf);
ssize_t sm5714_show(char *buf);

static void fled_set_enable_push_event(int event_type)
{
	int current_op_status = sm5714_charger_oper_get_current_status();

	pr_info("sm5714-fled: %s : Set otg mode before flash_boost mode event_type=%d op_status=0x%x\n", __func__, event_type, current_op_status);

	if ((current_op_status & 0x20) || (current_op_status & 0x10)) {
		sm5714_charger_oper_push_event(event_type, 1);
		mdelay(2);				
	} else {
		sm5714_charger_oper_push_event(SM5714_CHARGER_OP_EVENT_USB_OTG, 1);
		mdelay(2);
		sm5714_charger_oper_push_event(event_type, 1);
		sm5714_charger_oper_push_event(SM5714_CHARGER_OP_EVENT_USB_OTG, 0);
	}
}

static void fled_set_disable_push_event(int event_type)
{
	sm5714_charger_oper_push_event(event_type, 0);
}

static int fled_set_mode(struct sm5714_fled_data *fled, u8 mode)
{
	return sm5714_update_reg(fled->i2c, SM5714_CHG_REG_FLEDCNTL1, mode, 0x3);
}

static void fled_set_fled_current(struct sm5714_fled_data *fled, u8 offset)
{
	sm5714_update_reg(fled->i2c, SM5714_CHG_REG_FLEDCNTL2, (offset << 0), (0xf << 0));
}

static void fled_set_mled_current(struct sm5714_fled_data *fled, u8 offset)
{
	sm5714_update_reg(fled->i2c, SM5714_CHG_REG_FLEDCNTL2, (offset << 4), (0x7 << 4));
}

static int sm5714_fled_check_vbus(struct sm5714_fled_data *fled)
{
	fled->vbus_voltage = sm5714_muic_get_vbus_voltage();
	if (fled->vbus_voltage > 5500) {
		muic_request_disable_afc_state();
		sm5714_request_default_power_src();
	}
	return 0;
}

#if 0
#define PRINT_FLED_REG_NUM   2
static void fled_print_reg(struct sm5714_fled_data *fled)
{
	u8 regs[PRINT_FLED_REG_NUM] = {0x0, };
	int i;

	sm5714_bulk_read(fled->i2c, SM5714_CHG_REG_FLEDCNTL1, PRINT_FLED_REG_NUM, regs);

	pr_info("sm5714-fled: print regmap\n");
	for (i = 0; i < PRINT_FLED_REG_NUM; ++i) {
		pr_info("sm5714-fled: 0x%02x:0x%02x ", SM5714_CHG_REG_FLED1CNTL1 + i, regs[i]);
		if (i % 8 == 0)
			pr_info("\n");
	}
}
#endif

/*
 * a52sxq 6.12/6.18 (drivers612/camera/FLASH.md): GPIO ownership of FLASH_EN (fen, TLMM 96) and
 * TORCH_EN (men, TLMM 97). The 5.4 code requested one pin per FLASH/TORCH call and freed BOTH in
 * OFF:
 *  - a multi-frame pre-flash calls TORCH once per frame: from the 2nd frame gpio_request() of the
 *    pin it already owned failed (-EBUSY), the chip was switched to I2C torch mode and
 *    used_gpio_ctrl cleared, so the following OFF neither lowered nor freed TORCH_EN (left driven
 *    high and owned until the next FLASH-then-OFF);
 *  - OFF freed a pin that was never requested. On 5.4 gpiod_free() ignored that; since 6.x it
 *    drops a gpio_device and a pinctrl module reference anyway (refcount underflow on the TLMM).
 * Now both pins are claimed together on first use, kept while the LED is under GPIO control
 * (repeated TORCH/FLASH calls only set levels) and released together by OFF/remove.
 */
static bool fled_gpio_held;
/*
 * Singleton SM5714, serialized by fled_mutex. en_* tracks boost ownership,
 * not proof that the mode register accepted the last command.
 */
static bool fled_mode_unknown;
static bool fled_camera_armed;

/*
 * MUIC and PD each latch separate torch and flash requests. Camera
 * prepare and factory flash share the flash request until close.
 */
static bool fled_torch_vbus;
static bool fled_flash_vbus;

static void fled_set_vbus_event(u8 mode, bool enable)
{
	bool *active = mode == FLED_MODE_TORCH ? &fled_torch_vbus : &fled_flash_vbus;

	if (*active == enable)
		return;
	muic_check_fled_state(enable, mode);
	sm5714_usbpd_check_fled_state(enable, mode);
	*active = enable;
}

static int fled_gpio_claim(struct sm5714_fled_data *fled)
{
	int fen = fled->pdata->led.fen_pin, men = fled->pdata->led.men_pin;
	int ret;

	if (fled_gpio_held)
		return 0;
	ret = gpio_request(fen, "sm5714_fled_flash");
	if (ret < 0) {
		dev_err(fled->dev, "%s: failed request fen-gpio %d (%d)\n", __func__, fen, ret);
		return ret;
	}
	ret = gpio_request(men, "sm5714_fled_torch");
	if (ret < 0) {
		dev_err(fled->dev, "%s: failed request men-gpio %d (%d)\n", __func__, men, ret);
		gpio_free(fen);
		return ret;
	}
	ret = gpio_direction_output(fen, 0);
	if (!ret)
		ret = gpio_direction_output(men, 0);
	if (ret) {
		gpio_free(men);
		gpio_free(fen);
		return ret;
	}
	fled_gpio_held = true;
	return 0;
}

static void fled_gpio_release(struct sm5714_fled_data *fled)
{
	if (!fled_gpio_held)
		return;
	gpio_set_value(fled->pdata->led.men_pin, 0);
	gpio_set_value(fled->pdata->led.fen_pin, 0);
	gpio_free(fled->pdata->led.men_pin);
	gpio_free(fled->pdata->led.fen_pin);
	fled_gpio_held = false;
}

/* one line per fired flash: what the chip and the charger were set to (FLASH.md, next test) */
static void fled_log_fire(struct sm5714_fled_data *fled)
{
	u8 c1 = 0xff, c2 = 0xff, op = 0xff;

	sm5714_read_reg(fled->i2c, SM5714_CHG_REG_FLEDCNTL1, &c1);
	sm5714_read_reg(fled->i2c, SM5714_CHG_REG_FLEDCNTL2, &c2);
	sm5714_read_reg(fled->i2c, SM5714_CHG_REG_CNTL2, &op);
	pr_info("sm5714-fled: fire: FLEDCNTL1=0x%02x FLEDCNTL2=0x%02x CHG_CNTL2=0x%02x (op %u) fen=%d men=%d gpio=%d en_fled=%d flash_cnt=%u en_mled=%d torch_cnt=%u\n",
		c1, c2, op, op & 0xf,
		fled_gpio_held ? gpio_get_value(fled->pdata->led.fen_pin) : -1,
		fled_gpio_held ? gpio_get_value(fled->pdata->led.men_pin) : -1,
		fled->pdata->led.used_gpio_ctrl, fled->pdata->led.en_fled, fled->flash_on_cnt,
		fled->pdata->led.en_mled, fled->torch_on_cnt);
}

static void fled_hold_vbus(struct sm5714_fled_data *fled, u8 mode)
{
	if (mode == FLED_MODE_FLASH ? fled_flash_vbus : fled_torch_vbus)
		return;
	sm5714_fled_check_vbus(fled);
	fled_set_vbus_event(mode, true);
}

/*
 * Caller holds fled_mutex. GPIO shutdown is independent of the I2C bus.
 * Keep the boost reservations until OFF is confirmed, even if a mode
 * write failed after the controller may already have accepted it.
 */
static int fled_confirm_off(struct sm5714_fled_data *fled, u8 next_vote)
{
	int ret;
	u8 mode;

	fled_gpio_release(fled);
	fled->pdata->led.used_gpio_ctrl = false;
	fled_mode_unknown = true;
	ret = fled_set_mode(fled, FLED_MODE_OFF);
	if (ret < 0)
		return ret;
	ret = sm5714_read_reg(fled->i2c, SM5714_CHG_REG_FLEDCNTL1, &mode);
	if (ret < 0)
		return ret;
	if ((mode & 0x3) != FLED_MODE_OFF)
		return -EIO;
	fled_mode_unknown = false;
	fled_camera_armed = false;
	fled->pdata->led.sysfs_input_data = 0;

	/*
	 * Neither MUIC nor PD may see an empty vote set during handoff.
	 * Commit the new vote only after OFF readback succeeds, before
	 * dropping the old one. Keep charger boost events exclusive.
	 */
	if (next_vote != FLED_MODE_OFF)
		fled_hold_vbus(fled, next_vote);

	if (fled->pdata->led.en_mled) {
		fled->torch_on_cnt--;
		if (fled->torch_on_cnt == 0) {
			fled_set_disable_push_event(SM5714_CHARGER_OP_EVENT_TORCH);
			if (next_vote != FLED_MODE_TORCH)
				fled_set_vbus_event(FLED_MODE_TORCH, false);
		}
		fled->pdata->led.en_mled = false;
	}

	if (fled->pdata->led.en_fled) {
		fled->flash_on_cnt--;
		if (fled->flash_on_cnt == 0) {
			fled_set_disable_push_event(SM5714_CHARGER_OP_EVENT_FLASH);
			if (!fled->flash_prepare_cnt && next_vote != FLED_MODE_FLASH)
				fled_set_vbus_event(FLED_MODE_FLASH, false);
		}
		fled->pdata->led.en_fled = false;
	}
	return 0;
}

static int sm5714_fled_control(u8 fled_mode)
{
	struct sm5714_fled_data *fled = g_sm5714_fled;
	int ret;

	if (!fled)
		return -ENXIO;

	if (fled_mode == FLED_MODE_FLASH || fled_mode == FLED_MODE_TORCH) {
		bool external = !fled_gpio_claim(fled);

		ret = fled_set_mode(fled, external ? FLED_MODE_EXTERNAL : fled_mode);
		fled_mode_unknown = ret < 0;
		if (ret < 0) {
			fled_gpio_release(fled);
			fled->pdata->led.used_gpio_ctrl = false;
			return ret;
		}
		if (external) {
			bool flash = fled_mode == FLED_MODE_FLASH;

			gpio_set_value(flash ? fled->pdata->led.men_pin :
				       fled->pdata->led.fen_pin, 0);
			gpio_set_value(flash ? fled->pdata->led.fen_pin :
				       fled->pdata->led.men_pin, 1);
		}
		fled->pdata->led.used_gpio_ctrl = external;
		if (fled_mode == FLED_MODE_FLASH)
			fled_log_fire(fled);
	} else if (fled_mode == FLED_MODE_OFF) {
		return fled_confirm_off(fled, FLED_MODE_OFF);
	} else {
		pr_err("sm5714-fled: %s: fen_pin : %d, men_pin : %d, FLED_MODE = %d\n", __func__,  fled->pdata->led.fen_pin, fled->pdata->led.men_pin, fled_mode);
		return -EINVAL;
	}

	return 0;
}

/*
 * Switching boost owners requires confirmed OFF. Keep camera prepare
 * separate, and never request an unsupported OTG + TORCH + FLASH.
 */
static int fled_before_fire(struct sm5714_fled_data *fled, u8 mode, bool sysfs)
{
	bool flash = mode == FLED_MODE_FLASH;
	bool transfer = sysfs || fled_torch_vbus || fled_flash_vbus;

	if (fled_mode_unknown ||
	    (flash ? fled->pdata->led.en_mled : fled->pdata->led.en_fled))
		return fled_confirm_off(fled, transfer ? mode : FLED_MODE_OFF);
	if (sysfs)
		fled_hold_vbus(fled, mode);
	return 0;
}

static int sm5714_fled_torch_on(u8 brightness)
{
	struct sm5714_fled_data *fled = g_sm5714_fled;

	pr_info("sm5714-fled: %s: start.\n", __func__);

	if (g_sm5714_fled == NULL) {
		pr_err("sm5714-fled: %s: not probe fled yet\n", __func__);
		return -ENXIO;
	}

	mutex_lock(&fled->fled_mutex);

	fled_set_mled_current(fled, brightness);

	/* Parsing a future frame must not disarm the current exposure. */
	if (!fled_mode_unknown && !fled->pdata->led.en_fled &&
	    !fled->pdata->led.en_mled) {
		fled_camera_armed = true;
		if (fled->torch_on_cnt == 0) {
			fled_set_enable_push_event(SM5714_CHARGER_OP_EVENT_TORCH);
		}
		fled->pdata->led.en_mled = true;
		fled->torch_on_cnt++;
	}

	//sm5714_fled_control(FLED_MODE_TORCH);

	mutex_unlock(&fled->fled_mutex);

	pr_info("sm5714-fled: %s: done.\n", __func__);

	return 0;
}

static int sm5714_fled_flash_on(u8 brightness)
{
	struct sm5714_fled_data *fled = g_sm5714_fled;
	pr_info("sm5714-fled: %s: start.\n", __func__);

	if (g_sm5714_fled == NULL) {
		pr_err("sm5714-fled: %s: not probe fled yet\n", __func__);
		return -ENXIO;
	}

	mutex_lock(&fled->fled_mutex);

	fled_set_fled_current(fled, brightness);

	/* Parsing a future frame must not disarm the current exposure. */
	if (!fled_mode_unknown && !fled->pdata->led.en_mled &&
	    !fled->pdata->led.en_fled) {
		fled_camera_armed = true;
		if (fled->flash_on_cnt == 0) {
			fled_set_enable_push_event(SM5714_CHARGER_OP_EVENT_FLASH);
		}
		fled->pdata->led.en_fled = true;
		fled->flash_on_cnt++;
	}
	//sm5714_fled_control(FLED_MODE_FLASH);

	mutex_unlock(&fled->fled_mutex);

	pr_info("sm5714-fled: %s: done.\n", __func__);

	return 0;
}

static int sm5714_fled_prepare_flash(void)
{
	struct sm5714_fled_data *fled = g_sm5714_fled;

	pr_info("sm5714-fled: %s: start.\n", __func__);

	if (fled == NULL) {
		pr_err("sm5714-fled: %s: not probe fled yet\n", __func__);
		return -ENXIO;
	}


	mutex_lock(&fled->fled_mutex);
	if (fled->pdata->led.pre_fled) {
		mutex_unlock(&fled->fled_mutex);
		return 0;
	}

	if (fled->flash_prepare_cnt == 0) {
		sm5714_fled_check_vbus(fled);
		fled_set_vbus_event(FLED_MODE_FLASH, true);
	}
	fled_set_fled_current(fled, fled->pdata->led.flash_brightness);
	fled_set_mled_current(fled, fled->pdata->led.torch_brightness);

	fled->flash_prepare_cnt++;
	fled->pdata->led.pre_fled = true;

	mutex_unlock(&fled->fled_mutex);

	pr_info("sm5714-fled: %s: done.\n", __func__);

	return 0;
}

static int sm5714_fled_close_flash(void)
{
	struct sm5714_fled_data *fled = g_sm5714_fled;
	int ret = 0;

	if (!fled)
		return -ENXIO;

	mutex_lock(&fled->fled_mutex);
	if (!fled->pdata->led.pre_fled && !fled_camera_armed && !fled_mode_unknown)
		goto out;

	ret = sm5714_fled_control(FLED_MODE_OFF);
	if (ret < 0 || !fled->pdata->led.pre_fled)
		goto out;

	if (--fled->flash_prepare_cnt == 0)
		fled_set_vbus_event(FLED_MODE_FLASH, false);
	fled->pdata->led.pre_fled = false;
out:
	mutex_unlock(&fled->fled_mutex);
	return ret;
}

/**
 * For export Camera flash control support
 *
 */

/*
 * a52sxq (drivers612/camera/FLASH.md): make the charger boost event follow the LED that is
 * actually lit. Samsung arms it when the camera PARSES a packet (MAIN_FLASH/TORCH_FLASH from
 * cam_flash_pmic_pkt_parser) and drops it in OFF, which runs when an EARLIER request is APPLIED
 * (cam_flash_off from the CRM at EOF). When the main flash's FIREHIGH is parsed before the
 * pre-flash OFF is applied, that OFF cleared en_fled and the FLASH event the FIREHIGH had just
 * armed, and the flash then fired without the flash boost. Called under fled_mutex right before
 * the GPIO fire; a no-op in the ordering the 5.4 code expected.
 */
static void fled_arm_event(struct sm5714_fled_data *fled, bool flash)
{
	if (flash) {
		if (fled->pdata->led.en_fled)
			return;
		if (fled->flash_on_cnt == 0)
			fled_set_enable_push_event(SM5714_CHARGER_OP_EVENT_FLASH);
		fled->pdata->led.en_fled = true;
		fled->flash_on_cnt++;
	} else {
		if (fled->pdata->led.en_mled)
			return;
		if (fled->torch_on_cnt == 0)
			fled_set_enable_push_event(SM5714_CHARGER_OP_EVENT_TORCH);
		fled->pdata->led.en_mled = true;
		fled->torch_on_cnt++;
	}
	pr_info("sm5714-fled: %s: %s boost event armed at fire time\n", __func__, flash ? "flash" : "torch");
}

int32_t sm5714_fled_mode_ctrl(int state, uint32_t brightness)
{
	struct sm5714_fled_data *fled = g_sm5714_fled;
	int ret = 0;
	u8 iq_cur = 0;
	/* 5.4 named the argument flash_data (bits 15..12 = FLED_MODE_*, 11..0 = current in mA) */
	uint32_t flash_data = brightness;

	brightness = flash_data & 0x0FFF;

	if (g_sm5714_fled == NULL) {
		pr_err("sm5714_fled: %s: g_sm5714_fled is not initialized.\n", __func__);
		return -EFAULT;
	}

	if(brightness > 0 && (state == SM5714_FLED_MODE_TORCH_FLASH || state == SM5714_FLED_MODE_PRE_FLASH))
	{
		if (brightness < 50)
			iq_cur = 0x0;
		else if (brightness > 225)
			iq_cur = 0x7;
		else
			iq_cur = (brightness - 50) / 25;
	}
	else if(brightness > 0 && state == SM5714_FLED_MODE_MAIN_FLASH)
	{
		if (brightness < 700)
			iq_cur = 0x0;
		else if (brightness < 800)
			iq_cur = 0x1;
		else if (brightness < 900)
			iq_cur = 0x2;
		else
			iq_cur = 3 + (brightness - 900) / 50;
	}

	pr_info("sm5714-fled: %s: iq_cur=0x%x brightness=%u flash_data=0x%X state=%d\n", __func__, iq_cur, brightness, flash_data, state);

	switch (state) {

	case SM5714_FLED_MODE_OFF:
		/* FlashLight Mode OFF */
		mutex_lock(&fled->fled_mutex);
		ret = sm5714_fled_control(FLED_MODE_OFF);
		mutex_unlock(&fled->fled_mutex);
		if (ret < 0)
			pr_err("sm5714-fled: %s: SM5714_FLED_MODE_OFF(%d) failed\n", __func__, state);
		else
			pr_info("sm5714-fled: %s: SM5714_FLED_MODE_OFF(%d) done\n", __func__, state);
		break;

	case SM5714_FLED_MODE_MAIN_FLASH:
		if((flash_data & 0xF000) >> 12 == FLED_MODE_FLASH){
			/* fire (cam_flash_high at the request's EOF): see fled_arm_event() */
			mutex_lock(&fled->fled_mutex);
			ret = fled_before_fire(fled, FLED_MODE_FLASH, false);
			if (!ret) {
				fled_camera_armed = true;
				fled_arm_event(fled, true);
				ret = sm5714_fled_control(FLED_MODE_FLASH);
			}
			mutex_unlock(&fled->fled_mutex);
		}
		else {
			/* FlashLight Mode Flash */
			if(brightness > 0)
				ret = sm5714_fled_flash_on(iq_cur);
			else
				ret = sm5714_fled_flash_on(fled->pdata->led.flash_brightness);
		}
		if (ret < 0)
			pr_err("sm5714-fled: %s: SM5714_FLED_MODE_MAIN_FLASH(%d) failed\n", __func__, state);
		else
			pr_info("sm5714-fled: %s: SM5714_FLED_MODE_MAIN_FLASH(%d) done\n", __func__, state);
		break;

	case SM5714_FLED_MODE_TORCH_FLASH: /* TORCH FLASH */
		/* FlashLight Mode TORCH */
		if(brightness > 0)
			ret = sm5714_fled_torch_on(iq_cur);
		else
			ret = sm5714_fled_torch_on(fled->pdata->led.torch_brightness);
		if (ret < 0)
			pr_err("sm5714-fled: %s: SM5714_FLED_MODE_TORCH_FLASH(%d) failed\n", __func__, state);
		else
			pr_info("sm5714-fled: %s: SM5714_FLED_MODE_TORCH_FLASH(%d) done\n", __func__, state);
		break;

	case SM5714_FLED_MODE_PRE_FLASH: /* TORCH FLASH */
		if((flash_data & 0xF000) >> 12 == FLED_MODE_TORCH) {
			/* fire (cam_flash_low at the request's EOF) */
			mutex_lock(&fled->fled_mutex);
			ret = fled_before_fire(fled, FLED_MODE_TORCH, false);
			if (!ret) {
				fled_camera_armed = true;
				fled_arm_event(fled, false);
				ret = sm5714_fled_control(FLED_MODE_TORCH);
			}
			mutex_unlock(&fled->fled_mutex);
		} else {
			/* FlashLight Mode TORCH */
			if(brightness > 0)
				ret = sm5714_fled_torch_on(iq_cur);
			else
				ret = sm5714_fled_torch_on(fled->pdata->led.preflash_brightness);
		}
		if (ret < 0)
			pr_err("sm5714-fled: %s: SM5714_FLED_MODE_PRE_FLASH(%d) failed\n", __func__, state);
		else
			pr_info("sm5714-fled: %s: SM5714_FLED_MODE_PRE_FLASH(%d) done\n", __func__, state);
		break;

	case SM5714_FLED_MODE_PREPARE_FLASH:
		/* 9V -> 5V VBUS change */
		ret = sm5714_fled_prepare_flash();
		if (ret < 0)
			pr_err("sm5714-fled: %s: SM5714_FLED_MODE_PREPARE_FLASH(%d) failed\n", __func__, state);
		else
			pr_info("sm5714-fled: %s: SM5714_FLED_MODE_PREPARE_FLASH(%d) done\n", __func__, state);
		break;

	case SM5714_FLED_MODE_CLOSE_FLASH:
		/* 5V -> 9V VBUS change */
		ret = sm5714_fled_close_flash();
		if (ret < 0)
			pr_err("sm5714-fled: %s: SM5714_FLED_MODE_CLOSE_FLASH(%d) failed\n", __func__, state);
		else
			pr_info("sm5714-fled: %s: SM5714_FLED_MODE_CLOSE_FLASH(%d) done\n", __func__, state);
		break;

	default:
		/* FlashLight Mode OFF */
		mutex_lock(&fled->fled_mutex);
		ret = sm5714_fled_control(FLED_MODE_OFF);
		mutex_unlock(&fled->fled_mutex);
		if (ret < 0)
			pr_err("sm5714-fled: %s: FLED_MODE_OFF(%d) failed\n", __func__, state);
		else
			pr_info("sm5714-fled: %s: FLED_MODE_OFF(%d) done\n", __func__, state);
		break;
	}

	return ret;
}

EXPORT_SYMBOL_GPL(sm5714_fled_mode_ctrl);

/**
 *  For camera_class device file control (Torch-LED)
 */

ssize_t sm5714_store(const char *buf)
{
	u32 store_value;
	int ret = 0;
	struct sm5714_fled_data *fled = g_sm5714_fled;

	if (g_sm5714_fled == NULL) {
		pr_err("sm5714-fled: %s: g_sm5714_fled NULL \n", __func__);
		return -ENODEV;
	}

	if ((buf == NULL) || kstrtouint(buf, 10, &store_value)) {
		return -ENXIO;
	}

	dev_info(fled->dev, "%s: value=%d\n", __func__, store_value);

	mutex_lock(&fled->fled_mutex);

	if (store_value == 200 || store_value == 1 || store_value == 100 ||
	    (store_value >= 1001 && store_value <= 1010)) {
		ret = fled_before_fire(fled, store_value == 200 ?
				       FLED_MODE_FLASH : FLED_MODE_TORCH, true);
		if (ret)
			goto out_p;
	}

	if (store_value == 0) { /* 0: Torch or Flash OFF */
		ret = sm5714_fled_control(FLED_MODE_OFF);

	} else if (store_value == 200) { /* 200 : Flash ON */
		fled_set_fled_current(fled, fled->pdata->led.factory_current); /* Set fled = 300mA */

		if (fled->pdata->led.en_fled) {
			ret = sm5714_fled_control(FLED_MODE_FLASH);
			goto out_p;
		}
		if (fled->flash_on_cnt == 0) {
			fled_set_enable_push_event(SM5714_CHARGER_OP_EVENT_FLASH);
		}
		fled->pdata->led.en_fled = true;
		fled->flash_on_cnt++;
		ret = sm5714_fled_control(FLED_MODE_FLASH);

	} else { /* 1, 100, 1001~1010, : Torch ON */
		/* Main Torch on */
		if (store_value == 1) {
			fled_set_mled_current(fled, 0x1); /* Set mled = 75mA(0x1) */
		/* Factory Torch on */
		} else if (store_value == 100) {
			fled_set_mled_current(fled, 0x7);    /* Set mled=225mA */
		} else if (store_value >= 1001 && store_value <= 1010) {
			/* Torch on (Normal) */
			if (store_value-1001 > 7)
				fled_set_mled_current(fled, 0x07); /* Max 225mA(0x7)  */
			else
				fled_set_mled_current(fled, (store_value-1001)); /* 50mA(0x0) ~ 225mA(0x7) at 25mA step */
		} else {
			dev_err(fled->dev, "%s: failed store cmd\n", __func__);
			ret = -EINVAL;
			goto out_p;
		}
		dev_info(fled->dev, "%s: en_mled=%d, torch_on_cnt = %d \n", __func__, fled->pdata->led.en_mled, fled->torch_on_cnt);

		if (fled->pdata->led.en_mled) {
			ret = sm5714_fled_control(FLED_MODE_TORCH);
			goto out_p;
		}

		if (fled->torch_on_cnt == 0) {
			fled_set_enable_push_event(SM5714_CHARGER_OP_EVENT_TORCH);
		}
		fled->pdata->led.en_mled = true;
		fled->torch_on_cnt++;
		ret = sm5714_fled_control(FLED_MODE_TORCH);
	}

out_p:
	if (!ret)
		fled->pdata->led.sysfs_input_data = store_value;
	mutex_unlock(&fled->fled_mutex);

	return ret;
}
EXPORT_SYMBOL(sm5714_store);

ssize_t sm5714_show(char *buf)
{
	ssize_t ret;
	struct sm5714_fled_data *fled = g_sm5714_fled;

	if (g_sm5714_fled == NULL) {
		pr_err("sm5714-fled: %s: g_sm5714_fled is NULL\n", __func__);
		return -ENODEV;
	}

	mutex_lock(&fled->fled_mutex);
	ret = fled_mode_unknown ? -EIO :
		sprintf(buf, "%d\n", fled->pdata->led.sysfs_input_data);
	mutex_unlock(&fled->fled_mutex);
	return ret;
}
EXPORT_SYMBOL(sm5714_show);


static int sm5714_fled_parse_dt(struct device *dev, struct sm5714_fled_platform_data *pdata)
{
	struct device_node *np = NULL;
	u32 temp;
	int ret;
	dev_info(dev, "%s: parse from dtsi file\n", __func__);

	/*
	 * a52sxq 6.12: the settings live in a child node "sm5714-fled" of the SM5714 MFD node
	 * (sm5714@49), our parent device. The phone's 5.4 tree has them in an I2C node next to
	 * the MFD with the same reg (0x49); on 6.12 that node, when enabled, becomes an I2C client
	 * before the MFD and the fuel gauge/charger never probe, so it stays disabled and is only
	 * used as a fallback here (5.4 behaviour: first node of that name anywhere).
	 */
	if (dev->parent && dev->parent->of_node)
		np = of_get_child_by_name(dev->parent->of_node, "sm5714-fled");
	if (!np)
		np = of_find_node_by_name(NULL, "sm5714-fled");
	if (!np) {
		dev_err(dev, "%s: can't find sm5714-fled np\n", __func__);
		return -EINVAL;
	}
	dev_info(dev, "%s: settings from %pOF\n", __func__, np);

	temp = 0;
	of_property_read_u32(np, "flash-brightness", &temp);
	pdata->led.flash_brightness = (temp & 0xff);
	temp = 0;
	of_property_read_u32(np, "preflash-brightness", &temp);
	pdata->led.preflash_brightness = (temp & 0xff);
	temp = 0;
	of_property_read_u32(np, "torch-brightness", &temp);
	pdata->led.torch_brightness = (temp & 0xff);
	temp = 0;
	of_property_read_u32(np, "timeout", &temp);
	pdata->led.timeout = (temp & 0xff);
	/* a <u32> cell on the phone (<0x00>); 5.4 read its first byte with of_property_read_u8 */
	temp = 0;
	if (of_property_read_u32(np, "factory_current", &temp))
		of_property_read_u8(np, "factory_current", (u8 *)&temp);
	pdata->led.factory_current = (temp & 0xff);

	ret = pdata->led.fen_pin = of_get_named_gpio(np, "flash-en-gpio", 0);
	if (ret < 0) {
		pr_err("%s : can't get flash-en-gpio\n", __func__);
		of_node_put(np);
		return ret;
	}

	ret = pdata->led.men_pin = of_get_named_gpio(np, "torch-en-gpio", 0);
	if (ret < 0) {
		pr_err("%s : can't get torch-en-gpio\n", __func__);
		of_node_put(np);
		return ret;
	}
	of_node_put(np);

	dev_info(dev, "%s: f_cur=0x%x, pre_cur=0x%x, t_cur=0x%x, tout=%d, gpio=%d:%d\n",
		__func__, pdata->led.flash_brightness, pdata->led.preflash_brightness,
		pdata->led.torch_brightness, pdata->led.timeout, pdata->led.fen_pin, pdata->led.men_pin);
	dev_info(dev, "%s: parse dt done.\n", __func__);

	return 0;
}

static void sm5714_fled_init(struct sm5714_fled_data *fled)
{
	fled_torch_vbus = false;
	fled_flash_vbus = false;
	fled_camera_armed = false;
	fled_mode_unknown = fled_set_mode(fled, FLED_MODE_OFF) < 0;
	if (fled_mode_unknown)
		dev_err(fled->dev, "initial flash OFF failed\n");
	fled->pdata->led.en_mled = 0;
	fled->pdata->led.en_fled = 0;
	fled->pdata->led.pre_fled = 0;
	fled->pdata->led.used_gpio_ctrl = 0;

	fled->torch_on_cnt = 0;
	fled->flash_on_cnt = 0;
	fled->flash_prepare_cnt = 0;

	mutex_init(&fled->fled_mutex);
	dev_info(fled->dev, "%s: flash init done\n", __func__);
}

static int sm5714_fled_probe(struct platform_device *pdev)
{
	struct sm5714_dev *sm5714 = dev_get_drvdata(pdev->dev.parent);
	struct sm5714_fled_data *fled;
	int ret = 0;

	dev_info(&pdev->dev, "sm5714 fled probe start (rev=%d) pdev=%p\n", sm5714->pmic_rev, pdev);

	fled = devm_kzalloc(&pdev->dev, sizeof(struct sm5714_fled_data), GFP_KERNEL);
	if (unlikely(!fled)) {
		dev_err(&pdev->dev, "%s: fail to alloc_devm\n", __func__);
		return -ENOMEM;
	}
	fled->dev = &pdev->dev;
	fled->i2c = sm5714->charger;

	fled->pdata = devm_kzalloc(&pdev->dev, sizeof(struct sm5714_fled_platform_data), GFP_KERNEL);
	if (unlikely(!fled->pdata)) {
		dev_err(fled->dev, "%s: fail to alloc_pdata\n", __func__);
		ret = -ENOMEM;
		goto free_dev;
	}
	ret = sm5714_fled_parse_dt(fled->dev, fled->pdata);
	if (ret < 0) {
		goto free_pdata;
	}

	sm5714_fled_init(fled);
	platform_set_drvdata(pdev, fled);	/* 5.4 never set it: remove() dereferenced NULL */
	g_sm5714_fled = fled;

	dev_info(&pdev->dev, "sm5714 fled probe done [%s].\n", SM5714_FLED_VERSION);

	return 0;

free_pdata:
	devm_kfree(&pdev->dev, fled->pdata);
free_dev:
	devm_kfree(&pdev->dev, fled);

	return ret;
}

static void sm5714_fled_remove(struct platform_device *pdev)
{
	struct sm5714_fled_data *fled = platform_get_drvdata(pdev);

	if (!fled)
		return;
	mutex_lock(&fled->fled_mutex);
	g_sm5714_fled = NULL;
	if (fled_set_mode(fled, FLED_MODE_OFF) < 0)
		dev_err(fled->dev, "flash OFF failed during removal\n");
	fled_gpio_release(fled);
	fled->pdata->led.used_gpio_ctrl = false;
	/* hand the charger its normal operation mode back (torch/flash boost events) */
	if (fled->torch_on_cnt)
		fled_set_disable_push_event(SM5714_CHARGER_OP_EVENT_TORCH);
	if (fled->flash_on_cnt)
		fled_set_disable_push_event(SM5714_CHARGER_OP_EVENT_FLASH);
	mutex_unlock(&fled->fled_mutex);

	platform_set_drvdata(pdev, NULL);
	/* fled and pdata are devm allocations: released after remove() */
}

static struct of_device_id sm5714_fled_match_table[] = {
	{ .compatible = "siliconmitus,sm5714-fled",},
	{},
};

static const struct platform_device_id sm5714_fled_id[] = {
	{"sm5714-fled", 0},
	{},
};

static struct platform_driver sm5714_led_driver = {
	.driver = {
		.name  = "sm5714-fled",
		.owner = THIS_MODULE,
		.of_match_table = sm5714_fled_match_table,
		},
	.probe  = sm5714_fled_probe,
	.remove = sm5714_fled_remove,
	.id_table = sm5714_fled_id,
};

static int __init sm5714_led_driver_init(void)
{
	return platform_driver_register(&sm5714_led_driver);
}
late_initcall(sm5714_led_driver_init);

static void __exit sm5714_led_driver_exit(void)
{
	platform_driver_unregister(&sm5714_led_driver);
}
module_exit(sm5714_led_driver_exit);

MODULE_LICENSE("GPL");
MODULE_AUTHOR("Samsung Electronics");
MODULE_DESCRIPTION("Flash-LED device driver for SM5714");
MODULE_VERSION(SM5714_FLED_VERSION);

