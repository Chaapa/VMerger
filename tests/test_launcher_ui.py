"""Run the real Tk widgets without opening a browser, starting services or changing the clipboard."""

import gc
import sys
import time
from unittest.mock import Mock

import pytest

from scripts import launcher, native

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop launcher")


@pytest.fixture(scope="module", autouse=True)
def collect_tk_on_owner_thread():
    yield
    # Tk callbacks can retain cycles after destroy(). Release them here before
    # a later API test triggers garbage collection on a worker thread.
    gc.collect()


@pytest.fixture(scope="session")
def tk_interpreters():
    # Other tests start API workers after the launcher windows are destroyed.
    # A test report can still hold a Tcl callback until a later GC cycle.
    # Keep the last interpreter reference on this thread until workers stop.
    interpreters = []
    yield interpreters
    gc.collect()
    interpreters.clear()


@pytest.fixture
def window(monkeypatch, capsys, tk_interpreters):
    from scripts import launcher_ui

    # Tcl opens its initialization scripts against the process's standard Windows handles.
    with capsys.disabled():
        root = launcher_ui.create_window()
    tk_interpreters.append(root.tk)
    root.withdraw()
    errors = []
    root.report_callback_exception = lambda _type, value, _tb: errors.append(value)
    monkeypatch.setattr(launcher_ui, "create_window", lambda: root)
    yield root
    root.destroy()
    assert not errors


@pytest.mark.parametrize("scale", [1, 1.25, 1.5, 2])
def test_modes_stages_routing_and_details(window, tmp_path, scale):
    from scripts.launcher_ui import LauncherView

    window.tk.call("tk", "scaling", scale * 96 / 72)
    # Use a fixed test display so the host DPI and desktop resolution do not affect the assertions.
    window.winfo_screenheight = lambda: 1440
    window.winfo_screenwidth = lambda: 2560
    view = LauncherView(window, tmp_path, launcher.MODES, native.COMPONENTS, Mock(), Mock(), Mock())
    view.show("Stopped")
    assert view.mode.get() == "Local edit"
    assert view.chooser.winfo_manager()
    view._select("Cloud drafts")
    assert view.mode.get() == "Cloud drafts" and "account" in view.description["text"]
    view._select("Local edit")
    assert view.mode_button.winfo_manager()
    assert not view.details.winfo_manager() and not view.signin.winfo_manager()
    view.menu.invoke(2)
    assert view.mode.get() == "Cloud AI" and "fees" in view.description["text"]
    view.menu.invoke(3)
    assert view.mode.get() == "Whisper + Qwen" and "No API key" in view.description["text"]
    view.menu.invoke(0)
    view.show("Starting")
    view.report("Storage", "Starting")
    assert "media" in view.description["text"] and view.progress.winfo_manager()
    assert not view.mode_button.winfo_manager() and not view.primary.winfo_manager()
    view.show("Needs attention", "Check storage.")
    assert view.values["Storage"]["text"] == "Needs attention"
    assert view.details.winfo_manager() and view.primary["text"] == "Try again"
    assert "launcher.log" in view.error_log["text"]
    view.show("Starting")
    view.show("Ready", "You can minimize this window while you edit.", True)
    window.update_idletasks()
    assert window.winfo_reqwidth() == round(448 * scale)
    assert not view.details.winfo_manager() and view.signin.winfo_manager()
    assert view.primary["text"] == "Open editor"
    assert not view.chooser.winfo_manager() and view.models.winfo_manager()
    view.toggle.invoke()
    window.update_idletasks()
    assert view.details.winfo_manager() and view.signin.winfo_manager()
    assert len(view.values) == 6 and window.winfo_reqheight() < 660 * scale
    view.show("Needs attention", "Stop and restart.", True)
    assert view.stop.winfo_manager() and not view.primary.winfo_manager()
    assert not view.mode_button.winfo_manager()


