#!/usr/bin/env python3
"""Mechanical 5.4 -> 6.12 source edits for the A52s (Samsung SM7325) camera
techpack. Run by port.sh on a fresh copy of techpack/camera/drivers; nothing
is edited by hand, so the port can be regenerated from the Samsung source.
The rule set follows what the redwood SM7325 port found necessary
(donors/redwood-6.12/modules/camera54), re-implemented here and extended for
Samsung's additions. API changes that can be expressed as macros or inline
wrappers live in compat/cam_compat_612.h instead."""
import os, re, sys

root = sys.argv[1]
log = []

def walk(exts=(".c", ".h")):
    for d, _, fs in os.walk(root):
        for f in sorted(fs):
            if f.endswith(exts):
                yield os.path.join(d, f)

def read(p):
    return open(p, errors="replace").read()

def body_span(s, pos):
    """span of the {...} block that starts at or after pos"""
    a = s.index("{", pos)
    depth = 0
    for k in range(a, len(s)):
        if s[k] == "{":
            depth += 1
        elif s[k] == "}":
            depth -= 1
            if not depth:
                return a, k + 1
    raise ValueError("unbalanced")

def call_end(s, pos):
    """pos is just after the '(' of a call; returns (end, top-level commas)"""
    depth, commas, j = 1, 0, pos
    while depth:
        c = s[j]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif c == "," and depth == 1:
            commas += 1
        j += 1
    return j, commas

def add_arg(s, fn, nargs, extra):
    out, i = [], 0
    for m in re.finditer(r"\b" + fn + r"\s*\(", s):
        if m.start() < i:
            continue
        j, commas = call_end(s, m.end())
        out.append(s[i:j - 1] + ", " + extra + ")" if commas + 1 == nargs else s[i:j])
        i = j
    out.append(s[i:])
    return "".join(out)

# driver callbacks whose prototypes changed
removes, i2c_probes = set(), set()
for p in walk((".c",)):
    t = read(p)
    removes |= set(re.findall(r"\.remove\s*=\s*(\w+)", t))
    i2c_probes |= set(re.findall(r"\.probe\s*=\s*(\w+)", t))

DEBUGFS = r"debugfs_create_(?:bool|u8|u16|u32|u64|x8|x16|x32|x64|size_t|atomic_t|ulong)"
n = 0
for p in walk():
    s = o = read(p)
    # headers that moved or went away
    s = s.replace("#include <linux/dma-contiguous.h>", "#include <linux/dma-map-ops.h>")
    s = s.replace("#include <linux/dma-iommu.h>", "")
    s = s.replace("#include <linux/ion_kernel.h>", "#include <linux/ion.h>")
    s = s.replace("#include <soc/qcom/scm.h>", "")
    s = s.replace("#include <mm/slab.h>", "#include <linux/slab.h>")
    # debugfs_create_<type>() return void
    s = re.sub(r"(?:[\w\->.\[\]]+)\s*=\s*(" + DEBUGFS + r"\s*\()", r"\1", s)
    # 64-bit time only
    s = re.sub(r"\bstruct timespec\b(?!64)", "struct timespec64", s)
    s = re.sub(r"\bktime_to_timespec\(", "ktime_to_timespec64(", s)
    s = re.sub(r"\bget_monotonic_boottime\(", "ktime_get_boottime_ts64(", s)
    s = re.sub(r"\bgetnstimeofday\(", "ktime_get_real_ts64(", s)
    # dma-buf: callers do not hold the reservation lock
    s = re.sub(r"\bdma_buf_map_attachment\(", "dma_buf_map_attachment_unlocked(", s)
    s = re.sub(r"\bdma_buf_unmap_attachment\(", "dma_buf_unmap_attachment_unlocked(", s)
    s = re.sub(r"\bdma_buf_vmap\(", "cam_dma_buf_vmap(", s)
    s = re.sub(r"\bdma_buf_vunmap\(", "cam_dma_buf_vunmap(", s)
    # iommu_map()/iommu_map_sg() take a gfp
    s = add_arg(s, "iommu_map", 5, "GFP_KERNEL")
    s = add_arg(s, "iommu_map_sg", 5, "GFP_KERNEL")
    # list_sort() comparators take const list heads
    s = re.sub(r"(int\s+\w+\s*\(\s*void\s*\*\s*\w+\s*,\s*)struct list_head\s*\*\s*(\w+)\s*,\s*struct list_head\s*\*\s*(\w+)\s*\)",
               r"\1const struct list_head *\2, const struct list_head *\3)", s)
    # platform/i2c/spi .remove return void
    for name in removes:
        pat = r"(?:static\s+)?(int|int32_t)\s+" + name + r"\s*\(\s*struct\s+(?:platform_device|i2c_client|spi_device)\s*\*\s*\w*\s*\)"
        for m in list(re.finditer(pat, s))[::-1]:
            head = re.sub(r"\b(int|int32_t)(\s+)" + name, r"void\2" + name, m.group(0), count=1)
            if s[m.end():m.end() + 40].lstrip().startswith("{"):
                a, b = body_span(s, m.end())
                s = s[:m.start()] + head + s[m.end():a] + re.sub(r"\b(int|int32_t)(\s+)rc(\s*=\s*0;)", r"\1\2rc __maybe_unused\3", re.sub(r"\breturn\s+[^;]+;", "return;", s[a:b])) + s[b:]
            else:
                s = s[:m.start()] + head + s[m.end():]
    # i2c .probe lost its id argument
    for name in i2c_probes:
        m = re.search(r"((?:static\s+)?(?:int|int32_t)\s+" + name + r"\s*\(\s*struct\s+i2c_client\s*\*\s*(\w+)\s*),\s*const\s+struct\s+i2c_device_id\s*\*\s*(\w+)\s*\)", s)
        if not m:
            continue
        a, b = body_span(s, m.end())
        body = s[a:b]
        if re.search(r"\b" + m.group(3) + r"\b", body):
            body = "{\n\tconst struct i2c_device_id *%s __maybe_unused = i2c_client_get_device_id(%s);\n" % (m.group(3), m.group(2)) + body[1:]
        s = s[:m.start()] + m.group(1) + ")" + s[m.end():a] + body + s[b:]
    # the force-included compat header pulls in printk.h before these
    s = re.sub(r"^#define pr_fmt\(", "#undef pr_fmt\n#define pr_fmt(", s, flags=re.M)
    # class_create() lost its module argument
    s = re.sub(r"\bclass_create\(\s*THIS_MODULE\s*,\s*", "class_create(", s)
    if s != o:
        open(p, "w").write(s)
        n += 1
