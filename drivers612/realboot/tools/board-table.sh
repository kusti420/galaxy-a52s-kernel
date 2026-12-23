#!/bin/bash
# Keep the original entry first. Samsung ABL chooses the highest eligible
# subtype, so only r01 can select the second entry. r00 has different rails.
set -euo pipefail
cd "$1"
mkdtbo=$2
sed -e 's/board-id,02)/board-id,01)/' \
    -e 's/qcom,board-id = <0x22 0x02>/qcom,board-id = <0x22 0x01>/' \
    -e 's/dtbo-hw_rev = <0x02>/dtbo-hw_rev = <0x01>/' \
    -e 's/dtbo-hw_rev_end = <0x20>/dtbo-hw_rev_end = <0x01>/' \
    dtbo.dts > r01.dts
dtc -q -@ -p 65536 -I dts -O dtb -o r01.dtbo r01.dts
test "$(fdtget -tx r01.dtbo / qcom,board-id)" = "22 1"
test "$(fdtget -tx r01.dtbo / dtbo-hw_rev)" = 1
test "$(fdtget -tx r01.dtbo / dtbo-hw_rev_end)" = 1
test "$(fdtget -ts r01.dtbo / model)" = "Samsung A52SXQ PROJECT (board-id,01)"
python3 -I "$mkdtbo" create dtbo-raw.img --page_size=4096 realboot.dtbo r01.dtbo >/dev/null
