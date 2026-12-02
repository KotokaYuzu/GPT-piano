"""Optional diagnostic mouse-event checks; never loaded during normal use."""

def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


def choose_with_mouse(root, box, value):
    """Exercise the event bindings rather than calling a selector callback."""
    from .chrome import RoundedButton
    assert box.cget("state") != "disabled"
    box.event_generate("<ButtonPress-1>", x=20, y=18)
    root.update()
    box.event_generate("<ButtonRelease-1>", x=20, y=18)
    root.update()
    popup = box.popup
    assert popup is not None and popup.winfo_ismapped(), "菜单未显示"
    assert popup.winfo_toplevel() is root, "菜单不在主窗口内"
    assert root.grab_current() is None, "菜单抢占了主窗口鼠标"
    x = popup.winfo_rootx()-root.winfo_rootx()
    y = popup.winfo_rooty()-root.winfo_rooty()
    assert x >= 0 and y >= 0
    assert x+popup.winfo_width() <= root.winfo_width()
    assert y+popup.winfo_height() <= root.winfo_height()
    button = next(w for w in descendants(popup) if isinstance(w, RoundedButton) and w.cget("text") == str(value))
    assert 0 <= button.winfo_rooty()-popup.winfo_rooty() < popup.winfo_height(), "待选条目不可见"
    button.event_generate("<ButtonPress-1>", x=20, y=15)
    root.update()
    button.event_generate("<ButtonRelease-1>", x=20, y=15)
    root.update()
    assert box.get() == str(value), "点击选项后值未改变"
    assert box.popup is None and root.grab_current() is None


def check_dropdown_mouse_events(root, app):
    """Check all five dropdowns and restore every original setting in memory."""
    boxes = [("volume", app.volume_box, "80"), ("transpose", app.transpose_box, "-11"),
             ("delay", app.delay_box, "3"),
             ("section", app.section_box, app.section_box["values"][1]),
             ("edition", app.edition_box, app.edition_box["values"][-1])]
    variables = (app.volume, app.transpose, app.delay, app.edition)
    original = [v.get() for v in variables]
    results = {}
    try:
        for name, box, value in boxes:
            choose_with_mouse(root, box, value)
            results[name] = "passed"
        assert "3 秒" in app.start_button.cget("text")
        # A click elsewhere dismisses the popup and leaves other controls usable.
        app.volume_box.event_generate("<ButtonPress-1>", x=20, y=18)
        root.update()
        assert app.volume_box.popup is not None
        app.title_label.event_generate("<ButtonPress-1>", x=5, y=5)
        root.update()
        assert app.volume_box.popup is None and root.grab_current() is None
        results["outside_dismiss"] = "passed"
    finally:
        for _, box, _ in boxes:
            box.close_popup()
        for variable, value in zip(variables, original):
            variable.set(value)
        app.select_song(app.song)
        root.update()
    return results
