"""§10.3 对象存储测试：本地后端往返/删除/路径穿越防护/工厂切换。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from cloud.storage import ObjectStorageError, get_storage, guess_content_type, upload_file  # noqa: E402
from cloud.storage.local import LocalBlobStorage, _safe_join  # noqa: E402


class LocalStorageTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.s = LocalBlobStorage(self.root)

    def tearDown(self):
        self._tmp.cleanup()

    def test_roundtrip_nested_key(self):
        key = "archive/events_2026_01.csv.gz"
        payload = b"hello,gz\n" * 10
        ident = self.s.upload(key, payload, guess_content_type(key))
        self.assertTrue(self.s.exists(key))
        self.assertEqual(self.s.download(key), payload)
        self.assertIn("archive", ident)
        self.assertTrue((self.root / "archive" / "events_2026_01.csv.gz").read_bytes() == payload)

    def test_delete_is_idempotent(self):
        self.s.upload("backups/a.dump", b"x")
        self.s.delete("backups/a.dump")
        self.assertFalse(self.s.exists("backups/a.dump"))
        self.s.delete("backups/a.dump")  # 不存在再删不报错

    def test_download_missing_raises(self):
        with self.assertRaises(ObjectStorageError):
            self.s.download("nope.bin")

    def test_exists_on_bad_key_false_not_raise(self):
        self.assertFalse(self.s.exists("../etc/passwd"))

    def test_traversal_blocked(self):
        for bad in ("../escape.txt", "/abs.txt", "C:/win.txt", "a/../../b", "..\\win"):
            with self.assertRaises(ObjectStorageError, msg=f"key={bad}"):
                self.s.upload(bad, b"boom")
        # 根目录外确实没被写入
        self.assertEqual(list(self.root.rglob("*")), [])

    def test_safe_join_rejects_prefix_sibling(self):
        root = self.root / "store"
        root.mkdir()
        # /root/store2/x 与 /root/store 共享字符串前缀但不是其后代
        with self.assertRaises(ObjectStorageError):
            _safe_join(root, "../store2/x")
        with self.assertRaises(ObjectStorageError):
            _safe_join(root, "/etc/passwd")

    def test_upload_file_helper(self):
        src = self.root / "src.bin"
        src.write_bytes(b"abc")
        old_root, old_be = os.environ.get("STORAGE_LOCAL_ROOT"), os.environ.get("STORAGE_BACKEND")
        os.environ["STORAGE_BACKEND"] = "local"
        os.environ["STORAGE_LOCAL_ROOT"] = str(self.root / "factory")
        try:
            ident = upload_file(src, "k/dst.bin")
        finally:
            if old_root is None:
                os.environ.pop("STORAGE_LOCAL_ROOT", None)
            else:
                os.environ["STORAGE_LOCAL_ROOT"] = old_root
            if old_be is None:
                os.environ.pop("STORAGE_BACKEND", None)
            else:
                os.environ["STORAGE_BACKEND"] = old_be
        self.assertEqual(Path(ident).read_bytes(), b"abc")
        self.assertTrue((self.root / "factory" / "k" / "dst.bin").exists())

    def test_prune_local_by_age(self):
        import time

        from cloud.storage.local import prune_local

        old = self.root / "archive" / "old.csv.gz"
        new = self.root / "archive" / "new.csv.gz"
        other = self.root / "backups" / "keep.dump"
        for p in (old, new, other):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"x")
        now = time.time()
        # 把 old 的 mtime 调老，绕过真实时钟
        os.utime(old, (now - 40 * 86400, now - 40 * 86400))
        removed = prune_local(self.root, keep_days=30, now=now)
        self.assertEqual(removed, ["archive/old.csv.gz"])
        self.assertFalse(old.exists())
        self.assertTrue(new.exists() and other.exists())  # 未超期的副本保留

    def test_prune_local_prefix_scoped(self):
        import time

        from cloud.storage.local import prune_local

        a = self.root / "archive" / "a.gz"
        b = self.root / "backups" / "b.dump"
        for p in (a, b):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"x")
        now = time.time()
        os.utime(a, (now - 99 * 86400, now - 99 * 86400))
        os.utime(b, (now - 99 * 86400, now - 99 * 86400))
        removed = prune_local(self.root, prefix="archive", keep_days=30, now=now)
        self.assertEqual(removed, ["archive/a.gz"])
        self.assertFalse(a.exists())
        self.assertTrue(b.exists())

    def test_get_storage_factory(self):
        old = os.environ.get("STORAGE_BACKEND")
        os.environ["STORAGE_BACKEND"] = "local"
        os.environ["STORAGE_LOCAL_ROOT"] = str(self.root / "factory")
        try:
            st = get_storage()
            self.assertIsInstance(st, LocalBlobStorage)
            st.upload("p/q.txt", b"z")
            self.assertTrue((self.root / "factory" / "p" / "q.txt").exists())
        finally:
            if old is None:
                os.environ.pop("STORAGE_BACKEND", None)
            else:
                os.environ["STORAGE_BACKEND"] = old
            os.environ.pop("STORAGE_LOCAL_ROOT", None)

    def test_unknown_backend_raises(self):
        old = os.environ.get("STORAGE_BACKEND")
        os.environ["STORAGE_BACKEND"] = "gcs"
        try:
            with self.assertRaises(ObjectStorageError):
                get_storage()
        finally:
            if old is None:
                os.environ.pop("STORAGE_BACKEND", None)
            else:
                os.environ["STORAGE_BACKEND"] = old


if __name__ == "__main__":
    unittest.main(verbosity=2)
