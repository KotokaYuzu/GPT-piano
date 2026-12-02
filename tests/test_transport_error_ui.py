from pathlib import Path
import tempfile
import time
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from piano.app import App
from piano.player import perform as real_perform
from test_piano import FakeClock, FakeOutput


class TransportErrorUITests(unittest.TestCase):
    def test_permission_error_restores_controls_and_retry_works_without_modal(self):
        with tempfile.TemporaryDirectory() as directory:
            storage = Path(directory)
            (storage / "artifacts").mkdir()
            clock = FakeClock()
            failing = FakeOutput(clock)
            failing.map_path = storage / "blocked.map"
            failing.prepare = lambda *_args, **_kwargs: (_ for _ in ()).throw(PermissionError("map write denied"))
            good = FakeOutput(clock)
            good.map_path = storage / "good.map"
            outputs = iter([failing, good])
            with patch("piano.app.user_root", return_value=storage), patch.object(
                    App, "read_settings", return_value={}), patch.object(App, "save_settings", lambda _: None), patch(
                    "piano.app.WindowsAPI", return_value=SimpleNamespace(interrupted=lambda: False)), patch(
                    "piano.app.FreePianoOutput", side_effect=lambda *_: next(outputs)), patch(
                    "piano.app.perform", side_effect=lambda *args, **kwargs: real_perform(*args, clock=clock, **kwargs)), patch(
                    "piano.app.messagebox.showinfo", side_effect=AssertionError("Transport errors must not open a modal")):
                root = tk.Tk()
                app = App(root)
                try:
                    for expected in ("error", "completed"):
                        app.start(diagnostic=True)
                        deadline = time.monotonic() + 5
                        while app.worker is not None and time.monotonic() < deadline:
                            root.update()
                            time.sleep(.01)
                        self.assertIsNone(app.worker)
                        self.assertEqual(app.start_button.cget("state"), "normal")
                        self.assertIn("开始弹奏", app.start_button.cget("text"))
                        self.assertEqual(app.volume_box.cget("state"), "readonly")
                        self.assertEqual(app.stop_button.cget("state"), "disabled")
                        self.assertIsNone(root.grab_current())
                        import json
                        report = json.loads((storage / "artifacts/latest-run.json").read_text(encoding="utf-8"))
                        self.assertEqual(report["status"], expected)
                        if expected == "error":
                            self.assertIn("PermissionError", report["traceback"])
                            self.assertEqual(app.section.get(), "演奏失败 · 可以重试")
                            self.assertTrue(failing.closed)
                    self.assertTrue(good.closed)
                finally:
                    app.stop()
                    if app.worker:
                        app.worker.join(timeout=3)
                    root.destroy()


if __name__ == "__main__":
    unittest.main()
