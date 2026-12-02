"""Launch the Python-only GPT piano player (standard library runtime)."""
import ctypes
import os
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main():
    import tkinter as tk
    from piano.app import App
    if os.name == "nt":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    root = tk.Tk()
    app = App(root)
    smoke_errors = []
    if "--smoke-test" in sys.argv or "--playback-check" in sys.argv:
        def smoke_failure(exc_type, error, tb):
            from piano.paths import user_root
            detail = ''.join(traceback.format_exception(exc_type, error, tb))
            (user_root() / "artifacts/exe-smoke-error.txt").write_text(detail, encoding="utf-8")
            smoke_errors.append(detail)
            root.destroy()
        root.report_callback_exception = smoke_failure
        def verify_bundle():
            import json
            from PIL import ImageGrab
            from piano.paths import user_root
            from piano.chrome import RoundedButton, round_main_window
            from piano.floating_keyboard import FloatingKeyboard
            from piano.floating_piano import FloatingPiano
            from piano.library import LocalLibrary
            from piano.ui_checks import check_dropdown_mouse_events, descendants
            import tempfile
            import mido
            with tempfile.TemporaryDirectory(dir=user_root() / "artifacts", prefix="verify-") as directory:
                temporary = Path(directory)
                source = temporary / "打包验证.mid"
                midi = mido.MidiFile()
                midi.tracks.append(mido.MidiTrack([
                    mido.Message("note_on", note=60, velocity=65),
                    mido.Message("note_off", note=60, time=480)]))
                midi.save(source)
                library = LocalLibrary(temporary / "library")
                imported, _ = library.import_file(source)
                source.unlink()
                assert len(LocalLibrary(temporary / "library").load()) == 1
                assert imported[0]["score"][0]["velocity"] == 65
            rounded = round_main_window(root)
            dropdown_checks = check_dropdown_mouse_events(root, app)
            expected_guide = (ROOT / "曲谱文件编写说明.txt").read_text(encoding="utf-8-sig")
            guide_button = next(widget for widget in descendants(root)
                                if isinstance(widget, RoundedButton) and widget.cget("text") == "曲谱格式说明")
            guide = guide_button.invoke()
            assert guide.title() == "曲谱格式说明"
            guide_text = next(widget for widget in descendants(guide) if isinstance(widget, tk.Text))
            assert guide_text.get("1.0", "end-1c") == expected_guide
            guide.destroy()
            app.progress.key_seek(round(app.plan.duration*.38, 1))
            root.update()
            user = ctypes.WinDLL("user32")
            user.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
            user.GetAncestor.restype = ctypes.c_void_p
            hwnd = user.GetAncestor(root.winfo_id(), 2)
            destination = user_root() / "artifacts"
            ImageGrab.grab(window=hwnd).save(destination / "exe-ui.png")
            report = dict(frozen=bool(getattr(sys, "frozen", False)),
                          songs=len(app.songs), notes=app.plan.stats["notes"],
                          add_files_visible=bool(app.import_button.winfo_ismapped()),
                          native_rounded_corners=rounded,
                          midi_import_persistence="passed",
                          score_format_guide="passed",
                          dropdown_mouse_events=dropdown_checks,
                          ball_scrollbar=type(app.library_scrollbar).__name__,
                          seek_selected_seconds=app.seek_seconds, played_color="#FF8099",
                          freepiano_exists=Path(app.freepiano_path.get()).is_file(),
                          floating_modules=[FloatingKeyboard.__name__, FloatingPiano.__name__])
            (destination / "exe-smoke.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            root.destroy()
        if "--playback-check" in sys.argv:
            def verify_playback():
                import json
                from piano.playback_checks import start_playback_check
                def complete(report, error):
                    from piano.paths import user_root
                    report["frozen"] = bool(getattr(sys, "frozen", False))
                    (user_root() / "artifacts/playback-check.json").write_text(
                        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
                    if error:
                        smoke_errors.append(error)
                    root.destroy()
                start_playback_check(root, app, complete)
            root.after(500, verify_playback)
        else:
            root.after(1000, verify_bundle)
    root.mainloop()
    if smoke_errors:
        raise RuntimeError(smoke_errors[0])


if __name__ == "__main__":
    try:
        main()
    except Exception:
        error = traceback.format_exc()
        from piano.paths import user_root
        (user_root() / "artifacts/startup-error.txt").write_text(error, encoding="utf-8")
        if "--smoke-test" in sys.argv or "--playback-check" in sys.argv:
            raise SystemExit(1)
        if os.name == "nt":
            ctypes.windll.user32.MessageBoxW(0, "启动失败，详情已写入 artifacts/startup-error.txt。\n\n" + error[-1200:], "GPT 钢琴演奏", 0x10)
        else:
            raise
