"""Check actual Android v0 DTBO entries against the original single-entry table."""
import struct
import subprocess
import sys
import tempfile
from pathlib import Path


def entries(raw):
    magic, size, header, stride, count, offset, page, version = struct.unpack_from(">8I", raw)
    assert (magic, header, stride, offset, page, version) == (0xd7b7ab1e, 32, 32, 32, 4096, 0)
    assert len(raw) == (size + page - 1) // page * page and not any(raw[size:])
    result = []
    pos = offset + count * stride
    for i in range(count):
        length, start, *extra = struct.unpack_from(">8I", raw, offset + i * stride)
        assert not any(extra) and start == pos
        blob = raw[start:start + length]
        assert struct.unpack_from(">II", blob) == (0xd00dfeed, length)
        with tempfile.NamedTemporaryFile() as f:
            f.write(blob)
            f.flush()
            def get(key, kind="x"):
                return subprocess.check_output(["fdtget", "-t", kind, f.name, "/", key], text=True).strip()
            board, sub = [int(x, 16) for x in get("qcom,board-id").split()]
            assert board == 0x22 and get("qcom,msm-id") == "1db 10000 203 10000"
            assert get("model", "s").endswith(f"(board-id,{sub:02d})")
            assert int(get("dtbo-hw_rev"), 16) == sub
            assert int(get("dtbo-hw_rev_end"), 16) == (1 if sub == 1 else 32)
        result.append((sub, blob))
        pos += length
    assert pos == size
    return result


def check(old, new):
    original, = entries(old)
    assert original[0] == 2
    table = entries(new)
    # LinuxLoader FindBestMatch: reject newer, prefer exact, then highest lower.
    for rev in range(33):
        selected = max((x for x in table if x[0] <= rev), default=None)
        if rev == 0:
            assert selected is None
        elif rev == 1:
            assert selected and selected[0] == 1, "r01 has no match"
        else:
            assert selected == original, f"revision {rev} changed"
    assert [sub for sub, _ in table] == [2, 1]
    a, b = [blob for _, blob in table]
    assert len(a) == len(b) and sum(x != y for x, y in zip(a, b)) == 4
    print("r00 rejected, r01 exact, r02..r20 original entry byte-identical (33 cases)")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    check(*(Path(arg).read_bytes() for arg in sys.argv[1:]))
