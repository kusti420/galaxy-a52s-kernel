# Read-only paired .230 and candidate capture

Use the same leased broken (PHONE1) or d6a3t (DAILYPHONE) on both sides. No white or daily. Use the same data SIM, default cellular route, location, workload, active rmnet_dataN and hotspot client. Confirm pre-authorized ADB and root without prompts. Keep the lead's install receipt for each kernel and module set. uname alone cannot identify the candidate. Run from this directory once per build with a unique prefix under ~/agents. Lease for at least 12 minutes and release after replug. This tool changes no phone settings and never accesses tracefs.

    hub lease broken 15 "paired SIM and AP endpoints"
    S=PHONE1
    P=$HOME/agents/kdata231/sim/base230
    V=rmnet_data0
    python3 -B paired.py session "$S" "$P" "$V"
    hub release broken

After release, if an independently timed stall occurred, supply its start and end in boot seconds for offline review.

    python3 -B paired.py review "$P/sim" "$V" "$START" "$END"

The session creates P/sim and P/ap. Follow the prompts between phases. Restore the original hotspot state even on interruption. A successful standby observation still returns 2 pending SIM review.

Replace V with the observed active interface. During sim, reproduce a sustained cellular transfer with the hotspot off. Independently mark the stall start and end in phone boot seconds (for example via an existing application uptime log). Sample timestamps are boot seconds in the samples file. 120 samples take about 85 seconds. Run review only for a timed stall within those samples. Without one, report no reproduction. Inspect sim-before and sim-after for consistent boot ID and build. A mixed bearer, missing qdisc, gap over one second or missing completion is incomplete. A queue finding cannot establish DFC, radio or modem cause. No synthetic traffic is generated.

Before hotspot, operator verifies active AP with client traffic, then turns the screen off. Unplug on cue for 90–140 seconds and reconnect the same port. Verify client traffic again afterward. Script reports only endpoint AP IPv4, boot continuity, suspend counts, wake sources and IPA votes. USB disappearance cannot distinguish physical unplug from USB reset. No continuous AP, screen, physical detachment or vote balance proof. Debugfs unavailable means incomplete diagnostics. Repeat after lead installs the candidate with a new prefix. Compare both raw endpoints and counts with the control. Never infer a fix from a clean sample.

Exit 0 endpoint observation only, 1 finding, 2 incomplete including SIM capture awaiting independent review. Offline fixtures use python3 -B test.py. Derived from c0e26911 hotspot probe and freeze parser, with read-only sampling and strict lab allowlist.

## Endpoint wake evidence

The session uses the hotspot parser from fix/kdata231-review@54150e55. A failed or missing suspend reports each active debugfs source by name and active_since in milliseconds for both cable observations. usb_notify may be active by design when plugged in. Neither endpoint identifies a blocker during unplugged standby. Missing or invalid debugfs data is unavailable. The raw wake header contains the total and active row counts, followed by one line per active source. A count mismatch invalidates the capture.

Host verification with python3 -B test.py reproduced missing IPA APPS on the older parser. The updated suite exercises spaced names, inactive rows, malformed inputs, failed suspend and 44 valid inventories with 88 altered active counts. No physical standby or cellular stall was exercised.

## Stream continuity
Each endpoint now records uptime. SIM samples are bracketed by the boot ID read from the same shell as the stream. Live and offline checks require matching boot, kernel and build, AP off at both SIM endpoints and all samples within the endpoint uptime interval. A legacy sample file without BOOT records is incomplete. Keep the original file and collect a new run for attribution. A matching boot ID does not establish a matching SIM or operator. The timestamp window cannot rule out a hotspot toggle between samples.

The capture must end in a CAPTURED rmnet_dataN footer written by the host after shell success. Older captures without this binding are incomplete. Use the same interface for review. Each sample must fit entirely inside the stall. Missing root queues, another bearer with queued packets, or packet counters outside the endpoint range prevent attribution. The AP stage requires matching build and release, device uptime spanning the USB absence, and complete active-client and wake inventories. A recorded failure remains visible alongside incomplete diagnostics.

PRE and POST retain the administrative UP flag and qdisc type around every sample. Linux can omit built-in qdiscs from a dump. A missing root is acceptable only on a competing interface that stays down with noop or noqueue and unchanged counters throughout. The selected VND and IPA require UP and a matching root.
