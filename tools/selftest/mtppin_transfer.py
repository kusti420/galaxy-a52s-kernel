#!/usr/bin/env python3
"""Explicit internal-storage MTP transfer check. Never selects a default handset."""
import argparse
import ctypes as C
import ctypes.util
from dataclasses import dataclass
import hashlib
import os
import re
from pathlib import Path
import shutil
import signal
import stat
import tempfile
import uuid

from mtppin import Entry, Raw, Dev

ROOT = 0xffffffff
FOLDER = 0
UNKNOWN = 44  # LIBMTP_FILETYPE_UNKNOWN, libmtp.h
U32 = C.c_uint32
Device = C.POINTER(Dev)


class File(C.Structure):
    _fields_ = [('item_id', U32), ('parent_id', U32), ('storage_id', U32),
                ('filename', C.c_char_p), ('filesize', C.c_uint64),
                ('modificationdate', C.c_long), ('filetype', C.c_int), ('next', C.c_void_p)]


@dataclass(frozen=True)
class Object:
    id: int
    parent: int
    store: int
    name: bytes
    size: int
    kind: int


def require(condition, detail):
    if not condition:
        raise RuntimeError(detail)


def pin(serial, bus, dev, sysfs=Path('/sys/bus/usb/devices')):
    matches = []
    for path in sysfs.iterdir():
        try:
            if (path/'serial').read_text().strip() == serial:
                matches.append((path, int((path/'busnum').read_text()), int((path/'devnum').read_text())))
        except FileNotFoundError:
            continue
    require(len(matches) == 1 and matches[0][1:] == (bus, dev), f'USB serial {serial} does not uniquely match {bus}/{dev}')
    return matches[0][0]


def expected_mtp_id(serial, record):
    if record is None:
        return serial.encode()
    lines = record.read_text(encoding="ascii").splitlines()
    require(len(lines) == 2 and lines[0] == serial and re.fullmatch(r"[a-fA-F0-9]{32}", lines[1]),
            "Invalid Android MTP identity record for this USB serial")
    return lines[1].encode()