def test_small_display_keeps_actions_visible(window, tmp_path):
    from scripts.launcher_ui import LauncherView

    window.tk.call("tk", "scaling", 1.25 * 96 / 72)
    window.winfo_screenheight = lambda: 768
    view = LauncherView(window, tmp_path, launcher.MODES, native.COMPONENTS, Mock(), Mock(), Mock())
    view.show("Ready")
    view.toggle.invoke()
    window.update_idletasks()
    assert window.winfo_reqheight() < 700
    assert view.signin.winfo_manager() and view.details.winfo_manager()
    view.toggle.invoke()
    assert view.banner.winfo_manager()


def test_launcher_session(window, tmp_path, monkeypatch):
    from tkinter import messagebox

    from scripts import launcher_ui

    actual_view = launcher_ui.LauncherView
    views = []

    def make_view(*args):
        views.append(actual_view(*args))
        return views[-1]

    opened = Mock(return_value=True)
    clipboard = Mock()
    monkeypatch.setattr("scripts.editor_window.open_editor", opened)
    monkeypatch.setattr(window, "clipboard_clear", Mock())
    monkeypatch.setattr(window, "clipboard_append", clipboard)
    monkeypatch.setattr(launcher_ui, "LauncherView", make_view)
    monkeypatch.setattr(launcher, "ai_check", lambda _: "Example")
    monkeypatch.setattr(messagebox, "askokcancel", Mock(return_value=False))
    monkeypatch.setattr(messagebox, "askyesnocancel", Mock(side_effect=[None, False]))
    stops = []

    class ServiceStub:
        def __init__(self, data, portable, mode, report):
            self.mode, self.report = mode, report
            self.owned = {}
            self.run = data
            self.origin = "http://127.0.0.1:8000"
            self.values = {"APP_TOKEN": "test-key-only"}

        def setup(self):
            pass

        def recover(self):
            pass

        def healthy(self):
            return None

        def start(self):
            assert self.mode == "local_edit"
            self.owned["API"] = True
            for key in native.COMPONENTS:
                self.report(key, "Ready")

        def stop(self, cancel=False):
            stops.append(cancel)
            self.owned.clear()

    def wait_for(state):
        end = time.monotonic() + 5
        while views[0].state != state and time.monotonic() < end:
            window.update()
            time.sleep(0.01)
        assert views[0].state == state

    def exercise():
        view = views[0]
        view.menu.invoke(2)
        view.primary.invoke()
        wait_for("Stopped")
        messagebox.askokcancel.assert_called_once()
        opened.assert_not_called()
        view.menu.invoke(0)
        view.primary.invoke()
        wait_for("Ready")
        clipboard.assert_not_called()
        from vmerger import desktop

        assert opened.call_count == 1
        origin, ticket = opened.call_args.args
        assert origin == "http://127.0.0.1:8000" and "test-key-only" not in ticket
        monkeypatch.setenv("VMERGER_RUN_DIR", str(tmp_path))
        assert desktop.consume(ticket) and not desktop.consume(ticket)
        assert not view.recovery.winfo_manager()
        view.toggle.invoke()
        assert view.recovery.winfo_manager()
        view.copy.invoke()
        clipboard.assert_called_once_with("test-key-only")
        assert view.copy["text"] == "Copied" and "Ctrl+V" in view.hint["text"]
        view.primary.invoke()
        assert opened.call_count == 2
        assert ticket != opened.call_args.args[1]
        view.signin.invoke()
        assert opened.call_args.kwargs["browser"] is True
        view.models.invoke()
        assert opened.call_args.kwargs["models"] is True
        (tmp_path / "busy").touch()
        view.stop.invoke()
        assert view.state == "Ready" and not stops
        view.stop.invoke()
        wait_for("Stopped")
        assert stops == [True] and not view.signin.winfo_manager()
        assert "test-key-only" not in (tmp_path / "launcher.log").read_text(encoding="utf-8")

    monkeypatch.setattr(native, "Supervisor", ServiceStub)
    monkeypatch.setattr(window, "mainloop", exercise)
    launcher.gui(tmp_path, False)
