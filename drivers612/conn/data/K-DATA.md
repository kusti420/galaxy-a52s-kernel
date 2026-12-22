# A52sxq .81 mobile data checks

Candidate for review only. The .230 selector source for these files matches
5b11de3a. Apply patches 0008–0011 under src/dataipa and 0012–0014 under
src/datarmnet in order on that base if reproducing outside Git. The resulting
seven source files must match the checkout byte for byte.

## Host regression

Run from drivers612/conn/data, inside a single reserved host job.

    set -e
    for test in test-notifier.py test-tether.py test-tether-cache.py test-wwan-cleanup.py test-wwan-ingress.py; do
        python3 -B "$test"
    done
    python3 -B test-watch.py "$(git rev-parse --show-toplevel)"
    python3 -B pm-replay/run.py
    python3 -B freeze/test_freeze.py
    python3 -B hotspot/test.py

The callback tests inject ordering, counters and transport results. They
cannot prove what a modem did or that a user experienced these paths.

## Freeze capture

Use a leased lab phone with a real data SIM on cellular and an independently
timed failing request. Use the same activity, SIM and location on .230 and
the candidate. Record the active rmnet_data interface and the stall's start
and end in boot seconds from /proc/uptime. Start before the fault. The first
argument is the lab serial. The second is the number of samples (3–300).

    bash freeze/lab.sh "$SERIAL" 120 > "$CAPTURE"
    python3 -B freeze/classify.py "$CAPTURE" "$VND" "$START" "$END"

Use a fresh private capture file. Allow at least 150 seconds on the lease for
120 samples. The script uses a separate tracefs instance when available.
No packet bytes, addresses or per-packet tracing. S and E bound each sample.
D gives RX and TX packets, RX errors and drops, TX errors and drops. Q gives
qdisc backlog in packets, kind and handle. F gives individual DFC stop/wake
edges on the boot clock. N gives the expected event count per CPU. Never use
a partial capture. A missing trace precludes DFC attribution.

* DFC_DISABLE_WITH_BACKLOG localizes persistent queued TX to a matching mq
  child after a DFC stop with no recorded enable. A wake-all path bypasses
  this trace and the modem can request the stop. This is correlation.
* KERNEL_IPA_TX_BACKLOG means the virtual interface advanced, IPA submissions
  did not, and packets remained queued there. Check local drops separately.
* POST_IPA_SUBMIT_RADIO_POSSIBLE requires continuing TX on both interfaces
  across thirds of the stall, no RX, no backlog and no conflicting stop.
  IPA counts accepted submissions before completion. Check completion,
  modem and network evidence next. Never label this a proven modem fault.
* IPA_RX_WITHOUT_VND_RX warrants checking demultiplexing and other traffic.
  Other active bearers, sparse traffic or absent queues prevent attribution.

Exit 4 flags local errors or queue evidence. Exit 2 means unresolved or
downstream possible. Exit 1 rejects incomplete data. No result certifies
service quality. Require repeat observations after recovery.

## Hotspot standby

Use an already authorized root shell and a leased lab phone with hotspot
active on swlan0. Verify a client can pass traffic, turn the screen off and
leave at least five minutes on the lease. Use a fresh directory per run.

    python3 -B hotspot/probe.py "$SERIAL" "$NEW_DIRECTORY" 90

Unplug when prompted. Keep the screen off, then reconnect to the same port
after 90 seconds. Check client traffic again. Repeat on each build. Exit 1
flags reboot, lost AP address or suspend failure. Exit 2 is incomplete,
including unavailable debugfs or no successful suspend. Exit 0 observes
two endpoints and a suspend increment only. USB absence cannot establish
continuous AP service. Compare the IPA client table and wake sources under
matched conditions. Endpoint changes alone cannot prove leaked votes.
The probe does not mount debugfs or alter power or radio settings.

### Lab-only QMAP evidence

Use a leased One UI lab phone on the candidate with a working data SIM,
cellular selected and tracefs instance access. Run from this directory and
use a fresh file for each successful control and timed stall.

    bash freeze/lab.sh PHONE1 120 query > "$CAPTURE" &&
        python3 -B freeze/query.py "$CAPTURE"

Use classify.py with independent stall timestamps as above. The query
summary is across all muxes. Confirm ID echo and the affected mux on the
control. An accepted submission is local. OPEN_IN_CAPTURE only means no
matching reply in this window. It cannot prove a modem fault or exclude
an intervening unsolicited grant. Repeated IDs or unpaired replies need
inspection. No packet bytes or process names are collected. Earlier
kernels lack this tracepoint and must use the basic capture.
