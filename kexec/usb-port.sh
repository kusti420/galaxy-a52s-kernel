# Print the USB port for an Android serial. In the anonymous recovery harness,
# the caller can pass the port previously observed while Android was running.
kx_usb_port() {
    local serial=$1 pinned=$2 root=${3:-/sys/bus/usb/devices} device found=
    if [[ -n $pinned && ! $pinned =~ ^[0-9]+-[0-9]+(\.[0-9]+)*$ ]]; then
        return 1
    fi
    for device in "$root"/*; do
        [[ -r $device/serial ]] || continue
        [[ $(cat "$device/serial") == "$serial" ]] || continue
        [[ -z $found ]] || return 1
        found=${device##*/}
    done
    [[ -z $found || -z $pinned || $found == "$pinned" ]] || return 1
    if [[ -n $found ]]; then
        printf '%s\n' "$found"
    elif [[ -n $pinned ]]; then
        device="$root/$pinned"
        if [[ -d $device ]]; then
            local ids
            ids="$(cat "$device/idVendor" 2>/dev/null):$(cat "$device/idProduct" 2>/dev/null)"
            [[ $ids == 1209:a528 || $ids == 04e8:685d ]] || return 1
        fi
        printf '%s\n' "$pinned"
    else
        return 1
    fi
}
