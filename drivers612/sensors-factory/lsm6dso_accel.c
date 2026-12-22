/*
 *  Copyright (C) 2012, Samsung Electronics Co. Ltd. All Rights Reserved.
 *
 *  This program is free software; you can redistribute it and/or modify
 *  it under the terms of the GNU General Public License as published by
 *  the Free Software Foundation; either version 2 of the License, or
 *  (at your option) any later version.
 *
 *  This program is distributed in the hope that it will be useful,
 *  but WITHOUT ANY WARRANTY; without even the implied warranty of
 *  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 *  GNU General Public License for more details.
 *
 */
#include <linux/init.h>
#include <linux/module.h>
#include <linux/mount.h>
#include <linux/namei.h>
#include <linux/security.h>
#include "adsp.h"
#ifdef CONFIG_SEC_VIB_NOTIFIER
#include <linux/vibrator/sec_vibrator_notifier.h>
#endif
#define VENDOR "STM"
#define CHIP_ID "LSM6DSO"
#define ACCEL_ST_TRY_CNT 3
#define ACCEL_FACTORY_CAL_CNT 20
#define ACCEL_RAW_DATA_CNT 3
#define MAX_ACCEL_1G 4096

#define STM_LSM6DSO_INT_CHECK_RUNNING   4

#define MAX_MOTOR_STOP_TIMEOUT (8 * NSEC_PER_SEC)
/* Haptic Pattern A vibrate during 7ms.
 * touch, touchkey, operation feedback use this.
 * Do not call motor_workfunc when duration is 7ms.
 */
#define DURATION_SKIP	10
#define MOTOR_OFF	0
#define MOTOR_ON	1
#define CALL_VIB_IDX    65534

#define ACCEL_FACTORY_CAL_PATH "/efs/FactoryApp/accel_factory_cal"

#ifdef CONFIG_SEC_VIB_NOTIFIER
struct accel_motor_data {
	struct notifier_block motor_nb;
	struct hrtimer motor_stop_timer;
	struct workqueue_struct *slpi_motor_wq;
	struct work_struct work_slpi_motor;
	atomic_t motor_state;
	int idx;
	int timeout;
};

struct accel_motor_data *pdata_motor;
#endif

struct accel_data {
	bool lpf_onoff;
	bool st_complete;
};

static struct accel_data *pdata;

static ssize_t accel_vendor_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	return snprintf(buf, PAGE_SIZE, "%s\n", VENDOR);
}

static ssize_t accel_name_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	return snprintf(buf, PAGE_SIZE, "%s\n", CHIP_ID);
}

static ssize_t sensor_type_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	return snprintf(buf, PAGE_SIZE, "%s\n", "ADSP");
}

/* Only the exclusive creator may discard an incomplete first write.
 * Resolve the name under the parent lock, never unlink a replacement.
 */
static int discard_new_accel_cal(struct file *file)
{
	const char *name = strrchr(ACCEL_FACTORY_CAL_PATH, '/') + 1;
	struct path parent;
	struct dentry *entry;
	struct inode *dir;
	int ret;

	ret = kern_path("/efs/FactoryApp", LOOKUP_DIRECTORY, &parent);
	if (ret)
		return ret;
	ret = -ESTALE;
	if (parent.mnt != file->f_path.mnt)
		goto put;
	ret = mnt_want_write(parent.mnt);
	if (ret)
		goto put;
	dir = d_inode(parent.dentry);
	inode_lock_nested(dir, I_MUTEX_PARENT);
	entry = lookup_one_len(name, parent.dentry, strlen(name));
	if (IS_ERR(entry)) {
		ret = PTR_ERR(entry);
	} else {
		ret = -ESTALE;
		if (entry == file->f_path.dentry &&
		    atomic_read(&file_inode(file)->i_writecount) == 1 &&
		    i_size_read(file_inode(file)) < ACCEL_RAW_DATA_CNT * sizeof(int32_t)) {
			ret = security_path_unlink(&parent, entry);
			if (!ret)
				ret = vfs_unlink(file_mnt_idmap(file), dir, entry, NULL);
		}
		dput(entry);
	}
	inode_unlock(dir);
	mnt_drop_write(parent.mnt);
put:
	path_put(&parent);
	return ret;
}

