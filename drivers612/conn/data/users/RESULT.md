# Combined2 mobile data across A52s variants

**Host review only. Hold release.** The Q6 cold-init error path can panic. See KDATA-Q6. The test accounted for real firmware differences without treating any bootloader bit as a modem capability.

| Axis | Status | Basis |
|---|---|---|
| Firmware bit | proven | Job 5281 inspected BXX 2 (below BXX install floor, comparison only), 5, A and B. All four CP modem sets and all four BL yupik_ipa_fws sets differ. Each CP has 28 components and each IPA set has six. See images.txt. |
| Firmware bit | not covered | No bit 6 image. CP and BL differ even in the A archive (GYA1 vs GYA2). Bits 5 and A have startup evidence only. No CP-linked packet delivery test on combined2. |
| Region | not covered | BXX available. No BZT or NKS modem/IPA payloads available. NKS bit 2 is not represented by BXX bit 2. |
| CSC and carrier | reasoned from code | No CSC, carrier, bootloader or baseband string selects the nine changed source files' behavior. Existing runtime WDA, DFC and QMAP flags and client selection remain. No guarantee of IMS, carrier provisioning or roaming. |
| SIM | not covered | Empty tray startup on broken. Single, dual, slot 2 alone, SIM plus microSD, eSIM absent and SIM switch need provisioned traffic. QMI instances and bearer multiplexers are not physical SIM slots. |
| Kernel | proven | .81 SUSFS combined2 3d554288, SHA256 2ad2147c3d30f1a74b3116e50c59a0e0f5eb8ea77761b2b7e3b2d5a39dedd140. Eight data modules loaded on broken per lead. .97 plain and SUSFS built with same network patches and matched .81 held guest in j5204/5205. |
| Kernel | not covered | No .81 plain combined2 hardware result. 5.4 uses separate drivers, never install 6.12 modules there. No .97 hardware test. Full teardown and six WLAN insertions missing in QEMU. |
| Install | reasoned from code | Signed .230 and combined2 leave APNHLOS and modem intact. No ROM dependency added. Clean and upgrade can retain different modem files. Custom packages need matching Image, DT, vendor ramdisk and ABI. Never mix .81 and .97 modules. |
| Root | reasoned from code | PM, stats and WDA paths run in kernel work and callbacks without a root app. Root is needed for lab capture. Unrooted and other custom kernel states untested. |
| Locked storage | reasoned from code | Firmware lookup uses vendor and read-only mounts independent of credential storage. No before-unlock data call or encrypted recovery install tested. |
| Use | not covered | Hotspot standby, VPN, private DNS, ad blocking both ways, flight mode and AP roaming under cellular traffic need physical comparison. No blanket release clearance. WLAN owner reports an additional vote handling change in 608e11cf outside this package. |

## Driver contract

Read alongside rom-users.md, log-users.md, ll-review.md, ipa-users.md and dfc-users.md. Job 5273 examined CP alone. The empty IPA list there was expected. Job 5277 failed to parse the script and 5279 rejected the generic IPA name. The driver DT in drivers612/conn/data/a52sxq-ipa.dtsi explicitly names yupik_ipa_fws. Job 5281 read both BL and CP. Each set digest covers ordered FAT names and binary SHA256 values. Different bytes do not prove a protocol difference. The signed ZIP retains these partitions. Installed WPSS may instead come from vendor revision overrides.

Run fair-run 1 1 bash audit.sh against the retained .81 compile trees. The driver code of 265acd66 and 3d554288 matches, only test-notifier.py differs. Across 372 C and header files from 5b11de3a to 265acd66 only the nine reviewed files in reviewed.tsv changed. 372 injected one-file changes rejected, zero missed or control failures. The gate pins reviewed differences, not files that change identically on both sides. No QMAP packet definition, QMI descriptor, version constant, timeout or negotiated capability change. The new WDA state distinguishes an unconfirmed entry after a successful send. It requires a real exit response before refreshing, including after a service restart. Job 5007 exercised lost replies and 239 assertions, with 16 failures on the stuck control. QMAP v3 still relies on send and does not prove receipt. All 18 paired startup captures that reached WDA also showed the missing IPA LL data pipe. That pipe is absent on 4.11, distinct from LL control. No SIM traffic inference.

## Bit A lab gate

Do not install .230 combined2 onto the current .223 d6a3t based on the bit alone. Lead must verify compatible baseline boot, vendor_boot and DTBO, preserve its own modem and APNHLOS, check firmware mounts, recovery and rollback, and approve a matched candidate. Capture bootloader, actual baseband, module identities and kernel on both sides. Require an initial successful IPA handshake and WDA connection without fresh faults. Then use ~/agents/kdata231/sim/paired.py session DAILYPHONE NEW_PREFIX ACTIVE_RMNET under a lab lease per sim/README.md. Use a provisioned SIM on the default route, record independent stall bounds, repeat the same workload and hotspot client on the same handset and run paired.py review. Repeat with the other SIM configurations and use modes. Missing logs, no SIM or no stall are inconclusive. No device action in this review.

