import pytest

from icon import COLORS, make_icon


def test_icon_is_square_rgba():
    image = make_icon("idle")
    assert image.size == (64, 64)
    assert image.mode == "RGBA"


def test_each_state_uses_its_own_color():
    for state, color in COLORS.items():
        assert make_icon(state).getpixel((32, 20))[:3] == color


def test_hotkey_is_ignored_while_paused(monkeypatch):
    pytest.importorskip("winsound", reason="dictado.py runs on Windows only")
    import dictado

    dictation = dictado.Dictation(model=None)
    monkeypatch.setattr(dictation, "_start", lambda: (_ for _ in ()).throw(AssertionError("must not record")))
    dictation.paused = True
    dictation.toggle()
    assert dictation.stream is None


def test_engine_is_stopped_when_startup_fails_after_it_started(monkeypatch):
    pytest.importorskip("winsound", reason="dictado.py runs on Windows only")
    import dictado

    stopped = []

    class FakeServer:
        backend, threads = "CPU", 1

        def stop(self):
            stopped.append(True)

    class FakeIcon:
        visible = False

        def stop(self):
            pass

    monkeypatch.setattr(dictado, "start_engine", lambda *_: FakeServer())
    monkeypatch.setattr(dictado.sd, "query_devices", lambda **_: (_ for _ in ()).throw(OSError("no mic")))
    dictation = dictado.Dictation(model=None)
    dictado.load_engine(FakeIcon(), dictation, lambda _state: None)
    assert stopped == [True]