int get_accel_cal_data(int32_t *cal_data)
{
	struct file *factory_cal_filp = NULL;
	mm_segment_t old_fs;
	int ret = 0;

	old_fs = get_fs();
	set_fs(KERNEL_DS);

	factory_cal_filp = filp_open(ACCEL_FACTORY_CAL_PATH,
			O_RDONLY, 0440);

	if (IS_ERR(factory_cal_filp)) {
		set_fs(old_fs);
		ret = PTR_ERR(factory_cal_filp);
		pr_err("[FACTORY] %s: open fail accel_factory_cal:%d\n",
			__func__, ret);
		return ret;
	}

	ret = vfs_read(factory_cal_filp, (char *)cal_data,
		ACCEL_RAW_DATA_CNT * sizeof(int32_t), &factory_cal_filp->f_pos);
	if (ret < 0) {
		pr_err("[FACTORY] %s: fd read fail:%d\n", __func__, ret);
		filp_close(factory_cal_filp, current->files);
		set_fs(old_fs);
		return ret;
	}

	filp_close(factory_cal_filp, current->files);
	set_fs(old_fs);

	return ret;
}

int set_accel_cal_data(int32_t *cal_data, bool first_booting)
{
	/* Factory init and sysfs reset use different outer locks. */
	static DEFINE_MUTEX(cal_write_lock);
	struct file *factory_cal_filp = NULL;
	mm_segment_t old_fs;
	int flag, ret = 0;
	umode_t mode = 0;
	int32_t saved[ACCEL_RAW_DATA_CNT];
	bool have_saved = false;

	mutex_lock(&cal_write_lock);
	old_fs = get_fs();
	set_fs(KERNEL_DS);

	if (first_booting) {
		flag = O_EXCL | O_RDWR | O_CREAT;
		mode = 0600;
	} else {
		flag = O_RDWR;
		mode = 0660;
	}

	factory_cal_filp = filp_open(ACCEL_FACTORY_CAL_PATH, flag, mode);

	if (IS_ERR(factory_cal_filp)) {
		ret = PTR_ERR(factory_cal_filp);
		pr_err("[FACTORY] %s: open fail accel_factory_cal:%d\n",
			__func__, ret);
		goto out;
	}

	/* A short write can replace just one axis of a valid record. */
	if (!first_booting) {
		ret = vfs_read(factory_cal_filp, (char *)saved, sizeof(saved),
			       &factory_cal_filp->f_pos);
		if (ret < 0)
			goto close;
		have_saved = ret == sizeof(saved);
		/* Permit explicit reset to repair a genuinely truncated file. */
		if (!have_saved && i_size_read(file_inode(factory_cal_filp)) >= sizeof(saved)) {
			ret = -EIO;
			goto close;
		}
		factory_cal_filp->f_pos = 0;
	}

	ret = vfs_write(factory_cal_filp, (char *)cal_data, sizeof(saved),
			&factory_cal_filp->f_pos);
	if (first_booting && ret != sizeof(saved)) {
		int err = discard_new_accel_cal(factory_cal_filp);

		if (err)
			pr_err("[FACTORY] %s: incomplete calibration cleanup failed:%d\n",
			       __func__, err);
	}
	if (ret <= 0) {
		if (!ret)
			ret = -EIO;
		goto close;
	}
	if (ret == sizeof(saved))
		ret = adsp_unicast(cal_data, sizeof(saved), MSG_ACCEL, 0,
				   MSG_TYPE_SET_CAL_DATA);
	else
		ret = -EIO;

	if (ret < 0 && have_saved) {
		factory_cal_filp->f_pos = 0;
		if (vfs_write(factory_cal_filp, (char *)saved, sizeof(saved),
			      &factory_cal_filp->f_pos) != sizeof(saved))
			pr_err("[FACTORY] %s: calibration rollback failed\n", __func__);
	}
close:
	if (ret < 0)
		pr_err("[FACTORY] %s: calibration I/O returned %d\n", __func__, ret);
	filp_close(factory_cal_filp, current->files);
out:
	set_fs(old_fs);
	mutex_unlock(&cal_write_lock);

	return ret;
}

static ssize_t accel_calibration_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	int32_t cal_data[ACCEL_RAW_DATA_CNT] = {0, };

	if (get_accel_cal_data(cal_data) == sizeof(cal_data)) {
		pr_info("[FACTORY] %s:  %d, %d, %d\n", __func__,
			cal_data[0], cal_data[1], cal_data[2]);
		if (cal_data[0] == 0 && cal_data[1] == 0 && cal_data[2] == 0)
			return snprintf(buf, PAGE_SIZE, "%d,%d,%d,%d\n",
				0, 0, 0, 0);
		else
			return snprintf(buf, PAGE_SIZE, "%d,%d,%d,%d\n",
				true, cal_data[0], cal_data[1], cal_data[2]);
	} else {
		pr_err("[FACTORY] %s: get_accel_cal_data fail\n", __func__);
		return snprintf(buf, PAGE_SIZE, "%d,%d,%d,%d\n", 0, 0, 0, 0);
	}
}