## Q6 INIT and warm powerup follow-up, review only

The following changes are absent from combined2 and the .97 packages. Keep release on hold. The previous network tests began after a working handshake or checked driver registration alone. They skipped both the INIT reply and the clock balance over several modem lifetimes.

| Axis | Status | Basis |
|---|---|---|
| Kernel | proven | .81 SUSFS j5299 5b70a6dd and j5318 a2ebb797 built 13, shipped subset eight, 1115 imports matched, 544 shipped exports unchanged. All 13 altered CRCs rejected. j5319 replayed 24 patches and the host suite. No device proof. |
| Kernel | not covered | No new plain, .97, QEMU or device result here. 5.4 has a separate source path, unchanged. |
| Firmware bit and region | reasoned from code | 0030 keeps the same QMI 0x21 descriptors, timeout and APQ bypass. Missing result previously decoded as zero. Submitted INIT may already have taken effect, so duplicate announcements cannot safely replay it. Unsent failures can retry on rediscovery. A new service init after full SSR rearms. 0031 tracks the loaded-uC warm vote independently of the first successful handshake. |
| Firmware bit and region | not covered | No physical failure/recovery for any BXX 5/6/A/B, BZT or NKS. A service-only restart, rejection or lost reply can leave data unavailable until full SSR, with a vote held until shutdown. Optional pending/CMPLT interpretation still needs peer evidence. No forced restart. |
| CSC and carrier, SIM | reasoned from code | No country, APN, carrier, subscription count or tray selector in these paths. No changes to IMS or SIM provisioning. |
| Install, root and locked storage | reasoned from code | Probe and MPSS notifications precede user storage and have no root app or ROM dependency. Clean, update and custom installs still require a matching kernel and module set. |
| Use and SIM | not covered | No data restoration proof on any SIM layout, hotspot, VPN, private DNS, filtering, flight mode or roaming. Requires matched candidate and provisioned SIM. |

Run bash users/q6-sweep.sh from the data tree under fair-run 1 1. Three .81 controls each failed 23/66 scenarios (14 BUG and nine false ready including SSR-disabled configurations), candidate 0/66. Tests extract the worker, sender, result handling and generation reset with mocked transport and peer. Reinitialization simulates the next generation, not a modem reboot. Job 5328 could not compile the earlier platform registration API. Job 5332 included both APIs. For 5b11de3a, 265acd66, b55a1182 and 5b70a6dd each 8/12 warm sequences failed proxy balance, a2ebb797 0/12. The two late callbacks still published readiness on a2ebb797. Tracked separately as KDATA-LATE.

After a lead-installed matched build on broken with a provisioned SIM, retain a complete dmesg.txt and getprop.txt from one boot spanning a natural MPSS restart. Run python3 users/q6log.py --restart SAVE_DIR and the paired traffic session above using PHONE1. Require independent recovery of the data path. Rejection, missing markers, no restart or absent traffic cannot clear release. Job 5332 passed 26 synthetic log cases. The archive scan found 18 startup sequences among 24 saves, zero complete restart sequences. The response log precedes validation.

## Combined3 lab freeze

Hold release. Driver source 95ce460f, tests 4441ac05, WLAN 608e11cf. The .81 pair uses the platform-0008 downbuild, not the older net-hal ICNSS. No WLAN recovery proposal or new exports. Job 5435 replays 28 patches and the data suite. Job 5396 checks the compiled modules, including negative import tests. Source results are host-only.

* KDATA-LATE. The handshake could publish readiness after shutdown. Shutdown and publication now serialize, and stats replies must belong to the same generation. 8/18 violations at a2ebb797, 3/18 at 16dd05fb, 0/18 at the freeze.
* KDATA-PROBE. Warm probe failure could leave a registered but unbound driver. Shutdown unregisters by ownership. 1/4 at 16dd05fb to 0/4.
* KDATA-IND. Registration and arrival could both indicate, use another client's address or ignore errors. Claim completion once per registration and report failure. 7/14 at 16dd05fb to 0/14. An already claimed transmission cannot be recalled. No automatic retry or proof of delivery. The log classifier previously accepted the failed indication as success in case 23. Now 27/27 marker controls pass.
* KDATA-DEL remains in this freeze. Deferred EXIT can erase a replacement server before connect. 10/16 deterministic host schedules failed at 4441ac05. The next revision is separate.

