import os
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from piano.music import diagnostic_plan
from piano.paths import new_performance_map
from piano.windows import FreePianoOutput


class TransportStorageTests(unittest.TestCase):
    def test_maps_are_unique_and_do_not_need_system_temp(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with patch.dict(os.environ, LOCALAPPDATA=str(root / "local")), patch(
                    "piano.paths.user_root", return_value=root / "portable"):
                first, second = new_performance_map(), new_performance_map()
            self.assertNotEqual(first, second)
            self.assertEqual(first.parent, root / "local/GPTPiano/runtime")
            self.assertTrue(first.is_file() and second.is_file())

    def test_unwritable_cache_falls_back_to_portable_data(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            # A file where the cache directory should be forces an actual
            # filesystem error without changing any user's permissions.
            blocked = root / "blocked"
            blocked.write_text("occupied", encoding="utf-8")
            with patch.dict(os.environ, LOCALAPPDATA=str(blocked)), patch(
                    "piano.paths.user_root", return_value=root / "portable"):
                path = new_performance_map()
            self.assertEqual(path.parent, root / "portable/data/runtime")
            self.assertTrue(path.is_file())

    def test_prepare_succeeds_with_every_install_directory_write_denied(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            install = root / "FreePiano"
            install.mkdir()
            exe = install / "freepiano.exe"
            exe.touch()
            releases = []
            api = SimpleNamespace(
                find=lambda _: 123,
                process_path=lambda _: str(exe),
                user=SimpleNamespace(IsWindow=lambda _: True, IsHungAppWindow=lambda _: False),
                kernel=SimpleNamespace(
                    CreateMutexW=lambda *_: 7,
                    ReleaseMutex=lambda h: releases.append(h),
                    CloseHandle=lambda _: None))
            original_mkdir, original_open = Path.mkdir, Path.open

            def guarded_mkdir(path, *args, **kwargs):
                if path.is_relative_to(install):
                    raise PermissionError("installation directory is read-only")
                return original_mkdir(path, *args, **kwargs)

            def guarded_open(path, mode="r", *args, **kwargs):
                if path.is_relative_to(install) and any(c in mode for c in "wax+"):
                    raise PermissionError("installation file is read-only")
                return original_open(path, mode, *args, **kwargs)

            with patch.dict(os.environ, LOCALAPPDATA=str(root / "local")), patch(
                    "piano.paths.user_root", return_value=root / "portable"), patch.object(
                    Path, "mkdir", guarded_mkdir), patch.object(Path, "open", guarded_open):
                output = FreePianoOutput(threading.Event(), exe, api)
                try:
                    output.prepare(diagnostic_plan())
                    self.assertFalse(output.map_path.is_relative_to(install))
                    self.assertIn("Keydown", output.map_path.read_text(encoding="utf-8"))
                finally:
                    output.close()
            self.assertEqual(releases, [7])
            self.assertFalse((install / "GPT-Auto").exists())

    def test_both_unwritable_directories_report_a_clear_error(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            blocked = root / "blocked"
            blocked.write_text("occupied", encoding="utf-8")
            with patch.dict(os.environ, LOCALAPPDATA=str(blocked)), patch(
                    "piano.paths.user_root", return_value=blocked):
                with self.assertRaisesRegex(RuntimeError, "无法创建演奏映射文件"):
                    new_performance_map()

    def test_write_error_still_releases_transport_mutex(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            exe = root / "freepiano.exe"
            exe.touch()
            releases = []
            api = SimpleNamespace(
                find=lambda _: 123, process_path=lambda _: str(exe),
                user=SimpleNamespace(IsWindow=lambda _: True, IsHungAppWindow=lambda _: False),
                kernel=SimpleNamespace(CreateMutexW=lambda *_: 7,
                    ReleaseMutex=lambda h: releases.append(h), CloseHandle=lambda _: None))
            output = FreePianoOutput(threading.Event(), exe, api)
            try:
                with patch("piano.windows.new_performance_map", return_value=root / "run.map"), patch(
                        "piano.windows.make_keymap", side_effect=PermissionError("denied")):
                    with self.assertRaisesRegex(RuntimeError, "映射文件写入失败"):
                        output.prepare(diagnostic_plan())
            finally:
                output.close()
            self.assertEqual(releases, [7])


if __name__ == "__main__":
    unittest.main()
