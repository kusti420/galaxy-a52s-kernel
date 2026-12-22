/*
 * Copyright (C) 2018-2020 Samsung Electronics Co. Ltd.
 *
 * This program is free software; you can redistribute it and/or modify
 * it under the terms of the GNU General Public License version 2 as
 * published by the Free Software Foundation.
 *
 */

#include <linux/module.h>
#include <linux/spinlock.h>
#include <linux/timekeeping.h>
#include <linux/usb/ch9.h>
#include <linux/usb_notify.h>
#include <linux/usb/typec/manager/usb_typec_manager_hwparam.h>
#include <linux/usb/typec/common/pdic_param.h>

struct water_interval {
	bool active;
	unsigned long start;
	unsigned long elapsed;
};

struct typec_manager_hwparam {
	struct water_interval wet;
	struct water_interval vbus;
	int water_det_count;
	int water_dry_count;
	int water_Chg_count;
	int usb_highspeed_count;
	int usb_superspeed_count;
};
static struct typec_manager_hwparam manager_hwparam;
static DEFINE_SPINLOCK(interval_lock);

/*
 * Serialize edges with destructive sysfs reads. Boottime includes suspend
 * without following RTC corrections, even before the first clock sync.
 */
static void update_interval(struct water_interval *interval, bool active)
{
	unsigned long now = ktime_get_boottime_seconds();

	if (interval->active)
		interval->elapsed += now - interval->start;
	interval->start = now;
	interval->active = active;
}

void water_dry_time_update(int mode)
{
	unsigned long flags;

	spin_lock_irqsave(&interval_lock, flags);
	update_interval(&manager_hwparam.wet, mode);
	if (mode)
		manager_hwparam.water_det_count++;
	else
		manager_hwparam.water_dry_count++;
	spin_unlock_irqrestore(&interval_lock, flags);
}

void wVbus_time_update(int status)
{
	unsigned long flags;

	spin_lock_irqsave(&interval_lock, flags);
	update_interval(&manager_hwparam.vbus, status);
	if (status)
		manager_hwparam.water_Chg_count++;
	spin_unlock_irqrestore(&interval_lock, flags);
}

static int take_count(int *count)
{
	unsigned long flags;
	int ret;

	spin_lock_irqsave(&interval_lock, flags);
	ret = *count;
	*count = 0;
	spin_unlock_irqrestore(&interval_lock, flags);

	return ret;
}

static unsigned long take_duration(struct water_interval *interval, unsigned int unit)
{
	unsigned long flags, ret;

	spin_lock_irqsave(&interval_lock, flags);
	if (interval->active)
		update_interval(interval, true);
	ret = interval->elapsed / unit;
	interval->elapsed %= unit;
	spin_unlock_irqrestore(&interval_lock, flags);

	return ret;
}

void usb_enum_hw_param_data_update(int speed)
{
		if (speed >= USB_SPEED_SUPER)
			manager_hwparam.usb_superspeed_count++;
		else if (speed >= USB_SPEED_HIGH)
			manager_hwparam.usb_highspeed_count++;
}

unsigned long manager_hw_param_update(int param)
{
	unsigned long ret = 0;

	switch (param) {
	case USB_CCIC_WATER_INT_COUNT:
		ret = take_count(&manager_hwparam.water_det_count);
		break;
	case USB_CCIC_DRY_INT_COUNT:
		ret = take_count(&manager_hwparam.water_dry_count);
		break;
	case USB_CLIENT_SUPER_SPEED_COUNT:
		ret = manager_hwparam.usb_superspeed_count;
		manager_hwparam.usb_superspeed_count = 0;
		break;
	case USB_CLIENT_HIGH_SPEED_COUNT:
		ret = manager_hwparam.usb_highspeed_count;
		manager_hwparam.usb_highspeed_count = 0;
		break;
	case USB_CCIC_WATER_TIME_DURATION:
		ret = take_duration(&manager_hwparam.wet, 60);
		break;
	case USB_CCIC_WATER_VBUS_COUNT:
		if (!is_lpcharge_pdic_param())
			ret = take_count(&manager_hwparam.water_Chg_count);
		break;
	case USB_CCIC_WATER_LPM_VBUS_COUNT:
		if (is_lpcharge_pdic_param())
			ret = take_count(&manager_hwparam.water_Chg_count);
		break;
	case USB_CCIC_WATER_VBUS_TIME_DURATION:
#if IS_ENABLED(CONFIG_BATTERY_SAMSUNG)
		if (!is_lpcharge_pdic_param())
			ret = take_duration(&manager_hwparam.vbus, 1);
#endif
		break;
	case USB_CCIC_WATER_LPM_VBUS_TIME_DURATION:
#if IS_ENABLED(CONFIG_BATTERY_SAMSUNG)
		if (is_lpcharge_pdic_param())
			ret = take_duration(&manager_hwparam.vbus, 1);
#endif
		break;
	default:
		break;
	}

	return ret;
}

void manager_hw_param_init(void)
{
	manager_hwparam = (struct typec_manager_hwparam){ };
}

MODULE_AUTHOR("Samsung USB Team");
MODULE_DESCRIPTION("USB Typec Manager HWPARAM");
MODULE_LICENSE("GPL");