class Session:
    def __init__(self):
        self.lib = C.CDLL(ctypes.util.find_library('mtp') or 'libmtp.so.9')
        self.free = C.CDLL(None).free
        self.free.argtypes = [C.c_void_p]
        self.free.restype = None
        self.device = None
        fp = C.POINTER(File)
        ptr = C.c_void_p
        sig = {
            'Init': (None,), 'Get_Supported_Devices_List': (C.c_int, C.POINTER(C.POINTER(Entry)), C.POINTER(C.c_int)),
            'Open_Raw_Device_Uncached': (Device, C.POINTER(Raw)), 'Release_Device': (None, Device),
            'Dump_Errorstack': (None, Device), 'Get_Serialnumber': (ptr, Device), 'Get_Storage': (C.c_int, Device, C.c_int),
            'Get_Children': (C.c_int, Device, U32, U32, C.POINTER(C.POINTER(U32))),
            'Get_Filemetadata': (fp, Device, U32), 'destroy_file_t': (None, fp),
            'Create_Folder': (U32, Device, C.c_char_p, U32, U32),
            'Send_File_From_File_Descriptor': (C.c_int, Device, C.c_int, fp, ptr, ptr),
            'Get_File_To_File_Descriptor': (C.c_int, Device, U32, C.c_int, ptr, ptr),
            'Set_File_Name': (C.c_int, Device, fp, C.c_char_p),
            'Delete_Object': (C.c_int, Device, U32),
        }
        for name, (result, *args) in sig.items():
            f = getattr(self.lib, 'LIBMTP_' + name)
            f.restype, f.argtypes = result, args
            setattr(self, name, f)
        self.Init()

    def open(self, serial, bus, dev, expected_id=None):
        path = pin(serial, bus, dev)
        vid = int((path/'idVendor').read_text(), 16)
        pid = int((path/'idProduct').read_text(), 16)
        entries = C.POINTER(Entry)()
        n = C.c_int()
        require(self.Get_Supported_Devices_List(C.byref(entries), C.byref(n)) == 0, 'No libmtp device table')
        found = [entries[i] for i in range(n.value) if (entries[i].vendor_id, entries[i].product_id) == (vid, pid)]
        require(len(found) == 1, f'MTP VID/PID {vid:04x}:{pid:04x} missing or ambiguous in libmtp table')
        raw = Raw(found[0], bus, dev)
        pin(serial, bus, dev)
        self.device = self.Open_Raw_Device_Uncached(C.byref(raw))
        require(self.device, 'Cannot open pinned MTP device')
        sn = self.Get_Serialnumber(self.device)
        try:
            identity = expected_id if expected_id is not None else serial.encode()
            require(sn and C.string_at(sn) == identity, 'MTP serial mismatch')
        finally:
            self.free(sn)
        pin(serial, bus, dev)

    def store(self, specified, size):
        require(self.Get_Storage(self.device, 0) == 0, 'Storage enumeration failed')
        st = self.device.contents.storage
        matches = []
        while st:
            s = st.contents
            if s.StorageType == 3 and s.AccessCapability == 0 and specified in (None, s.id):
                matches.append((s.id, s.FreeSpaceInBytes))
            st = s.next
        require(len(matches) == 1, 'Need one identified writable fixed RAM storage')
        sid, free = matches[0]
        require(sid and free >= size + 64 * 1024**2, 'Insufficient internal storage')
        return sid

    def ids(self, storage, parent):
        array = C.POINTER(U32)()
        count = self.Get_Children(self.device, storage, parent, C.byref(array))
        try:
            require(count >= 0, 'Cannot enumerate folder')
            return [array[i] for i in range(count)]
        finally:
            self.free(array)

    def meta(self, handle):
        ptr = self.Get_Filemetadata(self.device, handle)
        require(ptr, f'No metadata for handle {handle}')
        try:
            f = ptr.contents
            return Object(f.item_id, f.parent_id, f.storage_id, f.filename, f.filesize, f.filetype)
        finally:
            self.destroy_file_t(ptr)

    def folder(self, storage, name):
        return self.Create_Folder(self.device, name, ROOT, storage)

    def send(self, src, store, parent, size):
        f = File(parent_id=parent, storage_id=store, filename=b'payload.bin', filesize=size, filetype=UNKNOWN)
        rc = self.Send_File_From_File_Descriptor(self.device, src.fileno(), C.byref(f), None, None)
        require(rc == 0 and f.item_id, f'Upload failed (reported handle {f.item_id})')
        return f.item_id

    def get(self, handle, dst):
        require(self.Get_File_To_File_Descriptor(self.device, handle, dst.fileno(), None, None) == 0,
                'Download failed')

    def rename(self, handle, name):
        f = self.Get_Filemetadata(self.device, handle)
        require(f, 'Rename metadata missing')
        try:
            require(self.Set_File_Name(self.device, f, name) == 0, 'Rename failed')
        finally:
            self.destroy_file_t(f)

    def delete(self, handle):
        require(self.Delete_Object(self.device, handle) == 0, f'Cannot delete handle {handle}')


def digest(stream):
    stream.seek(0)
    return hashlib.file_digest(stream, 'sha256').hexdigest()


def scope(session, storage, folder, name):
    f = session.meta(folder)
    require(f.id == folder and f.kind == FOLDER and f.parent in (0, ROOT)
            and f.store == storage and f.name == name, 'Private folder identity changed')


def payload(session, storage, folder, handle, names):
    f = session.meta(handle)
    require(f.id == handle and f.kind != FOLDER and f.parent == folder and f.store == storage
            and f.name in names, 'Unexpected private child')
    return f