log.append("generic rules changed %d files" % n)

def edit(rel, pairs, must=True):
    f = os.path.join(root, rel)
    t = read(f)
    for a, b in pairs:
        if a not in t:
            if must:
                raise SystemExit("port612.py: %s: anchor not found: %r" % (rel, a[:70]))
            log.append("SKIPPED (anchor missing) %s: %r" % (rel, a[:50]))
            continue
        t = t.replace(a, b)
    open(f, "w").write(t)

def resub(rel, pat, rep, flags=0):
    f = os.path.join(root, rel)
    t = read(f)
    t2, k = re.subn(pat, rep, t, flags=flags)
    open(f, "w").write(t2)
    log.append("%s: %d x %s" % (rel, k, pat[:50]))

# trace header location and __assign_str() (single argument since 6.10)
resub("cam_utils/cam_trace.h", r"#define TRACE_INCLUDE_PATH .*", "#define TRACE_INCLUDE_PATH .")
resub("cam_utils/cam_trace.h", r"#define TRACE_INCLUDE_FILE .*", "#define TRACE_INCLUDE_FILE cam_trace")
resub("cam_utils/cam_trace.h", r"__assign_str\((\w+),[^;]*\);", r"__assign_str(\1);")

# interconnect: 5.4 icc_get(dev, src_id, dst_id) is gone; take the path from
# the DT node the ids were read from.
edit("cam_utils/cam_soc_bus.h", [("\tuint32_t dst_id;\n\tint num_usecases;",
     "\tuint32_t dst_id;\n\tstruct device_node *icc_np;\n\tint num_usecases;")])
edit("cam_cpas/cam_cpas_soc.c", [
    ("\t\t\t\t\tcpas_core->axi_port[mnoc_idx].bus_client\n\t\t\t\t\t.common_data.dst_id = dst_args.args[0];",
     "\t\t\t\t\tcpas_core->axi_port[mnoc_idx].bus_client\n\t\t\t\t\t.common_data.dst_id = dst_args.args[0];\n\t\t\t\t\tcpas_core->axi_port[mnoc_idx].bus_client\n\t\t\t\t\t.common_data.icc_np = mnoc_node;"),
    ("\t\tcpas_core->ahb_bus_client.common_data.dst_id = dst_args.args[0];",
     "\t\tcpas_core->ahb_bus_client.common_data.dst_id = dst_args.args[0];\n\t\tcpas_core->ahb_bus_client.common_data.icc_np = of_node;"),
], must=False)
edit("cam_utils/cam_soc_icc.c", [("bus_client_data->icc_data = icc_get(&pdev->dev,\n\t\tbus_client->common_data->src_id,\n\t\tbus_client->common_data->dst_id);",
     "bus_client_data->icc_data = cam_icc_get_np(\n\t\tbus_client->common_data->icc_np);")], must=False)

# of_find_node_by_name(from, ..) searches every node AFTER `from`, not only its children: it
# only gives the right AXI port when level3-nodes come first in the tree (as in the phone's
# dtb). Our overlay keeps level0..3 order -> 36 nodes "found" a port, mnoc_idx passed
# CAM_CPAS_MAX_AXI_PORTS and the CPAS probe failed with a silent -EINVAL (run ab-s41).
resub("cam_cpas/cam_cpas_soc.c", r"of_find_node_by_name\(curr_node,\s*\"qcom,axi-port-mnoc\"\)",
      'of_get_child_by_name(curr_node, "qcom,axi-port-mnoc")')
resub("cam_cpas/cam_cpas_soc.c", r"of_find_node_by_name\(curr_node,\s*\"qcom,axi-port-camnoc\"\)",
      'of_get_child_by_name(curr_node, "qcom,axi-port-camnoc")')