static ssize_t accel_calibration_store(struct device *dev,
	struct device_attribute *attr, const char *buf, size_t size)
{
	struct adsp_data *data = dev_get_drvdata(dev);
	int32_t previous[ACCEL_RAW_DATA_CNT];
	int32_t avg[ACCEL_RAW_DATA_CNT] = {0, };
	int32_t raw[ACCEL_RAW_DATA_CNT];
	bool reset = sysfs_streq(buf, "0");
	int i, axis, ret;

	/* Serialize the entire bias change, including commit or restoration. */
	mutex_lock(&data->accel_factory_mutex);
	if (reset)
		goto commit;

	ret = get_accel_cal_data(previous);
	if (ret != sizeof(previous)) {
		if (ret >= 0)
			ret = -EIO;
		goto out;
	}

	ret = adsp_unicast(avg, sizeof(avg), MSG_ACCEL, 0, MSG_TYPE_SET_CAL_DATA);
	if (ret)
		goto out;
	msleep(30); /* for init of bias */
	for (i = 0; i < ACCEL_FACTORY_CAL_CNT; i++) {
		msleep(20);
		if (get_accel_raw_data(raw)) {
			ret = -ETIMEDOUT;
			goto restore;
		}
		for (axis = 0; axis < ACCEL_RAW_DATA_CNT; axis++)
			avg[axis] += raw[axis];
	}

	for (axis = 0; axis < ACCEL_RAW_DATA_CNT; axis++)
		avg[axis] /= ACCEL_FACTORY_CAL_CNT;

	if (avg[2] > 0)
		avg[2] -= MAX_ACCEL_1G;
	else if (avg[2] < 0)
		avg[2] += MAX_ACCEL_1G;

commit:
	ret = set_accel_cal_data(avg, false);
	if (ret >= 0 || reset)
		goto out;
restore:
	if (adsp_unicast(previous, sizeof(previous), MSG_ACCEL, 0,
			 MSG_TYPE_SET_CAL_DATA))
		pr_err("[FACTORY] %s: failed to restore bias\n", __func__);
out:
	mutex_unlock(&data->accel_factory_mutex);
	if (ret < 0)
		return ret;
	return size;
}

static ssize_t accel_selftest_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	struct adsp_data *data = dev_get_drvdata(dev);
	uint8_t cnt = 0;
	int retry = 0;

	pdata->st_complete = false;

RETRY_ACCEL_SELFTEST:
	adsp_unicast(NULL, 0, MSG_ACCEL, 0, MSG_TYPE_ST_SHOW_DATA);

	while (!(data->ready_flag[MSG_TYPE_ST_SHOW_DATA] & 1 << MSG_ACCEL) &&
		cnt++ < TIMEOUT_CNT)
		msleep(25);

	data->ready_flag[MSG_TYPE_ST_SHOW_DATA] &= ~(1 << MSG_ACCEL);

	if (cnt >= TIMEOUT_CNT) {
		pr_err("[FACTORY] %s: Timeout!!!\n", __func__);
		data->msg_buf[MSG_ACCEL][1] = -1;
	}

	pr_info("[FACTORY] %s : init = %d, result = %d, XYZ = %d, %d, %d, nXYZ = %d, %d, %d\n",
		__func__, data->msg_buf[MSG_ACCEL][0],
		data->msg_buf[MSG_ACCEL][1], data->msg_buf[MSG_ACCEL][2],
		data->msg_buf[MSG_ACCEL][3], data->msg_buf[MSG_ACCEL][4],
		data->msg_buf[MSG_ACCEL][5], data->msg_buf[MSG_ACCEL][6],
		data->msg_buf[MSG_ACCEL][7]);

	if (data->msg_buf[MSG_ACCEL][1] == 1) {
		pr_info("[FACTORY] %s : Pass - result = %d, retry = %d\n",
			__func__, data->msg_buf[MSG_ACCEL][1], retry);
	} else {
		data->msg_buf[MSG_ACCEL][1] = -5;
		pr_err("[FACTORY] %s : Fail - result = %d, retry = %d\n",
			__func__, data->msg_buf[MSG_ACCEL][1], retry);

		if (retry < ACCEL_ST_TRY_CNT &&
			data->msg_buf[MSG_ACCEL][2] == 0) {
			retry++;
			msleep(200);
			cnt = 0;
			pr_info("[FACTORY] %s: retry\n", __func__);
			goto RETRY_ACCEL_SELFTEST;
		}
	}

	pdata->st_complete = true;

	return snprintf(buf, PAGE_SIZE, "%d,%d,%d,%d,%d,%d,%d\n",
			data->msg_buf[MSG_ACCEL][1],
			(int)abs(data->msg_buf[MSG_ACCEL][2]),
			(int)abs(data->msg_buf[MSG_ACCEL][3]),
			(int)abs(data->msg_buf[MSG_ACCEL][4]),
			(int)abs(data->msg_buf[MSG_ACCEL][5]),
			(int)abs(data->msg_buf[MSG_ACCEL][6]),
			(int)abs(data->msg_buf[MSG_ACCEL][7]));
}

