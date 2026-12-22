# IPA LL callback −6 on A52sxq

Expected absence of a dedicated low-latency data pipe on IPA 4.11. The callback failure alone does not establish a regression. The separate low-latency control pair exists. Normal traffic retains the ordinary transmit path. Enabling the data flag on this map would fail initialization.

## Saved evidence

Of 24 ~/agents/phonelogs/*/*/dmesg.txt captures through 20261220-110125-2291430, 18 each have one occurrence of every marker below. Eight are broken bit 5, eight d6a3t bit A and two previously saved daily bit 5. Overlap reduces this to 12 distinct device and QMAP timestamp pairs (../log-users.md). Six files including two white captures have none of the five markers and provide no control.

- low lat data pipes are not supported
- Registering IPA LL callback failed with rc -6
- IPA driver initialization was successful
- DFC QMAP init
- Connection established with the WDA Service, DL Marker enabled

In */20261220-103548-1167388/dmesg.txt lines 5347–48 show unsupported then −6 at 6.569808 and 6.569811 s. Line 5353 shows IPA success at 6.570457 s. Lines 9308–09 show QMAP and WDA at 14.927700 and 14.928326 s. Compare broken */20261220-102544-718373/dmesg.txt lines 5372, 5376, 9847–48. No “priority bit set” or “Invalid physical device” in the 24 files. Initialization cannot prove DFC grant ACK, packet delivery, latency or stall causation.

## Hardware and routing

Both .230 prebuilt ZIPs under ~/agents/claude-handoff/oneui9-205-private/target/a52sxq/patches/kernel_selector/prebuilt/6.12{,-susfs}/ have one FDT in kernel/vendor_boot.dtb. Decoded qcom,ipa-hw-ver is 0x14 (20), qcom,rmnet-ctl-enable present, qcom,rmnet-ll-enable absent including a string check of kernel/dtbo.raw. DTB SHA256 plain f32607117b2a420ff1d19e96f13d2901eee969ba84415991cf928f9edf4f96ba and SUSFS 7e0f9e7ea5dd743d2058c7529eed0a50c2cea905388f3bb148a8df1bf7fa2f5d. Live trees for the saved boots were not inspected.

.81 references below are relative to ~/agents/worktrees/kdata231-review/drivers612/conn/data/src at b55a1182.

- dataipa/drivers/platform/msm/ipa/ipa_v3/ipa.c lines 10921, 11218, 9889 default the flag off, read the DT boolean on non-APQ and copy it. Line 10458 gates initialization. rmnet_ll_ipa.c lines 237–250 require mapped IPA_CLIENT_APPS_WAN_LOW_LAT_DATA_PROD and CONS or return -EINVAL. ipa_utils.c lines 4062 and 4159 on 4.11 map the LOW_LAT control pair used by rmnet_ctl_ipa.c line 91. The additional LOW_LAT_DATA pair appears on e.g. 5.1 lines 4887 and 5031.
- rmnet_ll_ipa.c lines 281–310 explicitly log unsupported and return -ENXIO for disabled data pipes. Missing contexts (-EAGAIN) and duplicate registration (-EEXIST) are different failures. Classify only the paired unsupported and −6 messages with successful IPA initialization on this known map as expected.
- datarmnet/core/rmnet_ll_ipa.c lines 138–155 record RMNET_LL_PIPE_FAILED_ENXIO. rmnet_vnd.c lines 116–121 force low_latency false on registration failure. rmnet_handlers.c lines 484–491 send ordinary egress via dev_queue_xmit. rmnet_map_data.c lines 1514 and 1646–47 do likewise for default aggregates. Lines 526–532 retain the Q6 APS LLB priority bit in applicable V5 headers. QoS equivalence across traffic classes is unverified.

Samsung 5.4 ~/git/kernel_a52sxq_bone@93b49d0cc arch/arm64/boot/dts/vendor/qcom/yupik.dtsi line 5272 identifies 20 as IPA 4.11 with control enabled and no LL data flag. techpack/dataipa/drivers/platform/msm/ipa/ipa_v3/ipa.c line 8529 reads control enable and ipa_utils.c lines 3301 and 3404 map that pair. No separate rmnet_ll source. techpack/datarmnet/core/rmnet_vnd.c line 89 invokes rmnet_egress_handler(skb) and rmnet_handlers.c line 479 uses dev_queue_xmit.
