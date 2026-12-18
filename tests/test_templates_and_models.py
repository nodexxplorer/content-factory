from datetime import date
import template_select as ts
from model_select import resolve_configured_model


def _dir(tmp_path, names):
    for n in names:
        (tmp_path / f"carousel_{n}.html").write_text("x")
    return tmp_path


def test_list_names(tmp_path):
    d = _dir(tmp_path, ["slide", "bold"])
    assert ts.list_templates(d) == ["bold", "slide"]


def test_rotation_by_day_alternates(tmp_path, monkeypatch):
    d = _dir(tmp_path, ["a", "b"])
    for k in ("CAROUSEL_TEMPLATE", "CAROUSEL_TEMPLATES", "CAROUSEL_ROTATE_EVERY"):
        monkeypatch.delenv(k, raising=False)
    x = ts.choose_template("s", date(2026, 12, 18), d)
    y = ts.choose_template("s", date(2026, 12, 19), d)
    assert {x, y} == {"a", "b"}
    assert x == ts.choose_template("s", date(2026, 12, 18), d)


def test_forced_and_unknown(tmp_path, monkeypatch):
    d = _dir(tmp_path, ["a", "b"])
    monkeypatch.setenv("CAROUSEL_TEMPLATE", "b")
    assert ts.choose_template("s", date(2026, 1, 1), d) == "b"
    monkeypatch.setenv("CAROUSEL_TEMPLATE", "nope")
    assert ts.choose_template("s", date(2026, 1, 1), d) in {"a", "b"}


def test_allowlist(tmp_path, monkeypatch):
    d = _dir(tmp_path, ["a", "b", "c"])
    monkeypatch.delenv("CAROUSEL_TEMPLATE", raising=False)
    monkeypatch.setenv("CAROUSEL_TEMPLATES", "c")
    assert ts.choose_template("s", date(2026, 1, 1), d) == "c"


def test_model_resolution():
    avail = ["gemini-2.5-flash", "gemini-3.5-flash-lite"]
    assert resolve_configured_model("models/gemini-2.5-flash", avail)[0] == "gemini-2.5-flash"
    assert resolve_configured_model("Gemini 3.5 Flash Lite", avail)[0] == "gemini-3.5-flash-lite"
    mid, warn = resolve_configured_model("gemini-9-ultra", avail)
    assert mid == "" and warn