static ssize_t accel_raw_data_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	struct adsp_data *data = dev_get_drvdata(dev);
	int32_t raw_data[ACCEL_RAW_DATA_CNT] = {0, };
	static int32_t prev_raw_data[ACCEL_RAW_DATA_CNT] = {0, };
	int ret = 0;

	if (pdata->st_complete == false) {
		pr_info("[FACTORY] %s: selftest is running\n", __func__);
		return snprintf(buf, PAGE_SIZE, "%d,%d,%d\n",
			raw_data[0], raw_data[1], raw_data[2]);
	}

	mutex_lock(&data->accel_factory_mutex);
	ret = get_accel_raw_data(raw_data);
	mutex_unlock(&data->accel_factory_mutex);

	if (!ret) {
		memcpy(prev_raw_data, raw_data, sizeof(int32_t) * 3);
	} else if (!pdata->lpf_onoff) {
		pr_err("[FACTORY] %s: using prev data!!!\n", __func__);
		memcpy(raw_data, prev_raw_data, sizeof(int32_t) * 3);
	} else {
		pr_err("[FACTORY] %s: Timeout!!!\n", __func__);
	}

#ifdef CONFIG_SEC_FACTORY
	pr_info("[FACTORY] %s: %d, %d, %d\n", __func__,
		raw_data[0], raw_data[1], raw_data[2]);
#endif

	return snprintf(buf, PAGE_SIZE, "%d,%d,%d\n",
		raw_data[0], raw_data[1], raw_data[2]);
}

static ssize_t accel_reactive_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	struct adsp_data *data = dev_get_drvdata(dev);
	uint8_t cnt = 0;
	bool success = false;
	int32_t msg_buf = 0;

	mutex_lock(&data->accel_factory_mutex);
	adsp_unicast(&msg_buf, sizeof(int32_t), MSG_ACCEL,
		0, MSG_TYPE_GET_REGISTER);

	while (!(data->ready_flag[MSG_TYPE_GET_REGISTER] & 1 << MSG_ACCEL) &&
		cnt++ < TIMEOUT_CNT)
		usleep_range(500, 550);

	data->ready_flag[MSG_TYPE_GET_REGISTER] &= ~(1 << MSG_ACCEL);
	mutex_unlock(&data->accel_factory_mutex);

	if (cnt >= TIMEOUT_CNT) {
		pr_err("[FACTORY] %s: Timeout!!!\n", __func__);
		return snprintf(buf, PAGE_SIZE, "%d\n", (int)success);
	}

	pr_info("[FACTORY]: %s - %d\n", __func__,
		data->msg_buf[MSG_ACCEL][0]);

	if (data->msg_buf[MSG_ACCEL][0] == 0)
		success = true;

	return snprintf(buf, PAGE_SIZE, "%d\n", (int)success);
}

static ssize_t accel_reactive_store(struct device *dev,
	struct device_attribute *attr, const char *buf, size_t size)
{
	struct adsp_data *data = dev_get_drvdata(dev);
	int32_t msg_buf;
	uint8_t cnt = 0;

