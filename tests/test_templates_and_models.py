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


def test_image_picks_first_middle_last():
    from image_gen import pick_slide_indices
    assert pick_slide_indices(8, 3) == [0, 4, 7]
    assert pick_slide_indices(8, 0) == list(range(8))
    assert pick_slide_indices(2, 3) == [0, 1]
    assert pick_slide_indices(8, 1) == [0]


def test_short_rate_limit_waits_once_then_continues(monkeypatch):
    import gemini_manager as gm
    monkeypatch.setattr(gm.time, "sleep", lambda s: None)
    n = {"c": 0}
    def fn():
        n["c"] += 1
        if n["c"] == 1:
            raise RuntimeError("429 RESOURCE_EXHAUSTED retry in 5s")
        return "ok"
    assert gm.call("text", "t", fn) == "ok" and n["c"] == 2


def test_daily_limit_marks_group_exhausted():
    import gemini_manager as gm
    import pytest
    with pytest.raises(gm.QuotaExhausted):
        gm.call("image", "slide", lambda: (_ for _ in ()).throw(RuntimeError("429 RESOURCE_EXHAUSTED PerDay")))
    with pytest.raises(gm.QuotaExhausted):
        gm.call("image", "slide", lambda: "never runs")
    assert gm.call("text", "t", lambda: "text still works") == "text still works"


def test_retired_model_does_not_use_a_try():
    from types import SimpleNamespace as NS
    import gemini_manager as gm
    from job_hunter.gemini_util import ask_json
    calls = []
    def gen(model, contents, config):
        calls.append(model)
        if model == "old":
            raise RuntimeError("404 NOT_FOUND. This model is no longer available to new users.")
        return NS(text='{"ok": 1}')
    client = NS(models=NS(generate_content=gen))
    assert ask_json(client, ["old", "m1", "m2"], "p", grounded=False) == {"ok": 1}
    assert calls == ["old", "m1"]
    ask_json(client, ["old", "m1"], "p", grounded=False)
    assert calls.count("old") == 1  # not retried within the run


def test_non_tech_title_is_filtered():
    from job_hunter import matching
    from job_hunter.models import Job
    import inspect
    fields = {f for f in inspect.signature(Job).parameters}
    base = dict(job_id="1", source="remotive", title="Remote Office Assistant", company="X", url="u",
                location="Worldwide", tags=["web", "react"], description="data entry", remote=True, posted_at=None)
    job = Job(**{k: v for k, v in base.items() if k in fields})
    assert "not a technical role" in matching.hard_filter(job) or matching.hard_filter(job)


def test_budget_stops_further_calls(monkeypatch):
    import gemini_manager as gm
    import pytest
    monkeypatch.setenv("GEMINI_MIN_INTERVAL_SECONDS", "0")
    gm.set_budget("text", 2)
    assert gm.call("text", "a", lambda: 1) == 1
    assert gm.call("text", "a", lambda: 2) == 2
    with pytest.raises(gm.QuotaExhausted):
        gm.call("text", "a", lambda: 3)


def test_pacing_waits_between_text_calls(monkeypatch):
    import gemini_manager as gm
    sleeps = []
    monkeypatch.setattr(gm.time, "sleep", lambda s: sleeps.append(s))
    monkeypatch.setenv("GEMINI_MIN_INTERVAL_SECONDS", "13")
    gm.call("text", "a", lambda: 1)
    gm.call("text", "a", lambda: 1)
    assert sleeps and 0 < sleeps[0] <= 13


def test_dispatch_survives_a_crashing_platform_and_saves_progress(monkeypatch, tmp_path):
    import social_publisher as sp
    pdf = tmp_path / "a.pdf"; pdf.write_bytes(b"x")
    monkeypatch.setattr(sp, "publish_to_webhook", lambda p: {"status": "skipped"})
    monkeypatch.setattr(sp, "publish_to_linkedin", lambda **k: {"status": "published", "id": "L1"})
    monkeypatch.setattr(sp, "publish_to_instagram_carousel", lambda **k: (_ for _ in ()).throw(RuntimeError("suspended")))
    monkeypatch.setattr(sp, "publish_to_facebook_page", lambda **k: {"status": "published", "id": "F1"})
    monkeypatch.setattr(sp, "publish_to_x_thread", lambda t: {"status": "skipped"})
    saved = []
    res = sp.dispatch_asset_everywhere(
        {"pdf_path": str(pdf), "linkedin_post": "hi", "instagram_caption": "c", "x_thread": []},
        on_result=lambda r: saved.append(dict(r)),
    )
    assert res["linkedin"]["status"] == "published" and res["facebook"]["status"] == "published"
    assert res["instagram"]["status"] == "error"
    assert "linkedin" in saved[-1] and len(saved) == 5


def test_already_published_platforms_are_not_posted_again(monkeypatch, tmp_path):
    import social_publisher as sp
    calls = []
    pdf = tmp_path / "a.pdf"; pdf.write_bytes(b"x")
    monkeypatch.setattr(sp, "publish_to_webhook", lambda p: {"status": "skipped"})
    monkeypatch.setattr(sp, "publish_to_linkedin", lambda **k: calls.append("li") or {"status": "published"})
    monkeypatch.setattr(sp, "publish_to_instagram_carousel", lambda **k: {"status": "error"})
    monkeypatch.setattr(sp, "publish_to_facebook_page", lambda **k: calls.append("fb") or {"status": "published"})
    monkeypatch.setattr(sp, "publish_to_x_thread", lambda t: {"status": "skipped"})
    prev = {"linkedin": {"status": "published"}, "facebook": {"status": "published"}}
    sp.dispatch_asset_everywhere({"pdf_path": str(pdf), "linkedin_post": "x", "instagram_caption": "c"}, existing_platforms=prev)
    assert calls == []