# Same DT-order change, second victim: parents were linked in the same pass that parses
# the levels, which only works root-first (5.4: level3..level0). The fdtoverlay-merged
# 6.12 tree lists level0..level3, so tree_node[] of the parent was still NULL, every node
# got parent_node = NULL and cam_cpas_hw.c dropped every AXI/MNOC bandwidth vote without
# an error (audit 2026-11-18, x-dt-order). Link parents in a second pass instead.
edit("cam_cpas/cam_cpas_soc.c", [("""			parent_node = of_parse_phandle(curr_node,
				"parent-node", 0);
			if (parent_node) {
				of_property_read_u32(parent_node, "cell-index",
					&cell_idx);
				curr_node_ptr->parent_node =
					soc_private->tree_node[cell_idx];
			} else {
				CAM_DBG(CAM_CPAS,
					"no parent node at this level");
			}
		}
	}
	mutex_init(&cpas_core->tree_lock);
""", """		}
	}
	/*
	 * a52sxq: link parents only after every level is parsed. The 6.12
	 * board tree (fdtoverlay-merged) lists level0..level3, while 5.4
	 * listed level3..level0, so the parent's tree_node[] was still NULL
	 * and every AXI vote was dropped.
	 */
	for (i = 0; i < CAM_CPAS_MAX_TREE_NODES; i++) {
		curr_node_ptr = soc_private->tree_node[i];
		if (!curr_node_ptr)
			continue;
		parent_node = of_parse_phandle(curr_node_ptr->tree_dev_node,
			"parent-node", 0);
		if (!parent_node)
			continue;
		rc = of_property_read_u32(parent_node, "cell-index", &cell_idx);
		of_node_put(parent_node);
		if (rc || cell_idx >= CAM_CPAS_MAX_TREE_NODES ||
		    !soc_private->tree_node[cell_idx]) {
			CAM_ERR(CAM_CPAS, "%s: unresolved parent-node",
				curr_node_ptr->node_name);
			return -EINVAL;
		}
		curr_node_ptr->parent_node = soc_private->tree_node[cell_idx];
	}
	mutex_init(&cpas_core->tree_lock);
""")])

# SMMU: qcom domain attributes of 5.4 have no 6.12 equivalent (fault model is
# a DT property "qcom,iommu-faults" now; the discard region must be kept out
# with iommu-addresses / qcom,iommu-dma-addr-pool in the DT)
edit("cam_smmu/cam_smmu_api.c", [
    ("\t\tiommu_dma_enable_best_fit_algo(dev);\n", ""),
    ("\t\tif (cb->discard_iova_start)\n\t\t\tiommu_dma_reserve_iova(dev, cb->discard_iova_start,\n\t\t\t\tcb->discard_iova_len);\n", ""),
], must=False)
resub("cam_smmu/cam_smmu_api.c", r"iommu_domain_set_attr\(cb->domain,\s*DOMAIN_ATTR_\w+,\s*&\w+\)", "0")
# iommu_map_sg() walks the CPU scatterlist: orig_nents, not the dma_map_sg()
# merged count (redwood: the 1 MB secheap mapped only its first 64 KB)
f = os.path.join(root, "cam_smmu/cam_smmu_api.c")
t = read(f); out = []; i = 0; k = 0
for m in re.finditer(r"\biommu_map_sg\(", t):
    j, _ = call_end(t, m.end())
    seg = t[m.start():j]
    k += seg.count("table->nents")
    out.append(t[i:m.start()] + seg.replace("table->nents", "table->orig_nents")); i = j
out.append(t[i:]); open(f, "w").write("".join(out))
log.append("cam_smmu_api.c: %d iommu_map_sg nents -> orig_nents" % k)

# IRQs are not IORESOURCE_IRQ resources of DT platform devices any more
edit("cam_utils/cam_soc_util.c", [("""		soc_info->irq_line =
			platform_get_resource_byname(soc_info->pdev,
			IORESOURCE_IRQ, soc_info->irq_name);
		if (!soc_info->irq_line) {""", """		int irq = platform_get_irq_byname(soc_info->pdev,
			soc_info->irq_name);

		soc_info->irq_line = irq < 0 ? NULL :
			devm_kzalloc(&soc_info->pdev->dev,
				sizeof(*soc_info->irq_line), GFP_KERNEL);
		if (soc_info->irq_line) {
			soc_info->irq_line->start = irq;
			soc_info->irq_line->end = irq;
			soc_info->irq_line->flags = IORESOURCE_IRQ;
			soc_info->irq_line->name = soc_info->irq_name;
		}
		if (!soc_info->irq_line) {""")], must=False)

# fault model: was DOMAIN_ATTR_FAULT_MODEL_{NO_STALL,HUPCF} at run time; on
# 6.12 it is the DT property qcom,iommu-faults on each context bank
edit("cam_smmu/cam_smmu_api.c", [
    ("\tint32_t stall_disable = 1;", "\tint32_t stall_disable __maybe_unused = 1;"),
    ("\tint32_t hupcf = 1;", "\tint32_t hupcf __maybe_unused = 1;")], must=False)
# struct kmem_cache is opaque outside mm/ now
edit("cam_req_mgr/cam_req_mgr_dev.c", [("g_cam_req_mgr_timer_cachep->name", "\"crm_timer\"")], must=False)
# SOF-freeze watchdog as stock: the LineageOS 5.4 tree (our donor) has 1000 ms, the stock-derived 5.4 tree
# (kernel_a52sxq_bone techpack/camera/drivers/cam_req_mgr/cam_req_mgr_core.h:16) has 5000 ms (SPEC/05 P1-3).
edit("cam_req_mgr/cam_req_mgr_core.h", [("#define CAM_REQ_MGR_WATCHDOG_TIMEOUT          1000\n",
     "#define CAM_REQ_MGR_WATCHDOG_TIMEOUT          5000\n")])