	if (sysfs_streq(buf, "1"))
		pr_info("[FACTORY]: %s - on\n", __func__);
	else if (sysfs_streq(buf, "0"))
		pr_info("[FACTORY]: %s - off\n", __func__);
	else if (sysfs_streq(buf, "2")) {
		pr_info("[FACTORY]: %s - factory\n", __func__);
		msg_buf = 1;

		mutex_lock(&data->accel_factory_mutex);
		adsp_unicast(&msg_buf, sizeof(int32_t), MSG_ACCEL,
			0, MSG_TYPE_GET_REGISTER);

		while (!(data->ready_flag[MSG_TYPE_GET_REGISTER] & 1 << MSG_ACCEL) &&
			cnt++ < TIMEOUT_CNT)
			usleep_range(500, 550);

		data->ready_flag[MSG_TYPE_GET_REGISTER] &= ~(1 << MSG_ACCEL);
		mutex_unlock(&data->accel_factory_mutex);

		if (cnt >= TIMEOUT_CNT) {
			pr_err("[FACTORY] %s: Timeout!!!\n", __func__);
			return size;
		}

		if (data->msg_buf[MSG_ACCEL][0] == STM_LSM6DSO_INT_CHECK_RUNNING)
			pr_info("[FACTORY]: %s - STM_LSM6DSO_INT_CHECK_RUNNING\n", __func__);
		else
			pr_info("[FACTORY]: %s - Something wrong\n", __func__);
	}

	return size;
}

static ssize_t accel_lowpassfilter_store(struct device *dev,
	struct device_attribute *attr, const char *buf, size_t size)
{
	struct adsp_data *data = dev_get_drvdata(dev);
	uint8_t cnt = 0;
	int32_t msg_buf;

	if (sysfs_streq(buf, "1")) {
		msg_buf = 1;
	} else if (sysfs_streq(buf, "0")) {
		msg_buf = 0;
#ifdef CONFIG_SEC_FACTORY
	} else if (sysfs_streq(buf, "2")) {
		msg_buf = 2;
		pr_info("[FACTORY] %s: Pretest\n", __func__);
#endif
	} else {
		pr_info("[FACTORY] %s: wrong value\n", __func__);
		return size;
	}

	mutex_lock(&data->accel_factory_mutex);
	adsp_unicast(&msg_buf, sizeof(int32_t), MSG_ACCEL,
		0, MSG_TYPE_SET_ACCEL_LPF);

	while (!(data->ready_flag[MSG_TYPE_SET_ACCEL_LPF] & 1 << MSG_ACCEL) &&
		cnt++ < TIMEOUT_CNT)
		usleep_range(500, 550);

	data->ready_flag[MSG_TYPE_SET_ACCEL_LPF] &= ~(1 << MSG_ACCEL);
	mutex_unlock(&data->accel_factory_mutex);

	if (cnt >= TIMEOUT_CNT) {
		pr_err("[FACTORY] %s: Timeout!!!\n", __func__);
		return size;
	}

	pdata->lpf_onoff = (bool)data->msg_buf[MSG_ACCEL][0];

	pr_info("[FACTORY] %s: %d, 0x0A:%02x 0x0D:%02x 0x10:%02x\n", __func__,
		data->msg_buf[MSG_ACCEL][0], data->msg_buf[MSG_ACCEL][1],
		data->msg_buf[MSG_ACCEL][2], data->msg_buf[MSG_ACCEL][3]);

	return size;
}

#ifdef CONFIG_SEC_VIB_NOTIFIER
uint64_t motor_stop_timeout(int timeout_ms)
{
	uint64_t timeout_ns = timeout_ms * NSEC_PER_MSEC;

	if (timeout_ns > MAX_MOTOR_STOP_TIMEOUT)
		return timeout_ns;
	else
		return MAX_MOTOR_STOP_TIMEOUT;
}

