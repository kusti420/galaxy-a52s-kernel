// PID 1 in QEMU, started by ksuinit after it loaded kernelsu.ko: grant four apps, report
// boot-completed, then SIGKILL a writer while the kernel scans the list it just renamed.
use std::{fs, io::Write, process::Command, thread::sleep, time::Duration};
extern "C" {
    fn syscall(n: i64, ...) -> i64;
    fn fork() -> i32;
    fn waitpid(p: i32, s: *mut i32, f: i32) -> i32;
    fn kill(p: i32, s: i32) -> i32;
    fn _exit(c: i32) -> !;
    fn ioctl(fd: i32, r: u32, ...) -> i32;
    fn mount(s: *const u8, t: *const u8, f: *const u8, fl: u64, d: *const u8) -> i32;
    fn reboot(c: i32) -> i32;
}
const ALLOW: &str = "/data/adb/ksu/.allowlist";
const APPS: [(u32, &str); 4] = [(2000, "com.android.shell"), (10430, "a.kept"), (10440, "b.kept"), (10450, "c.kept")];
fn profile(uid: u32, key: &str) -> Vec<u8> {
    let mut p = vec![0u8; 784];
    p[0] = 4;
    p[4..4 + key.len()].copy_from_slice(key.as_bytes());
    p[260..264].copy_from_slice(&uid.to_le_bytes());
    p[264] = 1; // allow_su
    p[272] = 1; // rp_config.use_default
    p[704..704 + 12].copy_from_slice(b"u:r:ksu:s0\0\0");
    p
}
fn grants() -> usize { fs::metadata(ALLOW).map(|m| (m.len() as usize - 8) / 784).unwrap_or(99) }
fn write_list(list: &str) {
    fs::write("/data/system/packages.list.tmp", list).unwrap();
    fs::rename("/data/system/packages.list.tmp", "/data/system/packages.list").unwrap();
}
fn main() {
    unsafe { mount(b"proc\0".as_ptr(), b"/proc\0".as_ptr(), b"proc\0".as_ptr(), 0, std::ptr::null()); }
    unsafe { let r = mount(b"ramfs\0".as_ptr(), b"/data\0".as_ptr(), b"ramfs\0".as_ptr(), 0, std::ptr::null()); println!("@@ ramfs on /data rc {r}"); }
    for d in ["/proc", "/data/system", "/data/adb/ksu", "/data/app"] { let _ = fs::create_dir_all(d); }
    let mut a = fs::File::create(ALLOW).unwrap();
    a.write_all(&0x7f4b5355u32.to_le_bytes()).unwrap();
    a.write_all(&4u32.to_le_bytes()).unwrap();
    for (u, k) in APPS { a.write_all(&profile(u, k)).unwrap(); }
    drop(a);
    let mut list = String::new();
    for i in 0..460u32 {
        let uid = if i == 0 { 2000 } else { 10000 + i };
        let name = APPS.iter().find(|x| x.0 == uid).map(|x| x.1.to_string()).unwrap_or(format!("p.n{i}"));
        list += &format!("{name} {uid} 0 /data/user/0/{name} default:targetSdkVersion=35 3003,1023,1015 0 1 @system\n");
    }
    write_list(&list);
    let mut fd: i32 = -1;
    unsafe { syscall(142, 0xDEADBEEFu64, 0xCAFEBABEu64, 0u64, &mut fd as *mut i32) };
    println!("@@ ksu fd {fd}");
    for ev in [1u32, 2] {
        let mut arg = ev;
        let r = unsafe { ioctl(fd, 0x40004B03, &mut arg as *mut u32) };
        sleep(Duration::from_secs(2));
        println!("@@ event {ev} rc {r} grants {}", grants());
    }
    let mut wiped = 0;
    for t in 0..40u64 {
        let pid = unsafe { fork() };
        if pid == 0 {
            loop { write_list(&list); }
        }
        sleep(Duration::from_millis(30 + (t * 37) % 400));
        let mut st = 0;
        unsafe { kill(pid, 9); waitpid(pid, &mut st, 0); }
        sleep(Duration::from_millis(300));
        let g = grants();
        println!("@@ trial {t}: writer killed, grants on disk {g}");
        if g < 4 { wiped = 1; break; }
    }
    println!("@@ RESULT {}", if wiped == 1 { "GRANTS ERASED by a killed writer" } else { "grants kept" });
    let _ = Command::new("/none").status();
    let d = fs::read_to_string("/dev/kmsg_dump").unwrap_or_default();
    drop(d);
    sleep(Duration::from_secs(1));
    unsafe { reboot(0x4321fedc_u32 as i32); _exit(0) }
}