# Keep the SAFE LUT enabled while any full or paused IFE context owns it.
safe_mgr = "cam_isp/isp_hw_mgr/cam_ife_hw_mgr.c"
changes = [
    ("/* entry function: stop_hw */",
     """static void cam_ife_mgr_deinit_active(struct cam_ife_hw_mgr_ctx *ctx)
{
	if (!ctx->init_done)
		return;

	cam_ife_hw_mgr_deinit_hw(ctx);

	mutex_lock(&g_ife_hw_mgr.ctx_mutex);
	if (!atomic_dec_return(&g_ife_hw_mgr.active_ctx_cnt) &&
		cam_ife_notify_safe_lut_scm(CAM_IFE_SAFE_DISABLE))
		CAM_ERR(CAM_ISP, "SAFE SCM disable failed");
	mutex_unlock(&g_ife_hw_mgr.ctx_mutex);
}

/* entry function: stop_hw */"""),
    ("""	cam_ife_hw_mgr_deinit_hw(ctx);
	CAM_DBG(CAM_ISP,
		"Stop success for ctx id:%d rc :%d", ctx->ctx_index, rc);

	mutex_lock(&g_ife_hw_mgr.ctx_mutex);
	if (!atomic_dec_return(&g_ife_hw_mgr.active_ctx_cnt)) {
		rc = cam_ife_notify_safe_lut_scm(CAM_IFE_SAFE_DISABLE);
		if (rc) {
			CAM_ERR(CAM_ISP,
				"SAFE SCM call failed:Check TZ/HYP dependency");
			rc = 0;
		}
	}
	mutex_unlock(&g_ife_hw_mgr.ctx_mutex);""",
     """	cam_ife_mgr_deinit_active(ctx);
	CAM_DBG(CAM_ISP,
		"Stop success for ctx id:%d rc :%d", ctx->ctx_index, rc);"""),
    ("""	if (!atomic_fetch_inc(&g_ife_hw_mgr.active_ctx_cnt)) {
		rc = cam_ife_notify_safe_lut_scm(CAM_IFE_SAFE_ENABLE);
		if (rc) {
			CAM_ERR(CAM_ISP,
				"SAFE SCM call failed:Check TZ/HYP dependency");
			rc = -EFAULT;
			goto deinit_hw;
		}
	}""",
     """	if (!atomic_read(&g_ife_hw_mgr.active_ctx_cnt) &&
		cam_ife_notify_safe_lut_scm(CAM_IFE_SAFE_ENABLE)) {
		mutex_unlock(&g_ife_hw_mgr.ctx_mutex);
		CAM_ERR(CAM_ISP, "SAFE SCM enable failed");
		rc = -EFAULT;
		cam_ife_hw_mgr_deinit_hw(ctx);
		goto tasklet_stop;
	}
	atomic_inc(&g_ife_hw_mgr.active_ctx_cnt);"""),
    ("""safe_disable:
	cam_ife_notify_safe_lut_scm(CAM_IFE_SAFE_DISABLE);

deinit_hw:
	cam_ife_hw_mgr_deinit_hw(ctx);""",
     """safe_disable:
	/* A resumed context still owns its original full-start reference. */
	cam_ife_mgr_deinit_active(ctx);"""),
    ("""	if (ctx->init_done)
		cam_ife_hw_mgr_deinit_hw(ctx);""",
     """	if (ctx->init_done)
		cam_ife_mgr_deinit_active(ctx);"""),
]
mgr = read(os.path.join(root, safe_mgr))
for old, new in changes:
    if mgr.count(old) != 1 or new in mgr:
        raise SystemExit(f"{safe_mgr}: expected one SAFE anchor: {old[:70]!r}")
edit(safe_mgr, changes)

# ISP passes a link handle on flush. Device lookup rejects every pause.
# Publish READY only once the watchdog exists. On init failure preserve
# the prior link state and propagate the error before notifying devices.
crm = "cam_req_mgr/cam_req_mgr_core.c"
ready = """			spin_lock_bh(&link->link_state_spin_lock);
			link->state = CAM_CRM_LINK_STATE_READY;
			spin_unlock_bh(&link->link_state_spin_lock);
			if (control->init_timeout[i])
				link->skip_init_frame = true;
"""
changes = [
    ("link = (struct cam_req_mgr_core_link *)\n\t\tcam_get_device_priv(timer_data->link_hdl);",
     "link = cam_get_link_priv(timer_data->link_hdl);"),
    (ready, ""),
    ("""				rc = -EFAULT;
			}
			/* Pause the timer before sensor stream on */
			link->watchdog->pause_timer = true;""",
     """				mutex_unlock(&link->lock);
				break;
			}
			spin_lock_bh(&link->link_state_spin_lock);
			link->watchdog->pause_timer = true;
			link->skip_init_frame = !!control->init_timeout[i];
			link->state = CAM_CRM_LINK_STATE_READY;
			spin_unlock_bh(&link->link_state_spin_lock);"""),
]
core = read(os.path.join(root, crm))
for old, new in changes:
    if core.count(old) != 1:
        raise SystemExit(f"{crm}: expected one watchdog anchor: {old[:70]!r}")
edit(crm, changes)

