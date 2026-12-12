# Shared by the cycle and standalone finish loops; both run from the project root.
kx_android_state() {
    local state
    state=$(timeout 8 adb -s "$S" shell -T sh -s < kexec/android-return-state.sh 2>/dev/null) || return 1
    printf '%s\n' "${state%$'\r'}"
}
kx_restart_test() {
    local id=$1
    [[ $id =~ ^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$ ]] || return 1
    timeout 8 adb -s "$S" shell "test \"\$(cat /proc/sys/kernel/random/boot_id)\" = '$id' && reboot" >/dev/null 2>&1
}
