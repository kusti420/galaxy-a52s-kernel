#!/usr/bin/env python3
"""Exercise the actual AFE lookup against Samsung 5.4 DAI .aif_name values."""

import re
from pathlib import Path
import subprocess
import tempfile


# techpack/audio/asoc/msm-dai-q6-v2.c, stock A52s. Proxy front ends
# have no AIF name. They must not be wired to the PCM back ends.
EXPECTED = {
    "AFE Playback": "PCM_RX",
    "AFE Capture": "PCM_TX",
    "AFE Playback1": "PCM_RX1",
    "AFE Loopback Capture": "AFE_LOOPBACK_TX",
    "AFE-PROXY RX": None,
    "AFE-PROXY TX": None,
    "AFE-PROXY TX1": None,
    "Internal BT-SCO Playback": "INT_BT_SCO_RX",
    "Internal BT-SCO Capture": "INT_BT_SCO_TX",
}

source = Path(__file__).parent / "audio-kernel/asoc/msm-dai-q6-v2.c"
text = source.read_text()
start = text.index("struct msm_dai_stream_aif_name {")
end = text.index("static int msm_dai_q6_dai_add_route(", start)
program = """
#include <stdio.h>
#include <string.h>
#define ARRAY_SIZE(x) (sizeof(x) / sizeof((x)[0]))
""" + text[start:end] + """
int main(int argc, char **argv)
{
    for (int i = 1; i < argc; ++i) {
        const char *name = msm_dai_q6_dai_get_aifname(argv[i]);
        puts(name ? name : "");
    }
    return 0;
}
"""

with tempfile.TemporaryDirectory() as work:
    binary = Path(work) / "routes"
    subprocess.run(["cc", "-Wall", "-Werror", "-x", "c", "-", "-o", binary],
                   input=program, text=True, check=True)
    actual = subprocess.check_output([binary, *EXPECTED], text=True).splitlines()

errors = []
for (stream, expected), result in zip(EXPECTED.items(), actual, strict=True):
    declaration = rf'\.stream_name\s*=\s*"{re.escape(stream)}"\s*,'
    if len(re.findall(declaration, text)) != 1:
        errors.append(f"{stream} must have one DAI declaration")
    if result != (expected or ""):
        errors.append(f"{stream} expected {expected!r}, got {result or None!r}")
if errors:
    raise SystemExit("\n".join(errors))
print(f"{len(EXPECTED)} AFE and Bluetooth route lookups match stock")