int ssc_motor_notify(struct notifier_block *nb,
	unsigned long enable, void *v)
{
	struct vib_notifier_context *vib = (struct vib_notifier_context *)v;
	uint64_t timeout_ns = 0;

	pr_info("[FACTORY] %s: %s, idx: %d timeout: %d\n",
		__func__, enable ? "ON" : "OFF", vib->index, vib->timeout);

	if(enable == 1) {
		pdata_motor->idx = vib->index;
		pdata_motor->timeout = vib->timeout;

		if (pdata_motor->idx == 0)
			timeout_ns = motor_stop_timeout(pdata_motor->timeout);
		else
			timeout_ns = MAX_MOTOR_STOP_TIMEOUT;

		if (atomic_read(&pdata_motor->motor_state) == MOTOR_OFF) {
			atomic_set(&pdata_motor->motor_state, MOTOR_ON);
			queue_work(pdata_motor->slpi_motor_wq,
				&pdata_motor->work_slpi_motor);
		} else {
			hrtimer_cancel(&pdata_motor->motor_stop_timer);
			if (pdata_motor->idx == CALL_VIB_IDX) {
				queue_work(pdata_motor->slpi_motor_wq,
					&pdata_motor->work_slpi_motor);
				return 0;
			}
			hrtimer_start(&pdata_motor->motor_stop_timer,
				ns_to_ktime(timeout_ns),
				HRTIMER_MODE_REL);
		}
	} else {
		if (pdata_motor->idx == CALL_VIB_IDX) {
			atomic_set(&pdata_motor->motor_state, MOTOR_OFF);
			queue_work(pdata_motor->slpi_motor_wq,
				&pdata_motor->work_slpi_motor); 
		} else
			pr_info("[FACTORY] %s: Not support OFF\n", __func__);
	}

	return 0;
}

static enum hrtimer_restart motor_stop_timer_func(struct hrtimer *timer)
{
	pr_info("[FACTORY] %s\n", __func__);
	atomic_set(&pdata_motor->motor_state, MOTOR_OFF);
	queue_work(pdata_motor->slpi_motor_wq, &pdata_motor->work_slpi_motor);

	return HRTIMER_NORESTART;
}

void slpi_motor_work_func(struct work_struct *work)
{
	int32_t msg_buf = 0;
	uint64_t timeout_ns = 0;
	if (pdata_motor->idx == 0)
		timeout_ns = motor_stop_timeout(pdata_motor->timeout);
	else
		timeout_ns = MAX_MOTOR_STOP_TIMEOUT;

	if (atomic_read(&pdata_motor->motor_state) == MOTOR_ON) {
		if (pdata_motor->idx != CALL_VIB_IDX)
			hrtimer_start(&pdata_motor->motor_stop_timer,
				ns_to_ktime(timeout_ns),
				HRTIMER_MODE_REL);
		msg_buf = 1;
	} else if (atomic_read(&pdata_motor->motor_state) == MOTOR_OFF) {
		if (pdata_motor->idx != CALL_VIB_IDX)
			hrtimer_cancel(&pdata_motor->motor_stop_timer);
		msg_buf = 0;
	} else {
		pr_info("[FACTORY] %s: invalid state %d\n",
			__func__, (int)atomic_read(&pdata_motor->motor_state));
	}

	pr_info("[FACTORY] %s: msg_buf = %d, idx/timeout = %d/%d\n",
		__func__, msg_buf, pdata_motor->idx,
		(int)(timeout_ns / NSEC_PER_MSEC));

	adsp_unicast(&msg_buf, sizeof(int32_t), MSG_ACCEL,
		0, MSG_TYPE_SET_ACCEL_MOTOR);
}
#endif

static ssize_t accel_dhr_sensor_info_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	struct adsp_data *data = dev_get_drvdata(dev);
	uint8_t cnt = 0;
	char ctrl1_xl = 0;
	uint8_t fullscale = 0;

	adsp_unicast(NULL, 0, MSG_ACCEL, 0, MSG_TYPE_GET_DHR_INFO);
	while (!(data->ready_flag[MSG_TYPE_GET_DHR_INFO] & 1 << MSG_ACCEL) &&
		cnt++ < TIMEOUT_CNT)
		usleep_range(500, 550);

	data->ready_flag[MSG_TYPE_GET_DHR_INFO] &= ~(1 << MSG_ACCEL);

	if (cnt >= TIMEOUT_CNT) {
		pr_err("[FACTORY] %s: Timeout!!!\n", __func__);
	} else {
		ctrl1_xl = data->msg_buf[MSG_ACCEL][16];

		ctrl1_xl &= 0xC;

		switch (ctrl1_xl) {
		case 0xC:
			fullscale = 8;
			break;
		case 0x8:
			fullscale = 4;
			break;
		case 0x4:
			fullscale = 16;
			break;
		case 0:
			fullscale = 2;
			break;
		default:
			break;
		}
	}
	pr_info("[FACTORY] %s: f/s %u\n", __func__, fullscale);

	return snprintf(buf, PAGE_SIZE, "\"FULL_SCALE\":\"%uG\"\n", fullscale);
}

