// SPDX-License-Identifier: GPL-2.0
/*
 * a52sxq: cap f2fs write bios (One UI 6.12 line, 2026-12-10).
 *
 * Same fix as a52sxq_dsp_boot f2fs_max_io (b0c7499d, measured on rb115hvf: fsync tail 35-101 ms ->
 * 1.7 ms, f2fs_write_end_io max 42-97 ms -> ~1 ms), as a module of its own so it does not depend on
 * the ROM's dsp_boot variant. 6.12 f2fs merges contiguous pages into multi-page bvecs; a large
 * fsync'd write goes out as a handful of huge bios and each completion ends writeback for thousands
 * of folios in one call. f2fs's own max_io_bytes (default 0 = unlimited) limits the bio size.
 *
 * /data is mounted long after the first stage, so a delayed work sets max_io_bytes on every mounted
 * f2fs: first run after delay_s, then every period_s, runs times in total (idempotent). The store()
 * of the sysfs attribute is called through kernfs (no VFS, no SELinux dependency), like dsp_boot.
 */
#include <linux/fs.h>
#include <linux/kernfs.h>
#include <linux/kobject.h>
#include <linux/module.h>
#include <linux/slab.h>
#include <linux/sysfs.h>
#include <linux/workqueue.h>

static unsigned int max_io = 1048576;
module_param(max_io, uint, 0444);
MODULE_PARM_DESC(max_io, "f2fs max_io_bytes (default 1048576; 0 = do nothing)");
static unsigned int delay_s = 20;
module_param(delay_s, uint, 0444);
static unsigned int period_s = 20;
module_param(period_s, uint, 0444);
static unsigned int runs = 12;
module_param(runs, uint, 0444);
static unsigned int applied;
module_param(applied, uint, 0444);
MODULE_PARM_DESC(applied, "successful stores so far (read-only)");

static struct delayed_work cap_work;
static unsigned int runs_done;

static ssize_t cap_store(struct kernfs_node *dir, const char *val)
{
	struct kernfs_node *kn = kernfs_find_and_get(dir, "max_io_bytes");
	const struct sysfs_ops *ops;
	struct kobject *kobj;
	ssize_t n = -EIO;
	char *buf;

	if (!kn)
		return -ENOENT;
	if (kernfs_type(kn) != KERNFS_FILE || !dir->priv || !kn->priv) {
		kernfs_put(kn);
		return -EINVAL;
	}
	kobj = kobject_get(dir->priv);
	ops = kobj && kobj->ktype ? kobj->ktype->sysfs_ops : NULL;
	buf = kzalloc(PAGE_SIZE, GFP_KERNEL);
	if (!buf) {
		n = -ENOMEM;
	} else if (ops && ops->show && ops->store) {
		/* skip the store when the value is already there (later runs) */
		n = ops->show(kobj, kn->priv, buf);
		if (n > 0 && buf[n - 1] == '\n')
			buf[n - 1] = 0;
		if (n > 0 && !strcmp(buf, val)) {
			n = 0;
		} else {
			size_t len = strscpy(buf, val, PAGE_SIZE);

			n = ops->store(kobj, kn->priv, buf, len);
		}
	}
	kfree(buf);
	kobject_put(kobj);
	kernfs_put(kn);
	return n;
}

static void cap_one(struct super_block *sb, void *arg)
{
	struct kernfs_node *f2fs = arg, *dir = kernfs_find_and_get(f2fs, sb->s_id);
	char val[16];
	ssize_t n;

	if (!dir)
		return;
	snprintf(val, sizeof(val), "%u", max_io);
	n = cap_store(dir, val);
	kernfs_put(dir);
	if (n > 0) {
		applied++;
		pr_info("a52sxq_f2fs_cap: %s max_io_bytes %s\n", sb->s_id, val);
	} else if (n < 0) {
		pr_warn("a52sxq_f2fs_cap: %s max_io_bytes %s: %zd\n", sb->s_id, val, n);
	}
}

static void cap_fn(struct work_struct *w)
{
	struct file_system_type *t = get_fs_type("f2fs");
	struct kernfs_node *f2fs = fs_kobj && fs_kobj->sd ? kernfs_find_and_get(fs_kobj->sd, "f2fs") : NULL;

	if (t && f2fs)
		iterate_supers_type(t, cap_one, f2fs);
	if (f2fs)
		kernfs_put(f2fs);
	if (t)
		module_put(t->owner);
	if (++runs_done < runs)
		schedule_delayed_work(&cap_work, period_s * HZ);
}

static int __init cap_init(void)
{
	INIT_DELAYED_WORK(&cap_work, cap_fn);
	if (max_io && runs)
		schedule_delayed_work(&cap_work, delay_s * HZ);
	return 0;
}

static void __exit cap_exit(void)
{
	cancel_delayed_work_sync(&cap_work);
}

module_init(cap_init);
module_exit(cap_exit);
MODULE_DESCRIPTION("a52sxq: f2fs max_io_bytes cap for f2fs mounted after boot (One UI 6.12)");
MODULE_LICENSE("GPL");
