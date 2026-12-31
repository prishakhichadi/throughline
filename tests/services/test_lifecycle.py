import json
import sys
from pathlib import Path

from throughline.services.crash import CrashReporter, format_report, issue_url, redact
from throughline.services.hotkeys import HotkeyActions, bindings
from throughline.services.updates import is_newer, parse_release, parse_version
from throughline.settings.model import HotkeySettings


def test_version_comparison() -> None:
    assert parse_version("v1.2.3-beta") == (1, 2, 3)
    assert is_newer("0.3.0", "0.2.9")
    assert not is_newer("v0.2.0", "0.2.0")
    assert parse_release({"tag_name": "v1.0.0", "html_url": "https://x"}).version == "1.0.0"
    assert parse_release({"tag_name": "v1.0.0", "html_url": "https://x", "draft": True}) is None
    assert parse_release({}) is None


def test_crash_reports_are_redacted_and_local(tmp_path: Path) -> None:
    home = Path.home()
    assert redact(f"{home}/secret/talk.pptx") == "~/secret/talk.pptx"
    reporter = CrashReporter(tmp_path, "0.2.0")
    exc = ValueError(f"boom in {home}")
    path = reporter.record(type(exc), exc, None)
    assert path is not None
    text = path.read_text(encoding="utf-8")
    assert "Version: 0.2.0" in text
    assert str(home) not in text
    assert reporter.pending() == [path]
    assert "issues/new?" in issue_url(text)
    reporter.dismiss(path)
    assert reporter.pending() == []


def test_format_report_is_bounded() -> None:
    exc = RuntimeError("x" * 20000)
    assert len(format_report(type(exc), exc, None, "1")) <= 5000


def test_crash_hook_chains_previous(tmp_path: Path, monkeypatch) -> None:
    seen = []
    monkeypatch.setattr(sys, "excepthook", lambda *args: seen.append(args[0]))
    CrashReporter(tmp_path, "1").install()
    sys.excepthook(KeyError, KeyError("k"), None)
    assert seen == [KeyError]
    assert len(list(tmp_path.glob("*.crash.txt"))) == 1


def test_hotkey_bindings_skip_blank_and_duplicates() -> None:
    calls: list[str] = []
    actions = HotkeyActions(*(lambda n=n: calls.append(n) for n in ("t", "n", "p", "pause", "s")))
    settings = HotkeySettings(next_slide="<ctrl>+<alt>+o", skip_point="")
    mapping = bindings(settings, actions)
    assert "" not in mapping
    mapping["<ctrl>+<alt>+o"]()
    assert calls == ["t"]


class _Response:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self):  # type: ignore[no-untyped-def]
        return self

    def __exit__(self, *args: object) -> None:
        return None


def test_latest_release_reports_only_newer(monkeypatch) -> None:
    import urllib.request

    from throughline.services import updates

    body = json.dumps({"tag_name": "v9.0.0", "html_url": "https://example.test/r"}).encode()
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _Response(body))
    release = updates.latest_release("0.2.0")
    assert release is not None
    assert release.version == "9.0.0"
    assert updates.latest_release("9.0.0") is None


def test_latest_release_swallows_network_errors(monkeypatch) -> None:
    import urllib.request
    from urllib.error import URLError

    from throughline.services import updates

    def fail(*args: object, **kwargs: object) -> None:
        raise URLError("offline")

    monkeypatch.setattr(urllib.request, "urlopen", fail)
    assert updates.latest_release("0.2.0") is None
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _Response(b"[]"))
    assert updates.latest_release("0.2.0") is None


class _FakeListener:
    started = False
    stopped = False

    def __init__(self, mapping) -> None:  # type: ignore[no-untyped-def]
        if "bad" in mapping:
            raise ValueError("bad combo")
        self.mapping = mapping

    def start(self) -> None:
        _FakeListener.started = True

    def stop(self) -> None:
        _FakeListener.stopped = True


def _actions() -> HotkeyActions:
    return HotkeyActions(*(lambda: None for _ in range(5)))


def test_global_hotkeys_start_stop_and_invalid(monkeypatch) -> None:
    from pynput import keyboard

    from throughline.services import hotkeys as hotkeys_module
    from throughline.services.hotkeys import GlobalHotkeys

    # Whether this machine lets the test runner watch the keyboard is beside the point.
    monkeypatch.setattr(hotkeys_module, "keyboard_access_allowed", lambda: True)

    monkeypatch.setattr(keyboard, "GlobalHotKeys", _FakeListener)
    hotkeys = GlobalHotkeys(HotkeySettings(), _actions())
    assert hotkeys.start()
    hotkeys.stop()
    assert _FakeListener.started
    assert _FakeListener.stopped
    broken = GlobalHotkeys(HotkeySettings(toggle_overlay="bad"), _actions())
    assert not broken.start()
    assert "isn't valid" in broken.error


def test_global_hotkeys_report_unavailable_backend(monkeypatch) -> None:
    from pynput import keyboard

    from throughline.services import hotkeys as hotkeys_module
    from throughline.services.hotkeys import GlobalHotkeys

    # Whether this machine lets the test runner watch the keyboard is beside the point.
    monkeypatch.setattr(hotkeys_module, "keyboard_access_allowed", lambda: True)

    def explode(mapping):  # type: ignore[no-untyped-def]
        raise RuntimeError("no display")

    monkeypatch.setattr(keyboard, "GlobalHotKeys", explode)
    hotkeys = GlobalHotkeys(HotkeySettings(), _actions())
    assert not hotkeys.start()
    assert "aren't available" in hotkeys.error


def test_issue_url_stays_short_for_long_reports() -> None:
    assert len(issue_url("x" * 5000)) < 7000


def test_global_hotkeys_without_a_display_backend(monkeypatch) -> None:
    import builtins

    from throughline.services.hotkeys import GlobalHotkeys

    real_import = builtins.__import__

    def no_pynput(name, *args, **kwargs):  # type: ignore[no-untyped-def]
        if name.startswith("pynput"):
            raise ImportError("this platform is not supported")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_pynput)
    hotkeys = GlobalHotkeys(HotkeySettings(), _actions())
    assert not hotkeys.start()
    assert hotkeys.error == "Global hotkeys aren't available on this system."