# IRQ teardown must not turn a failed VFE reset into a successful init.
vfe = "cam_isp/isp_hw_mgr/isp_hw/vfe_hw/cam_vfe_core.c"
changes = [
    ("""int cam_vfe_deinit_hw(void *hw_priv, void *deinit_hw_args, uint32_t arg_size)
{""",
     """int cam_vfe_deinit_hw(void *hw_priv, void *deinit_hw_args, uint32_t arg_size)
{
	int reset_rc;"""),
    ("""rc = cam_vfe_reset(hw_priv, &reset_core_args, sizeof(uint32_t));

	/* Turn OFF""",
     """reset_rc = cam_vfe_reset(hw_priv, &reset_core_args, sizeof(uint32_t));

	/* Turn OFF"""),
    ("""return rc;
}

int cam_vfe_reset(""",
     """return reset_rc ? reset_rc : rc;
}

int cam_vfe_reset("""),
    ("""top_reset_irq_reg_mask[CAM_IFE_IRQ_REGISTERS_MAX];
	int rc;""",
     """top_reset_irq_reg_mask[CAM_IFE_IRQ_REGISTERS_MAX];
	int rc, irq_rc;"""),
    ("""	core_info->vfe_top->hw_ops.reset(core_info->vfe_top->top_priv,
		reset_core_args, arg_size);

	/* Wait for Completion or Timeout of 500ms */
	rc = wait_for_completion_timeout(&vfe_hw->hw_complete, 500);

	if (!rc)
		CAM_ERR(CAM_ISP, "Reset Timeout");
	else
		CAM_DBG(CAM_ISP, "reset complete done (%d)", rc);

	rc = cam_irq_controller_unsubscribe_irq(
		core_info->vfe_irq_controller, core_info->reset_irq_handle);
	if (rc)
		CAM_ERR(CAM_ISP, "Error. Unsubscribe failed");

	CAM_DBG(CAM_ISP, "Exit");
	return rc;""",
     """	rc = core_info->vfe_top->hw_ops.reset(core_info->vfe_top->top_priv,
		reset_core_args, arg_size);
	if (!rc && !wait_for_completion_timeout(&vfe_hw->hw_complete,
			msecs_to_jiffies(500))) {
		CAM_ERR(CAM_ISP, "Reset Timeout");
		rc = -ETIMEDOUT;
	}

	irq_rc = cam_irq_controller_unsubscribe_irq(
		core_info->vfe_irq_controller, core_info->reset_irq_handle);
	if (irq_rc)
		CAM_ERR(CAM_ISP, "Error. Unsubscribe failed rc=%d", irq_rc);
	else
		core_info->reset_irq_handle = 0;

	return rc ? rc : irq_rc;"""),
]
core = read(os.path.join(root, vfe))
for old, new in changes:
    if core.count(old) != 1:
        raise SystemExit(f"{vfe}: expected one reset anchor: {old[:70]!r}")
edit(vfe, changes)

# Both manager entry points must observe the reset result. The overflow
# callback owns the queued payload, including every failed recovery.
ife = "cam_isp/isp_hw_mgr/cam_ife_hw_mgr.c"
changes = [
    ('''		vfe_hw_intf->hw_ops.reset(vfe_hw_intf->hw_priv,
			&vfe_reset_type, sizeof(vfe_reset_type));
		break;
	}

	CAM_DBG(CAM_ISP, "Exit Successfully");
	return 0;''',
     '''		return vfe_hw_intf->hw_ops.reset(vfe_hw_intf->hw_priv,
			&vfe_reset_type, sizeof(vfe_reset_type));
	}

	return -ENODEV;'''),
    ('''"CTX stop failed(%d)", rc);
				return rc;''',
     '''"CTX stop failed(%d)", rc);
				goto out;'''),
    ('''"Failed RESET (%d)",
						hw_mgr_res->res_id);
					return rc;''',
     '''"Failed RESET (%d)",
						hw_mgr_res->res_id);
					goto out;'''),
    ('''"CTX start failed(%d)", rc);
				return rc;''',
     '''"CTX start failed(%d)", rc);
				goto out;'''),
    ('''			if (recovery_data->affected_core[i])
				cam_ife_mgr_reset_vfe_hw(ife_hw_mgr, i);''',
     '''			if (!recovery_data->affected_core[i])
				continue;

			rc = cam_ife_mgr_reset_vfe_hw(ife_hw_mgr, i);
			if (rc) {
				CAM_ERR(CAM_ISP, "VFE:%u reset failed rc=%d", i, rc);
				goto out;
			}'''),
    ('''	kfree(recovery_data);
	return rc;''',
     '''out:
	kfree(recovery_data);
	return rc;'''),
]
mgr = read(os.path.join(root, ife))
for old, new in changes:
    if mgr.count(old) != 1:
        raise SystemExit(f"{ife}: expected one recovery anchor: {old[:70]!r}")
edit(ife, changes)

# The manager owns one reference per successfully initialized split. A
# failed VFE has already unwound locally, and later nodes were not called.
isp_res = "cam_isp/isp_hw_mgr/cam_isp_hw_mgr.h"
changes = [
    (" * @hw_res:              hw layer resource array.",
     " * @needs_deinit:        per-split IFE cleanup owed by this resource\n"
     " * @hw_res:              hw layer resource array."),
    ("\tuint32_t                         is_dual_isp;\n",
     "\tuint32_t                         is_dual_isp;\n"
     "\tbool                             needs_deinit[CAM_ISP_HW_SPLIT_MAX];\n"),
]
header = read(os.path.join(root, isp_res))
for old, new in changes:
    if header.count(old) != 1 or new in header:
        raise SystemExit(f"{isp_res}: expected one resource anchor: {old!r}")
edit(isp_res, changes)