static DEVICE_ATTR(name, 0444, accel_name_show, NULL);
static DEVICE_ATTR(vendor, 0444, accel_vendor_show, NULL);
static DEVICE_ATTR(type, 0444, sensor_type_show, NULL);
static DEVICE_ATTR(calibration, 0664,
	accel_calibration_show, accel_calibration_store);
static DEVICE_ATTR(selftest, 0440,
	accel_selftest_show, NULL);
static DEVICE_ATTR(raw_data, 0444, accel_raw_data_show, NULL);
static DEVICE_ATTR(reactive_alert, 0664,
	accel_reactive_show, accel_reactive_store);
static DEVICE_ATTR(lowpassfilter, 0220,
	NULL, accel_lowpassfilter_store);
#ifdef CONFIG_SEC_FACTORY
static DEVICE_ATTR(dhr_sensor_info, 0444,
	accel_dhr_sensor_info_show, NULL);
#else
static DEVICE_ATTR(dhr_sensor_info, 0440,
	accel_dhr_sensor_info_show, NULL);
#endif

static struct device_attribute *acc_attrs[] = {
	&dev_attr_name,
	&dev_attr_vendor,
	&dev_attr_type,
	&dev_attr_calibration,
	&dev_attr_selftest,
	&dev_attr_raw_data,
	&dev_attr_reactive_alert,
	&dev_attr_lowpassfilter,
	&dev_attr_dhr_sensor_info,
	NULL,
};

void accel_factory_init_work(void)
{
	struct file *cal_filp = NULL;
	mm_segment_t old_fs;
	int32_t zero_data[ACCEL_RAW_DATA_CNT] = {0, };
	int ret = 0;

	old_fs = get_fs();
	set_fs(KERNEL_DS);

	cal_filp = filp_open(ACCEL_FACTORY_CAL_PATH, O_RDONLY, 0440);
	if (PTR_ERR(cal_filp) == -ENOENT || PTR_ERR(cal_filp) == -ENXIO) {
		pr_info("[FACTORY] %s : no accel_factory_cal file\n", __func__);
		set_fs(old_fs);
		set_accel_cal_data(zero_data, true);
	} else if (IS_ERR(cal_filp)) {
		pr_err("[FACTORY]: %s - filp_open error\n", __func__);
		set_fs(old_fs);
	} else {
		pr_info("[FACTORY] %s : already exist\n", __func__);
		ret = vfs_read(cal_filp, (char *)zero_data,
			ACCEL_RAW_DATA_CNT * sizeof(int32_t), &cal_filp->f_pos);
		if (ret >= 0 && ret != sizeof(zero_data)) {
			pr_err("[FACTORY] %s: incomplete calibration %d\n", __func__, ret);
			filp_close(cal_filp, current->files);
			set_fs(old_fs);
			return;
		}
		if (ret < 0) {
			pr_err("[FACTORY] %s: fd read fail:%d\n", __func__, ret);
			zero_data[0] = zero_data[1] = zero_data[2] = 0;
			adsp_unicast(zero_data, sizeof(zero_data),
				MSG_ACCEL, 0, MSG_TYPE_SET_CAL_DATA);
			filp_close(cal_filp, current->files);
			set_fs(old_fs);
			return;
		}
		adsp_unicast(zero_data, sizeof(zero_data),
			MSG_ACCEL, 0, MSG_TYPE_SET_CAL_DATA);
		filp_close(cal_filp, current->files);
		set_fs(old_fs);
	}
}

#ifdef CONFIG_SEC_VIB_NOTIFIER
/*
 * a52sxq 6.12: vibrator on/off to the SSC (accelerometer masking while the motor runs), as 5.4
 * (CONFIG_SEC_VIB_NOTIFIER=y, both ends built in there). Here the notifier chain lives in
 * sec_vibrator.ko, which the ramdisks load in a LATER stage than adsp_factory_dlkm.ko. A direct
 * call would make this module depend on sec_vibrator (load order + modules.dep change), so the
 * two functions are looked up with symbol_get() once that module is there. A ramdisk whose
 * sec_vibrator.ko does not export sec_vib_notifier_register: one line after the last try, no
 * masking (as before this change). 5.4 registered before the workqueue existed; here the
 * listener is only added after everything it uses is set up.
 */
#define A52_MOTOR_BIND_MS	2000
#define A52_MOTOR_BIND_TRIES	90

static void a52_motor_bind_work_fn(struct work_struct *work);
static DECLARE_DELAYED_WORK(a52_motor_bind_work, a52_motor_bind_work_fn);
static int a52_motor_bind_tries;
static bool a52_motor_bound;

