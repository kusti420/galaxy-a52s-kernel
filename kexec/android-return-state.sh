# Run inside the selected phone's ADB shell.
set -f
args=$(cat /proc/cmdline) && [ -n "$args" ] || exit 1
for word in $args; do
    case "$word" in
        a52.kexeced=?*)
            id=$(cat /proc/sys/kernel/random/boot_id) || exit 1
            printf 'TEST %s %s\n' "${word#a52.kexeced=}" "$id"
            exit 0 ;;
        a52.kexeced=) exit 1 ;;
    esac
done
[ "$(getprop sys.boot_completed)" = 1 ] || exit 1
awk '$2=="/data" && $1 ~ /^\/dev\/block\// && $1 !~ /zram/ && ($3=="f2fs" || $3=="ext4"){found=1} END{exit !found}' /proc/mounts || exit 1
echo HOME