changes = [
    ("""			rc = hw_intf->hw_ops.init(hw_intf->hw_priv,
				isp_hw_res->hw_res[i],
				sizeof(struct cam_isp_resource_node));
			if (rc)
				goto err;""",
     """			rc = hw_intf->hw_ops.init(hw_intf->hw_priv,
				isp_hw_res->hw_res[i],
				sizeof(struct cam_isp_resource_node));
			/* CSID may configure its path before reset fails. */
			isp_hw_res->needs_deinit[i] = !rc ||
				hw_intf->hw_type == CAM_ISP_HW_TYPE_IFE_CSID;
			if (rc)
				goto err;"""),
    ("""		if (!isp_hw_res->hw_res[i])
			continue;
		hw_intf = isp_hw_res->hw_res[i]->hw_intf;
		if (hw_intf->hw_ops.deinit)""",
     """		if (!isp_hw_res->hw_res[i] || !isp_hw_res->needs_deinit[i])
			continue;
		isp_hw_res->needs_deinit[i] = false;
		hw_intf = isp_hw_res->hw_res[i]->hw_intf;
		if (hw_intf->hw_ops.deinit)"""),
    ("""Can not IFE BUS RD (%d)",
				 hw_mgr_res->res_id);
			return rc;""",
     """Can not IFE BUS RD (%d)",
				 hw_mgr_res->res_id);
			goto deinit;"""),
    ("""	if (!ctx->init_done) {
		CAM_WARN(CAM_ISP, "ctx is not in init state");
		return;
	}

""", ""),
    ("""deinit:
	ctx->init_done = true;
	cam_ife_hw_mgr_deinit_hw(ctx);""",
     """deinit:
	cam_ife_hw_mgr_deinit_hw(ctx);"""),
]
mgr = read(os.path.join(root, ife))
for old, new in changes:
    if mgr.count(old) != 1:
        raise SystemExit(f"{ife}: expected one unwind anchor: {old[:70]!r}")
edit(ife, changes)

# kstrtol() is __must_check; keep the behaviour (value untouched on error), add a log
resub("cam_sensor_module/cam_ois/cam_ois_mcu_stm32g.c", r"^(\t+)(kstrtol\([^;]*\));",
      r'\1if (\2)\n\1\tCAM_ERR(CAM_OIS, "gyro cal: bad number in efs data");', re.M)

# CAM_REQ_MGR_CACHE_OPS: 5.4 asked the ION buffer for ION_FLAG_CACHED through
# the dma_buf get_flags op. No DMA-BUF heap on 6.12 implements it (flags stay
# 0), which would turn every cache sync into a silent no-op. Sync always, as
# Qualcomm's own 6.12 camera-kernel does.
edit("cam_req_mgr/cam_mem_mgr.c", [("\tif (dmabuf_flag & ION_FLAG_CACHED) {\n\t\tswitch (cmd->mem_cache_ops) {",
     "\tif (1) { /* 6.12: see port612.py */\n\t\tswitch (cmd->mem_cache_ops) {")])

# CAM_REQ_MGR_CACHE_OPS on >= 6.1: INV invalidated nothing, CLEAN_INV invalidated before it cleaned
edit("cam_req_mgr/cam_mem_mgr.c", [('\trc = dma_buf_begin_cpu_access(tbl.bufq[idx].dma_buf,\n\t\t(cmd->mem_cache_ops == CAM_MEM_CLEAN_INV_CACHE) ?\n\t\tDMA_BIDIRECTIONAL : DMA_TO_DEVICE);\n\tif (rc) {\n\t\tCAM_ERR(CAM_MEM, "dma begin access failed rc=%d", rc);\n\t\tgoto end;\n\t}\n\n\trc = dma_buf_end_cpu_access(tbl.bufq[idx].dma_buf,\n\t\tcache_dir);\n\tif (rc) {\n\t\tCAM_ERR(CAM_MEM, "dma end access failed rc=%d", rc);\n\t\tgoto end;\n\t}\n',
     '\t/*\n\t * a52sxq 6.12: arm64 sync_for_device only cleans since 6.1 (5.4 also\n\t * invalidated for DMA_FROM_DEVICE), so begin(TO_DEVICE) +\n\t * end(FROM_DEVICE) invalidated nothing: the CPU read statistics and\n\t * images from stale lines. 5.4 hid it behind dma-coherent-hint-cached,\n\t * which 6.12 does not implement. Clean with a TO_DEVICE pair,\n\t * invalidate with a FROM_DEVICE pair, in that order.\n\t */\n\tif (cache_dir != DMA_FROM_DEVICE) {\n\t\trc = cam_mem_util_sync_dma_buf(tbl.bufq[idx].dma_buf,\n\t\t\tDMA_TO_DEVICE);\n\t\tif (rc)\n\t\t\tgoto end;\n\t}\n\tif (cache_dir != DMA_TO_DEVICE)\n\t\trc = cam_mem_util_sync_dma_buf(tbl.bufq[idx].dma_buf,\n\t\t\tDMA_FROM_DEVICE);\n'),
    ('int cam_mem_mgr_cache_ops(struct cam_mem_cache_ops_cmd *cmd)\n{',
     'static int cam_mem_util_sync_dma_buf(struct dma_buf *dmabuf,\n\tenum dma_data_direction dir)\n{\n\tint rc;\n\n\trc = dma_buf_begin_cpu_access(dmabuf, dir);\n\tif (rc) {\n\t\tCAM_ERR(CAM_MEM, "dma begin access failed rc=%d", rc);\n\t\treturn rc;\n\t}\n\n\trc = dma_buf_end_cpu_access(dmabuf, dir);\n\tif (rc)\n\t\tCAM_ERR(CAM_MEM, "dma end access failed rc=%d", rc);\n\n\treturn rc;\n}\n\nint cam_mem_mgr_cache_ops(struct cam_mem_cache_ops_cmd *cmd)\n{')])
