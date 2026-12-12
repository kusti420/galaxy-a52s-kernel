#!/usr/bin/env python3
"""Exercise large files through the Android shell's emulated-storage mount."""
import argparse
import hashlib
import pathlib
import shlex
import shutil
import subprocess
import tempfile
import uuid

GIB = 1024**3
LAB = ("PHONE2", "PHONE1")


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("serial", choices=LAB)
    parser.add_argument("scratch", type=pathlib.Path, help="host temporary file parent")
    args = parser.parse_args()
    adb = ["adb", "-s", args.serial]

    def shell(*words):
        return subprocess.check_output(adb + ["shell", shlex.join(words)], text=True).strip()

    def scan(name):
        print(shell("content", "call", "--uri", "content://media", "--method",
                    "scan_file", "--arg", str(directory / name)), flush=True)

    def indexed(name):
        where = f"relative_path='Download/{tag}/' AND _display_name='{name}'"
        return shell("content", "query", "--uri", "content://media/external_primary/file",
                     "--projection", "_id:_size:_display_name", "--where", where)

    require(shell("getprop", "ro.serialno") == args.serial, "serial mismatch")
    print("serial", args.serial, "build", shell("getprop", "ro.build.display.id"),
          "kernel", shell("uname", "-r"), shell("getenforce"), flush=True)
    tag = "kernel-storage-" + uuid.uuid4().hex
    directory = pathlib.PurePosixPath("/storage/emulated/0/Download") / tag
    free = shell("df", "-k", str(directory.parent)).splitlines()[-1].split()
    require(int(free[3]) * 1024 > 10 * GIB, "less than 10 GiB free on phone")
    require(shutil.disk_usage(args.scratch).free > 6 * GIB, "less than 6 GiB free on host")
    print("fixture directory", directory, flush=True)
    with tempfile.TemporaryDirectory(dir=args.scratch) as tmp:
        fixture = pathlib.Path(tmp) / "fixture.bin"
        shell("mkdir", str(directory))
        try:
            for size in (GIB, 4 * GIB + 65537):
                original, renamed = f"original-{size}.bin", f"renamed-{size}.bin"
                target, moved = str(directory / original), str(directory / renamed)
                digest = hashlib.sha256()
                with fixture.open("wb") as stream:
                    for offset in range(0, size, 1 << 20):
                        block = hashlib.shake_256(offset.to_bytes(8, "little")).digest(
                            min(1 << 20, size - offset))
                        stream.write(block)
                        digest.update(block)
                expected = digest.hexdigest()
                print("upload", size, expected, flush=True)
                subprocess.run(adb + ["push", "-Z", str(fixture), target], check=True)
                require(shell("stat", "-c", "%s", target) == str(size), "size mismatch")
                require(shell("sha256sum", target).split()[0] == expected, "FUSE hash mismatch")
                local_copy = str(directory / f"local-copy-{size}.bin")
                # Android dd omits conv=excl. Its shell provides exclusive creation.
                shell("sh", "-c", 'set -C; umask 077; toybox dd if="$1" bs=1M conv=fsync > "$2"',
                      "storage-copy", target, local_copy)
                require(shell("stat", "-c", "%s", local_copy) == str(size), "local copy size mismatch")
                require(shell("sha256sum", local_copy).split()[0] == expected, "local copy hash mismatch")
                shell("rm", local_copy)
                scan(original)
                first = indexed(original)
                print(first, flush=True)
                require(f"_size={size}," in first and f"_display_name={original}" in first,
                        f"missing MediaStore object: {first}")
                shell("mv", target, moved)
                scan(original)
                scan(renamed)
                second = indexed(renamed)
                print(second, flush=True)
                require(f"_size={size}," in second and f"_display_name={renamed}" in second,
                        f"missing renamed MediaStore object: {second}")
                require(indexed(original) == "No result found.", "stale original row")
                fixture.unlink()
                subprocess.run(adb + ["pull", "-Z", moved, str(fixture)], check=True)
                require(fixture.stat().st_size == size, "readback size mismatch")
                with fixture.open("rb") as stream:
                    require(hashlib.file_digest(stream, "sha256").hexdigest() == expected,
                            "readback hash mismatch")
                shell("rm", moved)
                scan(renamed)
                require(indexed(renamed) == "No result found.", "stale deleted row")
                print("PASS", size, "bytes", expected, "rename, readback and deletion", flush=True)
        finally:
            # Remove only this run's known file names if interrupted.
            for size in (GIB, 4 * GIB + 65537):
                for prefix in ("original", "renamed", "local-copy"):
                    name = f"{prefix}-{size}.bin"
                    shell("rm", "-f", str(directory / name))
            shell("rmdir", str(directory))


if __name__ == "__main__":
    main()
