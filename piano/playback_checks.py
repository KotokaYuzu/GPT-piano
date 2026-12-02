"""Explicit opt-in integration check using the real FreePiano transport."""
import json
from pathlib import Path
import time
import traceback


def start_playback_check(root, app, complete):
    """Check failure recovery, song start/stop and a full diagnostic playback."""
    original_exe = app.freepiano_path.get()
    app.save_settings = lambda: None
    app.delay.set("2")
    deadline = time.monotonic() + 120
    phase = "failure"
    report = {"passed": False, "playbacks": [], "visible_notes": False}
    failure = None

    def idle_controls():
        assert app.worker is None
        assert app.start_button.cget("state") == "normal"
        assert "开始弹奏" in app.start_button.cget("text")
        assert app.import_button.cget("state") == "normal"
        assert app.volume_box.cget("state") == "readonly"
        assert app.stop_button.cget("state") == "disabled"
        assert root.grab_current() is None

    def result():
        return json.loads((app.user_root / "artifacts/latest-run.json").read_text(encoding="utf-8"))

    def finish():
        if app.worker and app.worker.is_alive():
            root.after(50, finish)
            return
        app.freepiano_path.set(original_exe)
        complete(report, failure)

    def tick():
        nonlocal phase, failure
        try:
            if time.monotonic() > deadline:
                raise AssertionError(f"Playback check timed out: {phase}")
            if app.active_midis:
                report["visible_notes"] = True
            if phase == "failure" and app.worker is None:
                idle_controls()
                assert app.playback_error and result()["status"] == "error"
                assert app.section.get() == "演奏失败 · 可以重试"
                report["failure_recovery"] = "passed"
                app.freepiano_path.set(original_exe)
                app.start()
                phase = "song"
            elif phase == "song":
                if app.transport_started and time.perf_counter() - app.transport_started > 2:
                    app.stop()
                    phase = "song_stop"
                elif app.worker is None:
                    raise AssertionError(result())
            elif phase == "song_stop" and app.worker is None:
                idle_controls()
                run = result()
                assert run["status"] == "cancelled", run
                assert Path(run["mapping_path"]).is_file()
                assert not Path(run["mapping_path"]).is_relative_to(Path(original_exe).parent)
                report["playbacks"].append(run)
                app.start(diagnostic=True)
                phase = "diagnostic"
            elif phase == "diagnostic" and app.worker is None:
                idle_controls()
                run = result()
                assert run["status"] == "completed" and run["rendered_notes"] == 11, run
                assert run["mapping_path"] != report["playbacks"][0]["mapping_path"]
                report["playbacks"].append(run)
                assert report["visible_notes"], "No active notes reached the UI"
                report["passed"] = True
                finish()
                return
        except Exception:
            failure = traceback.format_exc()
            report["error"] = failure
            app.stop()
            finish()
            return
        root.after(30, tick)

    # A nonexistent executable fails before any input is sent to FreePiano.
    app.freepiano_path.set(str(app.user_root / "artifacts/check-missing-FreePiano.exe"))
    app.start()
    root.after(50, tick)