# cam_smmu shared region: iommu_map_sg() returns a negative errno in a size_t
edit("cam_smmu/cam_smmu_api.c", [('\t\tif (size < 0) {\n\t\t\tCAM_ERR(CAM_SMMU, "IOMMU mapping failed");\n\t\t\trc = cam_smmu_free_iova(iova,\n\t\t\t\tsize, iommu_cb_set',
     '\t\t/* 6.12: ssize_t, a negative errno on failure (5.4: 0) */\n\t\tif ((ssize_t)size <= 0) {\n\t\t\tCAM_ERR(CAM_SMMU, "IOMMU mapping failed");\n\t\t\trc = cam_smmu_free_iova(iova,\n\t\t\t\t*len_ptr, iommu_cb_set')])

# GPIO request/free balance (2026-11-24, white cable oops after ~25 camera sessions): 6.12 gpiod_free() does
# module_put(gdev->owner) + gpio_device_put() even for a line that is not requested (5.4 only did it when the
# line really was freed). The driver frees its whole GPIO table at power-down although a request may have
# failed: gpio 523 (TLMM 11, CAM_VANA0 of the rear wide sensor = MCU_VANA of the OIS) is requested by both
# devices, the second request gets -EBUSY (cam_res_mgr reads "sharedgpios", the DT has "shared-gpios": not
# shared on 5.4 either), both free it -> every camera session leaked one pinctrl_yupik module reference and
# one gpio_device reference; at 0 every gpio_request returned -EPROBE_DEFER and the error path oopsed.
# Free only what this driver requested successfully.
A52_GPIO = r"""
/* a52sxq 6.12: free only GPIOs this driver requested successfully (see port612.py) */
#include <linux/moduleparam.h>
#define A52_GPIO_TRACK_MAX 96
int cam_a52_gpio_request_one(unsigned int gpio, unsigned long flags, const char *label);
void cam_a52_gpio_free(unsigned int gpio);
static DEFINE_MUTEX(a52_gpio_lock);
static unsigned int a52_gpio_req[A52_GPIO_TRACK_MAX];
static int a52_gpio_nreq;
static unsigned int a52_gpio_free_skipped;
module_param_named(a52_gpio_free_skipped, a52_gpio_free_skipped, uint, 0444);
module_param_named(a52_gpio_held, a52_gpio_nreq, int, 0444);

int cam_a52_gpio_request_one(unsigned int gpio, unsigned long flags, const char *label)
{
	int rc = gpio_request_one(gpio, flags, label);

	if (rc)
		return rc;
	mutex_lock(&a52_gpio_lock);
	if (a52_gpio_nreq < A52_GPIO_TRACK_MAX)
		a52_gpio_req[a52_gpio_nreq++] = gpio;
	else
		pr_warn_once("a52sxq-camera: gpio track table full, gpio %u stays requested\n", gpio);
	mutex_unlock(&a52_gpio_lock);
	return 0;
}

void cam_a52_gpio_free(unsigned int gpio)
{
	bool found = false;
	int i;

	mutex_lock(&a52_gpio_lock);
	for (i = 0; i < a52_gpio_nreq; i++) {
		if (a52_gpio_req[i] == gpio) {
			a52_gpio_req[i] = a52_gpio_req[--a52_gpio_nreq];
			found = true;
			break;
		}
	}
	if (!found)
		a52_gpio_free_skipped++;
	mutex_unlock(&a52_gpio_lock);
	if (found)
		(gpio_free)(gpio);	/* parenthesised: the edit below replaces the plain call text */
	else
		pr_info_once("a52sxq-camera: gpio %u not requested by the camera driver (request failed or freed twice): not freed\n", gpio);
}

"""
edit("cam_sensor_module/cam_res_mgr/cam_res_mgr.c", [
    ("int cam_res_mgr_gpio_request(struct device *dev, uint gpio,", A52_GPIO + "int cam_res_mgr_gpio_request(struct device *dev, uint gpio,"),
    ("\t\trc = gpio_request_one(gpio, flags, label);", "\t\trc = cam_a52_gpio_request_one(gpio, flags, label);"),
    ("\t\tgpio_free(gpio);", "\t\tcam_a52_gpio_free(gpio);")])
edit("cam_utils/cam_soc_util.c", [
    ("\t\t\trc = gpio_request_one(gpio_tbl[i].gpio,", "\t\t\textern int cam_a52_gpio_request_one(unsigned int gpio, unsigned long flags, const char *label);\n\t\t\trc = cam_a52_gpio_request_one(gpio_tbl[i].gpio,"),
    ("\t\tgpio_free_array(gpio_tbl, size);", "\t\textern void cam_a52_gpio_free(unsigned int gpio);\n\t\tfor (i = size - 1; i >= 0; i--)\n\t\t\tcam_a52_gpio_free(gpio_tbl[i].gpio);")])

open(os.path.join(root, "camera_main.c"), "a").write(
    "\nMODULE_IMPORT_NS(DMA_BUF);\n")
print("\n".join(log))

# Keep SM5714 errors visible through camera commands and rear_flash sysfs.
def flash_edit(rel, pairs):
    path = os.path.join(root, 'cam_sensor_module', rel)
    text = read(path)
    for old, new in pairs:
        if text.count(old) != 1:
            raise SystemExit(f"{path}: expected one flash anchor {old!r}")
        text = text.replace(old, new)
    with open(path, 'w') as stream:
        stream.write(text)