static void a52_motor_bind_work_fn(struct work_struct *work)
{
	int (*reg)(struct notifier_block *nb);

	if (a52_motor_bound)
		return;
	reg = symbol_get(sec_vib_notifier_register);
	if (!reg) {
		if (++a52_motor_bind_tries < A52_MOTOR_BIND_TRIES)
			schedule_delayed_work(&a52_motor_bind_work, msecs_to_jiffies(A52_MOTOR_BIND_MS));
		else
			pr_err("[FACTORY] %s: no sec_vib_notifier_register after %d tries: no motor masking\n",
				__func__, a52_motor_bind_tries);
		return;
	}
	/* the reference on sec_vibrator.ko taken by symbol_get() is kept while registered */
	a52_motor_bound = true;
	reg(&pdata_motor->motor_nb);
	pr_info("[FACTORY] %s: vibrator notifier registered (try %d)\n", __func__, a52_motor_bind_tries + 1);
}

static void a52_motor_unbind(void)
{
	int (*unreg)(struct notifier_block *nb);

	cancel_delayed_work_sync(&a52_motor_bind_work);
	if (!a52_motor_bound)
		return;
	unreg = symbol_get(sec_vib_notifier_unregister);
	if (unreg) {
		unreg(&pdata_motor->motor_nb);
		symbol_put(sec_vib_notifier_unregister);
		symbol_put(sec_vib_notifier_register);
	}
	a52_motor_bound = false;
}
#endif

static int __init lsm6dso_accel_factory_init(void)
{
	int ret = -ENOMEM;

	pdata = kzalloc(sizeof(*pdata), GFP_KERNEL);
	if (!pdata)
		return -ENOMEM;
	pdata->lpf_onoff = true;
	pdata->st_complete = true;

#ifdef CONFIG_SEC_VIB_NOTIFIER
	pdata_motor = kzalloc(sizeof(*pdata_motor), GFP_KERNEL);
	if (!pdata_motor)
		goto free_accel;

	pdata_motor->motor_nb.notifier_call = ssc_motor_notify;
	pdata_motor->motor_nb.priority = 1;
	hrtimer_init(&pdata_motor->motor_stop_timer, CLOCK_MONOTONIC, HRTIMER_MODE_REL);
	pdata_motor->motor_stop_timer.function = motor_stop_timer_func;
	pdata_motor->slpi_motor_wq =
		create_singlethread_workqueue("slpi_motor_wq");
	if (!pdata_motor->slpi_motor_wq)
		goto free_motor;

	INIT_WORK(&pdata_motor->work_slpi_motor, slpi_motor_work_func);
	atomic_set(&pdata_motor->motor_state, MOTOR_OFF);
#endif

	/* Sysfs callbacks can run as soon as the attributes are published. */
	ret = adsp_factory_register(MSG_ACCEL, acc_attrs);
	if (ret)
		goto registration_failed;
#ifdef CONFIG_SEC_VIB_NOTIFIER
	schedule_delayed_work(&a52_motor_bind_work, msecs_to_jiffies(A52_MOTOR_BIND_MS));
#endif
	pr_info("[FACTORY] %s\n", __func__);
	return 0;

registration_failed:
#ifdef CONFIG_SEC_VIB_NOTIFIER
	destroy_workqueue(pdata_motor->slpi_motor_wq);
free_motor:
	kfree(pdata_motor);
	pdata_motor = NULL;
free_accel:
#endif
	kfree(pdata);
	pdata = NULL;
	return ret;
}

static void __exit lsm6dso_accel_factory_exit(void)
{
	adsp_factory_unregister(MSG_ACCEL);
#ifdef CONFIG_SEC_VIB_NOTIFIER
	a52_motor_unbind();
	if (atomic_read(&pdata_motor->motor_state) == MOTOR_ON)
		hrtimer_cancel(&pdata_motor->motor_stop_timer);

	if (pdata_motor != NULL && pdata_motor->slpi_motor_wq != NULL) {
		cancel_work_sync(&pdata_motor->work_slpi_motor);
		destroy_workqueue(pdata_motor->slpi_motor_wq);
		pdata_motor->slpi_motor_wq = NULL;
		kfree(pdata_motor);
	}
#endif
	pr_info("[FACTORY] %s\n", __func__);
}
module_init(lsm6dso_accel_factory_init);
module_exit(lsm6dso_accel_factory_exit);