def transfer(session, storage, src, dst, run):
    name = ('a52-mtp-' + run.hex).encode()
    original, renamed = b'payload.bin', b'renamed.bin'
    size = os.fstat(src.fileno()).st_size
    expected = digest(src)
    src.seek(0)
    require(all(session.meta(i).name != name for i in session.ids(storage, ROOT)), 'Folder already exists')
    print(f'folder={name.decode()} storage=0x{storage:08x} bytes={size} sha256={expected}', flush=True)
    folder = session.folder(storage, name)
    if not folder or folder == ROOT:
        # The device may have accepted the create before its reply was lost.
        found = [i for i in session.ids(storage, ROOT) if session.meta(i).name == name]
        if len(found) == 1:
            scope(session, storage, found[0], name)
            require(not session.ids(storage, found[0]), 'Ambiguous create left a nonempty folder')
            session.delete(found[0])
            require(found[0] not in session.ids(storage, ROOT), 'Folder cleanup failed')
        raise RuntimeError(f'Folder creation failed for {name.decode()}; matching handles {found}')
    handle = None
    try:
        scope(session, storage, folder, name)
        require(not session.ids(storage, folder), 'Fresh folder not empty')
        print(f'send bytes={size}', flush=True)
        handle = session.send(src, storage, folder, size)
        require(payload(session, storage, folder, handle, {original}).size == size, 'Upload size mismatch')
        print(f'rename handle={handle} size={size}', flush=True)
        session.rename(handle, renamed)
        require(payload(session, storage, folder, handle, {renamed}).size == size, 'Renamed size mismatch')
        require(session.ids(storage, folder) == [handle], 'Unexpected folder contents after rename')
        print(f'get handle={handle} bytes={size}', flush=True)
        session.get(handle, dst)
        dst.flush()
        require(os.fstat(dst.fileno()).st_size == size, 'Downloaded size mismatch')
        require(digest(dst) == expected, 'Downloaded SHA-256 mismatch')
    finally:
        scope(session, storage, folder, name)
        children = session.ids(storage, folder)
        require(len(children) <= 1, 'Unexpected children; preserving private folder')
        for child in children:
            require(handle is None or child == handle, 'Private payload handle changed; preserving folder')
            payload(session, storage, folder, child, {original, renamed})
            session.delete(child)
        scope(session, storage, folder, name)
        require(not session.ids(storage, folder), 'Private folder still has children')
        session.delete(folder)
        require(folder not in session.ids(storage, ROOT), 'Private folder still listed')
        print('Private objects removed and absence verified', flush=True)
    print(f'PASS {size} bytes SHA-256 {expected}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bus', type=int)
    parser.add_argument('dev', type=int)
    parser.add_argument('serial', choices=('PHONE2', 'PHONE1'))
    parser.add_argument('source', type=Path)
    parser.add_argument('--android-mtp-id-file', type=Path,
                        help='Two lines from an independent pinned Android session: USB serial and 32-hex mtp-id')
    parser.add_argument('--storage-id', type=lambda s: int(s, 0))
    parser.add_argument('--run-id', type=uuid.UUID, default=uuid.uuid4())
    parser.add_argument('--output-dir', type=Path, default=Path(tempfile.gettempdir()))
    args = parser.parse_args()
    require(args.serial and 0 < args.bus and 0 < args.dev <= 255, 'Invalid USB pin')
    with args.source.open('rb') as src:
        st = os.fstat(src.fileno())
        require(stat.S_ISREG(st.st_mode) and st.st_size, 'Need a nonempty regular file')
        require(shutil.disk_usage(args.output_dir).free >= st.st_size + 64 * 1024**2, 'Insufficient host space')
        session = Session()
        try:
            session.open(args.serial, args.bus, args.dev, expected_mtp_id(args.serial, args.android_mtp_id_file))
            storage = session.store(args.storage_id, st.st_size)
            with tempfile.NamedTemporaryFile(dir=args.output_dir, prefix='a52-mtp-readback-', delete=False) as dst:
                print(f'host_readback={dst.name}', flush=True)
                transfer(session, storage, src, dst, args.run_id)
            os.unlink(dst.name)
        except BaseException:
            if session.device:
                session.Dump_Errorstack(session.device)
            raise
        finally:
            if session.device:
                session.Release_Device(session.device)


def terminate(_signum, _frame):
    raise KeyboardInterrupt


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, terminate)
    main()
