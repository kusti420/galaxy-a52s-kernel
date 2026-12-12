"""Offline mtppin_transfer tests; use sparse files and an in-memory object store."""
import ctypes as C
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import uuid

import mtppin_transfer as m


class Store:
    def __init__(self, fail=None):
        self.items = {7: m.Object(7, 0, 9, b'unrelated', 7, m.UNKNOWN)}
        self.fail = fail

    def meta(self, handle):
        return self.items[handle]

    def ids(self, storage, parent):
        return [v.id for v in self.items.values() if v.store == storage and
                v.parent == (0 if parent == m.ROOT else parent)]

    def folder(self, storage, name):
        self.items[8] = m.Object(8, 0, storage, name, 0, m.FOLDER)
        return 8

    def send(self, src, store, parent, size):
        assert src.tell() == 0
        self.src = src
        self.items[11] = m.Object(11, parent, store, b'payload.bin', size, m.UNKNOWN)
        if self.fail == 'send':
            raise RuntimeError('interrupted send')
        if self.fail == 'size':
            self.items[11] = replace(self.items[11], size=size & 0xffffffff)
        return 11

    def rename(self, handle, name):
        self.items[handle] = replace(self.items[handle], name=name)

    def get(self, handle, dst):
        size = self.items[handle].size
        dst.truncate(size - 1 if self.fail == 'short' else size)
        for offset in (0, 2**32-1, 2**32, size-1):
            if offset < size and not (self.fail == 'short' and offset == size-1):
                self.src.seek(offset)
                dst.seek(offset)
                dst.write(b'!' if self.fail == 'corrupt' else self.src.read(1))

    def delete(self, handle):
        assert handle in (8, 11)
        del self.items[handle]


class Tests(unittest.TestCase):
    def exercise(self, size, fail=None):
        store = Store(fail)
        with tempfile.TemporaryFile() as src, tempfile.TemporaryFile() as dst:
            src.truncate(size)
            for i, offset in enumerate((0, 2**32-1, 2**32, size-1)):
                if offset < size:
                    src.seek(offset)
                    src.write(bytes([83+i]))
            src.flush()
            if fail:
                with self.assertRaises(RuntimeError):
                    m.transfer(store, 9, src, dst, uuid.uuid4())
            else:
                m.transfer(store, 9, src, dst, uuid.uuid4())
        self.assertEqual(list(store.items), [7])

    def test_roundtrip(self):
        self.exercise(257)

    def test_interrupted_upload_cleanup(self):
        self.exercise(257, 'send')

    def test_download_size_and_corruption(self):
        for fault in ('short', 'corrupt'):
            self.exercise(257, fault)

    def test_large_roundtrip(self):
        self.exercise(2**32+65537)

    def test_uint32_boundary_metadata(self):
        for size in (2**32-1, 2**32, 2**32+65537):
            self.assertEqual(m.File(filesize=size).filesize, size)
        self.exercise(2**32+1, 'size')

    def test_sysfs_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('first','second'):
                d = root/name
                d.mkdir()
                for key,val in {'serial':'abc','busnum':'3','devnum':'4'}.items():
                    (d/key).write_text(val)
                if name == 'first':
                    self.assertEqual(m.pin('abc',3,4,root),d)
                    with self.assertRaises(RuntimeError):
                        m.pin('abc',3,5,root)
                else:
                    with self.assertRaises(RuntimeError):
                        m.pin('abc',3,4,root)

    def test_mtp_serial_mismatch(self):
        s = m.Session()
        protocol_id = b'ABCDEF0123456789' * 2
        native_string = C.create_string_buffer(protocol_id)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path/'idVendor').write_text('04e8')
            (path/'idProduct').write_text('6860')
            with patch.object(m,'pin',return_value=path), patch.object(s,'Open_Raw_Device_Uncached',return_value=1), \
                 patch.object(s,'Get_Serialnumber',return_value=C.addressof(native_string)), patch.object(s,'free'):
                with self.assertRaisesRegex(RuntimeError,'MTP serial mismatch'):
                    s.open('abc',3,4)
                with self.assertRaisesRegex(RuntimeError,'MTP serial mismatch'):
                    s.open('abc',3,4,b'0' * 32)
                s.open('abc',3,4,protocol_id)

    def test_missing_folder_handle(self):
        class LostReply(Store):
            def folder(self, storage, name):
                super().folder(storage, name)
                return 0
        store = LostReply()
        with tempfile.TemporaryFile() as src, tempfile.TemporaryFile() as dst:
            with self.assertRaisesRegex(RuntimeError,'Folder creation failed'):
                m.transfer(store,9,src,dst,uuid.uuid4())
        self.assertEqual(list(store.items),[7])

    def test_foreign_object_preserved(self):
        class Swap(Store):
            def get(self, handle, dst):
                self.items[12] = replace(self.items.pop(handle), id=12)
                raise RuntimeError('interrupted by replacement')
        store = Swap()
        with tempfile.TemporaryFile() as src, tempfile.TemporaryFile() as dst:
            with self.assertRaisesRegex(RuntimeError,'handle changed'):
                m.transfer(store,9,src,dst,uuid.uuid4())
        self.assertEqual(set(store.items),{7,8,12})

    def test_create_folder_uses_protocol_root(self):
        session = m.Session()
        with patch.object(session,'Create_Folder',return_value=19) as create:
            self.assertEqual(session.folder(9,b'private'),19)
            create.assert_called_once_with(session.device,b'private',0xffffffff,9)

    def test_independently_pinned_android_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp)/'expected'
            android_id = 'ABCDEF0123456789' * 2
            f.write_text(f'usb-a\n{android_id}\n')
            self.assertEqual(m.expected_mtp_id('usb-a', f), android_id.encode())
            self.assertEqual(m.expected_mtp_id('usb-a', None), b'usb-a')
            with self.assertRaises(RuntimeError):
                m.expected_mtp_id('usb-b', f)
            f.write_text('usb-a\n\n')
            with self.assertRaises(RuntimeError):
                m.expected_mtp_id('usb-a', f)

    def test_preexisting_private_name(self):
        store=Store()
        run=uuid.uuid4()
        store.items[7]=replace(store.items[7],name=('a52-mtp-'+run.hex).encode())
        with tempfile.TemporaryFile() as src, tempfile.TemporaryFile() as dst:
            with self.assertRaisesRegex(RuntimeError,'already exists'):
                m.transfer(store,9,src,dst,run)
        self.assertEqual(list(store.items),[7])


if __name__ == '__main__':
    unittest.main()
