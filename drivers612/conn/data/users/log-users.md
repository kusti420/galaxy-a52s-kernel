# K-DATA firmware observations, 20 December, 11:07 Tallinn

Saved captures only. In each ~/agents/phonelogs/<device>/<save> pair I used gsm.version.baseband and ro.boot.bootloader from getprop.txt with that save's dmesg.txt. Counts below are files, not users or independent boots. Repeated saves share boot timestamps. The rolling archive can prune old saves.

| Source through last observed save | Bootloader | Observed CP version | Saves with CP | IPA initialization + DFC QMAP init + WDA DL Marker enabled |
|---|---|---|---:|---:|
| broken through 20261220-110125-2291430 | A528BXXU5FWK4 | A528BXXU5FWK4 | 10 | 8 |
| d6a3t through 20261220-110027-2241849 | A528BXXSAGYA2 | A528BXXSAGYA1 | 10 | 8 |
| saved daily through 20261219-211903 | A528BXXU5FWK4 | A528BXXU5FWK4 | 2 | 2 |

Examples under phonelogs/*/ with the corresponding getprop.txt alongside each log:

* 20261220-102544-718373/dmesg.txt lines 5372, 5376, 9847–9848. IPA LL registration rc -6, IPA init success at 6.569748 s, DFC QMAP init at 49.669302 s and WDA connected with DL marker enabled at 49.670446 s.
* 20261220-103548-1167388/dmesg.txt lines 5348, 5353, 9308–9309. Same four messages, with IPA init success at 6.570457 s, QMAP init at 14.927700 s and WDA connected at 14.928326 s.

Neither bootloader nor ROM incremental identifies the CP reliably. The donor incremental was S948BXXS4BZIG in both examples. The bit A bootloader and CP revisions differ. White is excluded from One UI evidence. One white save with bootloader A528BXXS2DWB5 reported CP A528BXXU5FWK4, so it cannot establish bit 2 modem coverage. Nine daily-*/firmware.txt files under ~/agents/claude-handoff also reported A528BXXU5FWK4 twice per property. Repeated CP strings do not establish two populated slots.

## What the markers prove

The 18 positive files reduce to 12 distinct device plus QMAP uptime pairs (5 broken, 5 d6a3t, 2 daily). All 18 also contain the separate IPA LL registration error rc -6. Overall IPA initialization does not demonstrate that low-latency registration worked. No stall attribution follows from that error. Four other paired One UI saves lack the init sequence.

Reading fix/net231-combined@3d554288 under drivers612/conn/data/src/datarmnet/core, wda_qmi.c logs the WDA connection after a successful powersave configuration response. DL Marker enabled reports the driver's requested configuration. dfc_qmap.c:560 logs QMAP initialization before testing ps_ext. One path sets dfc_config_acked locally and the other sends configuration. The message cannot distinguish those paths or establish a wire ACK. No DFC Service connection marker in the paired dmesg files. The two d6a3t logcats mentioning dfc_qmi_tc recorded shell command text, not actual queue events.

This is positive startup evidence for BXX bit 5 and A only. No CP-linked BXX 6/B, BZT or NKS 2 comparison established. Searching 36 tester ZIPs for baseband and bootloader properties in .txt, .log and .prop entries under 50 MB found no additional pairing. Other formats, nested archives and larger entries were not covered. No negotiated DFC capability values, traffic grants, suspend exit ACKs, lost replies, repeated recovery timing, or binary identity of the combined2 candidate can be inferred from these markers.