flash_edit('cam_flash/cam_flash_core.c', [
    ('if (is_off_needed)\n\t\tcam_flash_off(fctrl);',
     'if (is_off_needed)\n\t\trc = cam_flash_off(fctrl);'),
    ('#elif defined(CONFIG_LEDS_SM5714)\nint cam_flash_off(struct cam_flash_ctrl *flash_ctrl)\n{',
     '#elif defined(CONFIG_LEDS_SM5714)\nint cam_flash_off(struct cam_flash_ctrl *flash_ctrl)\n{\n\tint rc;\n'),
    ('\tsm5714_fled_mode_ctrl(SM5714_FLED_MODE_OFF, 0);',
     '\trc = sm5714_fled_mode_ctrl(SM5714_FLED_MODE_OFF, 0);\n\tif (rc < 0)\n\t\treturn rc;'),
    ('"Flash off failed: %d", rc);\n\t\t\t\t\tcontinue;',
     '"Flash off failed: %d", rc);\n\t\t\t\t\tgoto nrt_del_req;'),
    ('\n\n// Re-Set the PMIC voltage 5V -> 9V\n#if defined(CONFIG_LEDS_SM5714)\n\tsm5714_fled_mode_ctrl(',
     '\n\tint close_rc = 0;\n\n#if defined(CONFIG_LEDS_SM5714)\n\tclose_rc = sm5714_fled_mode_ctrl('),
    ('\treturn rc;\n}\n\nvoid cam_flash_shutdown',
     '\treturn close_rc ? close_rc : rc;\n}\n\nvoid cam_flash_shutdown')])
flash_edit('cam_flash/cam_flash_dev.c', [
    ('if (cam_flash_release_dev(fctrl))\n\t\t\tCAM_WARN(CAM_FLASH,\n'
     '\t\t\t\t"Failed in destroying the device Handle");',
     'rc = cam_flash_release_dev(fctrl);\n\t\tif (rc)\n'
     '\t\t\tCAM_WARN(CAM_FLASH, "Flash release failed: %d", rc);'),
    ('\t\tcam_flash_off(fctrl);',
     '\t\trc = cam_flash_off(fctrl);\n\t\tif (rc)\n\t\t\tgoto release_mutex;')])
flash_edit('cam_sensor_utils/cam_sysfs_init.c', [
    ('\tsm5714_store(buf);',
     '\tssize_t ret = sm5714_store(buf);\n\n\tif (ret < 0)\n\t\treturn ret;')])

flash_edit('cam_flash/cam_flash_dev.h', [
    (' * @last_flush_req',
     ' * @off_pending         : failed PMIC OFF survives frame and handle teardown\n * @last_flush_req'),
    ('int32_t                             apply_streamoff;',
     'int32_t                             apply_streamoff;\n\tbool                                off_pending;')])

flash_edit('cam_flash/cam_flash_core.c', [
    ('if (is_off_needed)\n\t\trc = cam_flash_off(fctrl);',
     'if (is_off_needed || (type == FLUSH_ALL && fctrl->off_pending))\n\t\trc = cam_flash_off(fctrl);'),
    ('rc = sm5714_fled_mode_ctrl(SM5714_FLED_MODE_OFF, 0);',
     'rc = sm5714_fled_mode_ctrl(SM5714_FLED_MODE_OFF, 0);\n\tflash_ctrl->off_pending = rc < 0;'),
    ('close_rc = sm5714_fled_mode_ctrl(SM5714_FLED_MODE_CLOSE_FLASH, 0);',
     'close_rc = sm5714_fled_mode_ctrl(SM5714_FLED_MODE_CLOSE_FLASH, 0);\n\tfctrl->off_pending = close_rc < 0;'),
    ('if (fctrl->bridge_intf.device_hdl != 1) {',
     'if (fctrl->bridge_intf.device_hdl != -1) {'),
    ('if (fctrl->flash_state == CAM_FLASH_STATE_INIT)\n\t\treturn;',
     'if (fctrl->flash_state == CAM_FLASH_STATE_INIT && !fctrl->off_pending)\n\t\treturn;'),
    ('\t\tfctrl->func_tbl.flush_req(fctrl, FLUSH_ALL, 0);\n\t\trc = cam_flash_off(fctrl);',
     '\t\trc = fctrl->func_tbl.flush_req(fctrl, FLUSH_ALL, 0);\n\t\tif (rc)\n\t\t\tCAM_ERR(CAM_FLASH, "Shutdown flush failed: %d", rc);\n\t\trc = cam_flash_off(fctrl);')])

flash_edit('cam_flash/cam_flash_dev.c', [
    ('case CAM_RELEASE_DEV: {',
     'case CAM_RELEASE_DEV: {\n\t\tint flush_rc = 0;\n'),
    ('\t\t\tfctrl->func_tbl.flush_req(fctrl, FLUSH_ALL, 0);\n\n\t\trc = cam_flash_release_dev(fctrl);',
     '\t\t\tflush_rc = fctrl->func_tbl.flush_req(fctrl, FLUSH_ALL, 0);\n\n\t\trc = cam_flash_release_dev(fctrl);'),
    ('CAM_WARN(CAM_FLASH, "Flash release failed: %d", rc);',
     'CAM_WARN(CAM_FLASH, "Flash release failed: %d", rc);\n\t\tif (!rc)\n\t\t\trc = flush_rc;'),
    ('\t\tfctrl->func_tbl.flush_req(fctrl, FLUSH_ALL, 0);\n\t\tfctrl->last_flush_req = 0;',
     '\t\tflush_rc = fctrl->func_tbl.flush_req(fctrl, FLUSH_ALL, 0);\n\t\tfctrl->last_flush_req = 0;'),
    ('case CAM_STOP_DEV: {',
     'case CAM_STOP_DEV: {\n\t\tint flush_rc;\n'),
    ('\t\trc = cam_flash_off(fctrl);\n\t\tif (rc)',
     '\t\trc = cam_flash_off(fctrl);\n\t\tif (!rc)\n\t\t\trc = flush_rc;\n\t\tif (rc)')])
