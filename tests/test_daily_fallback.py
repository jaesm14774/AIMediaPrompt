"""gflow 生圖失敗時改用 Krea（使用者 2026-12-13）。不碰真的 gflow/Krea。"""
from __future__ import annotations

import pytest

from daily import flow, krea, manifest, pack

from test_daily import _pack_post, _pack_round, _relaxed_simple_fill_limits, FIX, post  # noqa: F401


@pytest.fixture()
def fake_krea(monkeypatch):
    calls = []

    def generate(prompt, *, aspect, count, out_dir):
        calls.append(prompt)
        out_dir.mkdir(parents=True, exist_ok=True)
        for i in range(count):
            (out_dir / f"krea_{i}.png").write_bytes(b"png")

    monkeypatch.setattr(krea, "generate", generate)
    return calls


def test_failed_gflow_image_is_made_by_krea_and_the_post_stays_on_krea(post, monkeypatch, fake_krea):
    gflow_calls = []
    monkeypatch.setattr(flow, "_run", lambda argv: gflow_calls.append(argv) or 6)
    first = flow.generate_image(post, "a cat", count=2)
    second = flow.generate_image(post, "a cat", count=2)
    assert first["model"] == second["model"] == "krea2-turbo"
    assert len(gflow_calls) == 1  # 第二次不再白等 gflow
    data = manifest.load(post)
    assert len(data["rounds"]) == 2 and data["spent"]["images"] == 4
    assert data["image_backend"] == "krea"


def test_successful_gflow_image_never_touches_krea(post, monkeypatch, fake_krea):
    def ok(argv):
        from pathlib import Path
        (Path(argv[argv.index("--out") + 1]) / "g.png").write_bytes(b"png")
        return 0

    monkeypatch.setattr(flow, "_run", ok)
    assert flow.generate_image(post, "a cat", count=1)["model"] == "nano3"
    assert not fake_krea and "image_backend" not in manifest.load(post)


def test_reference_image_has_no_krea_fallback(post, monkeypatch, fake_krea):
    (post / "media" / "ref.png").write_bytes(b"png")
    monkeypatch.setattr(flow, "_run", lambda argv: 6)
    with pytest.raises(manifest.ManifestError, match="沒有備援"):
        flow.generate_image(post, "a cat", count=1, reference="media/ref.png")
    assert not fake_krea and manifest.load(post)["rounds"] == []


def test_both_backends_failing_records_nothing(post, monkeypatch):
    monkeypatch.setattr(flow, "_run", lambda argv: 6)
    monkeypatch.setattr(krea, "generate", lambda *a, **k: [])
    with pytest.raises(manifest.ManifestError, match="都沒有產出"):
        flow.generate_image(post, "a cat", count=1)
    data = manifest.load(post)
    assert data["rounds"] == [] and "image_backend" not in data


def test_a_pack_that_switches_midway_names_the_variants_to_redo(post, monkeypatch, fake_krea, capsys):
    _pack_post(post)
    names = [v["name"] for v in pack.status(manifest.load(post))["variants"]]

    def ok(argv):
        from pathlib import Path
        (Path(argv[argv.index("--out") + 1]) / "g.png").write_bytes(b"png")
        return 0

    monkeypatch.setattr(flow, "_run", ok)
    flow.generate_image(post, "", count=1, variant=names[0])
    monkeypatch.setattr(flow, "_run", lambda argv: 6)
    flow.generate_image(post, "", count=1, variant=names[1])
    err = capsys.readouterr().err
    assert "整包要用同一個後端" in err and names[0] in err


def test_after_switching_only_krea_images_can_pass_the_pack(post):
    _pack_post(post)
    data = manifest.load(post)
    name = data["pack"]["fills"][0]["name"]
    _pack_round(post, name)
    data = manifest.load(post)
    data["rounds"][-1]["model"] = "nano3"
    assert pack.variant_status(data, name)["passed"]
    data["image_backend"] = "krea"
    assert not pack.variant_status(data, name)["passed"]
    manifest.save(post, data)
    pack.check_can_generate(data, name, 1)  # 仍可用 Krea 重生
    _pack_round(post, name)
    assert pack.variant_status(manifest.load(post), name)["passed"]


def test_a_dropped_comfyui_connection_leaves_no_temp_folder(post, monkeypatch):
    def dropped(*args, **kwargs):
        raise ConnectionError("ComfyUI went away")

    monkeypatch.setattr(flow, "_run", lambda argv: 6)
    monkeypatch.setattr(krea, "generate", dropped)
    with pytest.raises(manifest.ManifestError, match="Krea 也失敗"):
        flow.generate_image(post, "a cat", count=1)
    assert list((post / "media").glob("_r*")) == []


def test_failed_nano3_tries_do_not_use_up_the_krea_redraws(post):
    _pack_post(post)
    name = manifest.load(post)["pack"]["fills"][0]["name"]
    for _ in range(pack.MAX_BATCHES_PER_VARIANT):
        _pack_round(post, name, hard=["off_prompt"], fixes=FIX)
    data = manifest.load(post)
    for rnd in data["rounds"]:
        rnd["model"] = "nano3"
    with pytest.raises(manifest.ManifestError, match="不要原樣重抽"):
        pack.check_can_generate(data, name, 1)
    data["image_backend"] = "krea"
    pack.check_can_generate(data, name, 1)


def test_a_busy_gflow_profile_does_not_switch_to_krea(post, monkeypatch, fake_krea):
    monkeypatch.setattr(flow, "_run", lambda argv: flow.GFLOW_SETUP_EXIT)
    with pytest.raises(manifest.ManifestError, match="未改用 Krea"):
        flow.generate_image(post, "a cat", count=1)
    assert not fake_krea and "image_backend" not in manifest.load(post)


def test_gflow_makes_candidates_one_image_per_run(post, monkeypatch, fake_krea):
    """使用者 2026-12-14：4 張候選要一張一張生（本機顯卡 8GB），不是一次要 4 張。"""
    counts = []

    def ok(argv):
        from pathlib import Path
        counts.append(argv[argv.index("--count") + 1])
        (Path(argv[argv.index("--out") + 1]) / "g.png").write_bytes(b"png")
        return 0

    monkeypatch.setattr(flow, "_run", ok)
    rnd = flow.generate_image(post, "a cat", count=4)
    assert counts == ["1", "1", "1", "1"]
    assert len(rnd["samples"]) == 4 and len(set(s["file"] for s in rnd["samples"])) == 4


def test_gflow_keeps_the_images_it_got_when_a_later_run_fails(post, monkeypatch, fake_krea):
    runs = []

    def flaky(argv):
        from pathlib import Path
        runs.append(argv)
        if len(runs) <= 2:
            (Path(argv[argv.index("--out") + 1]) / "g.png").write_bytes(b"png")
            return 0
        return 6

    monkeypatch.setattr(flow, "_run", flaky)
    rnd = flow.generate_image(post, "a cat", count=4)
    assert len(runs) == 3 and len(rnd["samples"]) == 2 and not fake_krea
