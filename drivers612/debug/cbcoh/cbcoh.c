// SPDX-License-Identifier: GPL-2.0
// DIAGNOSTIC ONLY: marks the non-secure CDSP fastrpc compute context banks
// dma-coherent at runtime (what "dma-coherent" in DT would do), to test whether
// CDSP HTP failures on 6.12 come from the 5.4 "dma-coherent-hint-cached" IO
// coherency being lost. Reboot after use: mappings made before the flip keep
// their old attributes. Unloading does not undo it.
#include <linux/module.h>
#include <linux/platform_device.h>
#include <linux/of.h>
#include <linux/device.h>

static int on = 1;
module_param(on, int, 0444);

static int visit(struct device *dev, void *data)
{
	const char *label;
	int *n = data;

	if (!dev->of_node || !of_device_is_compatible(dev->of_node, "qcom,msm-fastrpc-compute-cb"))
		return 0;
	if (of_property_read_string(dev->of_node, "label", &label) || strcmp(label, "cdsprpc-smd"))
		return 0;
	if (of_property_read_bool(dev->of_node, "qcom,secure-context-bank"))
		return 0;
	pr_info("cbcoh: %s %pOFn dma_coherent %d -> %d\n", dev_name(dev), dev->of_node,
		dev->dma_coherent, on);
	dev->dma_coherent = on;
	(*n)++;
	return 0;
}

static int __init cbcoh_init(void)
{
	int n = 0;

	bus_for_each_dev(&platform_bus_type, NULL, &n, visit);
	pr_info("cbcoh: %d CDSP context banks set\n", n);
	return 0;
}

static void __exit cbcoh_exit(void) { }
module_init(cbcoh_init);
module_exit(cbcoh_exit);
MODULE_LICENSE("GPL");