| Axis | Status | Basis |
|---|---|---|
| Firmware bit and region | not covered | BXX sample inventory above only. No CP or IPA firmware swap. No BZT, NKS or bit 6 confirmation. No inference from bootloader bit. |
| CSC and carrier | reasoned from code | No country or carrier switch added. Same modem descriptors and existing runtime negotiation. |
| SIM | not covered | Single and dual SIM, switch, real data, roaming, hotspot standby and natural MPSS restart need a provisioned phone. Use the paired script and restart capture above. |
| Kernel | proven | .81 shipped and .97 r7 lab, each plain and SUSFS, checked against their own Image and module imports. See ~/agents/kdata231/combined3/SHA256SUMS and audit/*.tsv. |
| Kernel | not covered | Six WLAN refusals on virtual hardware. No module removal, plain KernelSU runtime resolution, .81 or .97 device behavior, or 5.4 compatibility claim. |
| Install | reasoned from code | The ten replacements stay with their matching base. Radio firmware and data partitions unchanged. Both clean and update may retain other firmware. |
| Root | reasoned from code | Driver callbacks do not require a root app. Capturing full logs may require root. |
| Locked storage | not covered | No credential storage use added. Locked boot and recovery installation untested. |

## KDATA-DEL after combined3

Driver be1c4e90 (0036), separate from all combined3 ZIPs. The old exit work could clear an address published by a later NEW before the queued arrival ran. QMI discovery callbacks are ordered. Apply withdrawal inline, match both node and port, and snapshot the request destination. Guard connect against a missing socket during reset. Claim INIT only for a connected generation. Non-INIT traffic with a live peer retains its shutdown path. A request already handed to transport cannot be withdrawn. No automatic replay after ambiguous submission.

The .81 vendor qmi_interface.c lines 49–96, 460–476, 742–752 and 819–832 cover dispatch, resetting the socket before DEL, release and internal send locking. Do not acquire ipa3_qmi_lock in discovery callbacks because release drains the callbacks with that mutex held. The receive lock is released before DEL. The socket lock precedes ipa3_ind_lock for connect. Neither lifecycle nor socket lock is retained for a QMI reply.

Run bash users/peer-sweep.sh under fair-run. Shipped, combined2 and combined3 each failed 12/18 connection controls, including NULL socket and stopped admission. Another 5/7 send cases failed at 4441ac05, including replacement during setup and mutation during submit. Candidate 0/25. Counts refer to deterministic schedules, not field incidents. Job 5474 built 13 modules, checked 1115 imports, 544 shipped exports unchanged, 13/13 bad CRCs rejected. No phone result.

| Axis | Status | Basis |
|---|---|---|
| Firmware bit and region | reasoned from code | Only host QRTR dispatch and address handling change. No bit, region or modem format test. BXX 5/6/A/B, BZT and NKS radio behavior untested. |
| CSC and carrier | reasoned from code | No APN, IMS, roaming, RAT or carrier selection change. No extra assumption about node or port numbers. |
| SIM | not covered | Empty, slot 1 or 2, dual, eSIM absent and SIM plus microSD require natural restart and live traffic. Use the Q6 paired capture above. |
| Kernel | proven | .81 SUSFS host build only. |
| Kernel | proven | Job 5483 checked .81 plain ABI parity. Jobs 5484 and 5486 built .97 plain and SUSFS, 882/882 import CRCs each. See ~/agents/kdata231/peer97/data/verify.log. These checks do not exercise hardware. |
| Kernel | not covered | Separate 5.4 driver unchanged. No ROM dependency. |
| Install | reasoned from code | No changes to clean/update paths, custom ZIP handling or stored settings. |
| Root and locked storage | reasoned from code | Kernel callbacks use neither user storage nor root apps. |
| Use | not covered | No hotspot, VPN, private DNS, ad blocking, flight mode or AP roaming comparison. Hold release. |

## KDATA-PAIR and Q6 capture evidence

The old standalone review accepted the complete_dir fixture even with the hotspot active and an unbound stream. The paired capture now verifies both boot records, the endpoint times, the kernel release and the AP state. Run python3 -B test.py in users/paired. Ten malformed or mixed SIM fixtures must be rejected. Reboot remains a separate finding. The script is copied to ~/agents/kdata231/sim/paired.py. The same coverage limits as KDATA-DEL apply. No device use.

The saved-log gate previously missed a failed Q6 connect even after a complete cycle in case 24. Job 5492 passed 31 synthetic cases. Across 24 paired files on broken, d6a3t and archived owner captures, 20 complete startup marker sequences, 4 incomplete, no failure marker and no complete restart. These are files, not necessarily different boots. A connection error is a finding even when a later attempt succeeds.
