"""每日貼文流程的行為測試：只驗證使用者看得到的規則（品質閘門、預算、發布守門），不碰實作細節。"""
import json
import sys
from datetime import datetime, timedelta, timezone
from itertools import pairwise
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from daily import compose, flow, manifest, publish  # noqa: E402

GOOD = {d: 9.0 for d in manifest.DIMENSIONS}
FIX = [{"target": "template", "replace": "x", "with": "y"}]  # 退回必須附可執行的改法


@pytest.fixture()
def post(tmp_path):
    return manifest.create("demo", "Demo 貼文", date="2026-12-08", root=tmp_path)


def _round(directory, prompt="a prompt", n=2):
    data = manifest.load(directory)
    files = []
    for i in range(1, n + 1):
        f = directory / "media" / f"r{len(data['rounds']) + 1:02d}_{i}.png"
        f.write_bytes(b"x")
        files.append(f"media/{f.name}")
    rnd = manifest.add_round(data, kind="image", prompt=prompt, model="nano2", aspect="3:4", files=files)
    manifest.save(directory, data)
    return rnd["id"]


def _review_all(directory, rid, scores=GOOD, hard=()):
    data = manifest.load(directory)
    for i in range(1, len(data["rounds"][-1]["samples"]) + 1):
        manifest.record_review(data, rid, i, dict(scores), list(hard), fixes=FIX)
    manifest.save(directory, data)
    return manifest.load(directory)


def test_user_publishes_only_a_prompt_that_passed_on_every_sample(post):
    # Given 同一個 prompt 出了 2 張，且兩張都高分無硬傷
    rid = _round(post)
    data = _review_all(post, rid)
    # When 核准
    files = manifest.approve_round(data, rid)
    # Then 可發布，且 master_prompt 就是產生媒體的 prompt
    assert len(files) == 2 and data["master_prompt"] == "a prompt"
    manifest.assert_publishable(data)


def test_one_bad_sample_blocks_the_whole_round(post):
    rid = _round(post)
    data = manifest.load(post)
    manifest.record_review(data, rid, 1, dict(GOOD), [])
    manifest.record_review(data, rid, 2, dict(GOOD), ["anatomy_or_count"], fixes=FIX)
    assert data["rounds"][0]["passed"] is False
    with pytest.raises(manifest.ManifestError):
        manifest.approve_round(data, rid)


def test_high_average_cannot_hide_a_weak_dimension():
    scores = dict(GOOD, craft=6.0)
    review = manifest.score_review(scores, [])
    assert review["verdict"] == "reject"


def test_flawless_craft_cannot_buy_a_boring_concept():
    # 工藝滿分但沒有驚奇：rubric v3 的核心——創意不夠就不發
    review = manifest.score_review(dict(GOOD, wow=6.5, want_to_try=6.5, craft=9.8, prompt_fidelity=9.8), [])
    assert review["verdict"] == "reject"
    assert any(r.startswith("wow") for r in review["reasons"])


def test_wow_concept_with_minor_craft_flaws_passes():
    review = manifest.score_review({"wow": 9.0, "want_to_try": 8.5, "craft": 7.8, "prompt_fidelity": 7.6}, [])
    assert review["verdict"] == "pass"


def test_unknown_hard_fail_or_missing_dimension_is_an_error():
    with pytest.raises(manifest.ManifestError):
        manifest.score_review(dict(GOOD), ["made_up"])
    with pytest.raises(manifest.ManifestError):
        manifest.score_review({"wow": 9}, [])


def test_concept_is_abandoned_after_three_failed_prompt_versions(post):
    for i in range(manifest.MAX_REVISIONS):
        rid = _round(post, prompt=f"version {i}")
        _review_all(post, rid, hard=["off_prompt"])
    data = manifest.load(post)
    with pytest.raises(manifest.ManifestError, match="放棄"):
        manifest.check_can_generate(data, "image", "version 99", 2)
    manifest.check_can_generate(data, "image", "version 0", 2)  # 同一 prompt 重抽仍受預算管制，不算新版本


def test_image_budget_is_enforced_before_spending(post):
    data = manifest.load(post)
    data["spent"]["images"] = data["budget"]["max_images"] - 1
    with pytest.raises(manifest.ManifestError, match="預算"):
        manifest.check_can_generate(data, "image", "p", 2)


def test_tampered_master_prompt_is_refused_at_publish_time(post):
    rid = _round(post)
    data = _review_all(post, rid)
    manifest.approve_round(data, rid)
    data["master_prompt"] = "a better looking prompt that never made these images"
    with pytest.raises(manifest.ManifestError, match="不一致"):
        manifest.assert_publishable(data)


def test_retired_video_models_and_bad_aspects_never_reach_gflow(tmp_path):
    with pytest.raises(manifest.ManifestError, match="退場"):
        flow.build_video_argv("p", start_frame=tmp_path / "a.png", model="veo-fast", seconds=8, aspect="9:16",
                              resolution="360p", target=tmp_path / "o.mp4", project="")
    with pytest.raises(manifest.ManifestError):
        flow.build_image_argv("p", model="nano2", aspect="4:5", count=2, out_dir=tmp_path, reference=None, project="")


def test_x_copy_must_fit_the_weighted_limit():
    copy = {"x_text": "字" * 140, "hashtags": ["#a", "#b", "#c"]}
    with pytest.raises(manifest.ManifestError, match="加權"):
        compose.render_x(copy)
    ok = {"x_text": "字" * 100, "hashtags": ["#a", "#b", "#c"]}
    assert compose.twitter_weight(compose.render_x(ok)) <= 280


def test_simplified_chinese_is_flagged():
    assert compose.find_simplified("这个图片") == sorted({"这", "个", "图"})
    assert compose.find_simplified("這個圖片") == []


def _copy():
    return {
        "hook": "這張圖只用了一段 Prompt", "intro": "直接複製就能用", "cta": "收藏起來下次用",
        "hashtags": ["#NanoBanana2", "#AIArt", "#Prompt"], "x_text": "一段 Prompt，出一張電影感海報",
        "variations": ["換成雨夜", "換成黃昏"],
        "why_it_works": [{"clause": "rim light", "why": "輪廓發光"}] * 3,
    }


def test_copy_validation_requires_design_insights_and_traditional_chinese():
    assert compose.validate_copy(_copy()) == []
    bad = _copy()
    bad["why_it_works"] = bad["why_it_works"][:1]
    assert any("巧思" in e for e in compose.validate_copy(bad))
    bad = _copy()
    bad["intro"] = "直接复制就能用"
    assert any("簡體" in e for e in compose.validate_copy(bad))


def test_pack_copy_needs_only_hook_tags_and_x_text():
    minimal = {"hook": "🐱☕💥", "hashtags": ["#NanoBanana3", "#AIart", "#aiprompt"], "x_text": "🐱☕💥"}
    assert compose.validate_copy(minimal, pack=True) == []
    assert compose.validate_copy(minimal)  # 舊的單圖版型仍要求完整欄位
    assert any("hook" in e for e in compose.validate_copy({**minimal, "hook": "很長的說明" * 10}, pack=True))
    assert any("簡體" in e for e in compose.validate_copy({**minimal, "cta": "直接复制"}, pack=True))


def test_pack_post_is_only_hook_template_fills_and_tags():
    pk = {"slots": ["pet"], "versions": [{"id": "v1", "template": "a <pet> statue"}],
          "fills": [{"label": "🐱", "values": {"pet": "cat"}}]}
    copy = {"hook": "🐱☕💥", "intro": "不該出現的說明", "why_it_works": [{"clause": "x", "why": "y"}],
            "hashtags": ["#NanoBanana3", "#AIart", "#aiprompt"]}
    text = compose.render_facebook_pack(copy, pk)
    assert text.splitlines()[0] == "🐱☕💥" and "a <pet> statue" in text and "<pet> = cat" in text
    assert "AI-generated" in text and "不該出現的說明" not in text and "Why it works" not in text


def test_facebook_post_leads_with_hook_and_carries_the_full_prompt():
    text = compose.render_facebook(_copy(), "FULL PROMPT BODY")
    assert text.splitlines()[0].startswith("這張圖") and "FULL PROMPT BODY" in text


def test_prompt_card_holds_the_whole_prompt_or_fails_loudly(tmp_path):
    out = compose.render_prompt_card("cinematic portrait, rim light, 85mm " * 12, tmp_path / "c.png")
    assert out.is_file() and out.stat().st_size > 5_000
    with pytest.raises(manifest.ManifestError, match="放不下"):
        compose.render_prompt_card("word " * 3000, tmp_path / "too_long.png")


def _composed(post, tmp_path, monkeypatch):
    rid = _round(post)
    data = _review_all(post, rid)
    manifest.approve_round(data, rid)
    manifest.save(post, data)
    (post / "copy.json").write_text(json.dumps(_copy(), ensure_ascii=False), encoding="utf-8")
    compose.compose(post)
    monkeypatch.setattr(publish, "MEDIAOVERLOAD_ROOT", tmp_path / "mo")


def test_submit_without_the_exact_confirmation_digest_posts_nothing(post, tmp_path, monkeypatch):
    _composed(post, tmp_path, monkeypatch)
    preview = publish.run(post, mode="preview")
    with pytest.raises(manifest.ManifestError, match="--confirm"):
        publish.run(post, mode="submit", confirm="deadbeef0000")
    assert manifest.load(post)["publish"] == []
    assert len(preview["digest"]) == 12


def test_digest_changes_when_a_single_character_of_copy_changes(post, tmp_path, monkeypatch):
    _composed(post, tmp_path, monkeypatch)
    before = publish.run(post, mode="preview")["digest"]
    x = post / "out" / "x.txt"
    x.write_text(x.read_text(encoding="utf-8") + "!", encoding="utf-8")
    assert publish.run(post, mode="preview")["digest"] != before


def test_a_platform_with_an_unconfirmed_receipt_is_never_posted_twice(post, tmp_path, monkeypatch):
    _composed(post, tmp_path, monkeypatch)
    data = manifest.load(post)
    data["publish"] = [{"platform": "twitter", "status": "unconfirmed"}]
    manifest.save(post, data)
    assert publish._prior_blocks(manifest.load(post), "twitter") == "unconfirmed"
    assert publish._prior_blocks(manifest.load(post), "facebook_profile") is None


def test_a_single_sample_is_not_proof_of_a_stable_prompt(post):
    # Given gflow 只回傳一張，且它拿高分
    rid = _round(post, n=1)
    data = _review_all(post, rid)
    # Then 不能核准：一張可能是運氣
    with pytest.raises(manifest.ManifestError, match="補抽"):
        manifest.approve_round(data, rid)


def test_a_top_up_sample_of_the_same_prompt_completes_the_proof(post):
    rid = _round(post, prompt="same", n=1)
    _review_all(post, rid)
    rid2 = _round(post, prompt="same", n=1)  # 補抽
    data = manifest.load(post)
    manifest.record_review(data, rid2, 1, dict(GOOD), [])
    files = manifest.approve_round(data, rid2)
    assert len(files) == 2
    manifest.assert_publishable(data)


def test_a_failed_top_up_sample_sinks_the_prompt(post):
    rid = _round(post, prompt="same", n=1)
    _review_all(post, rid)
    rid2 = _round(post, prompt="same", n=1)
    data = manifest.load(post)
    manifest.record_review(data, rid2, 1, dict(GOOD), ["anatomy_or_count"], fixes=FIX)
    with pytest.raises(manifest.ManifestError):
        manifest.approve_round(data, rid2)


# ---- 模板包（template pack）----
from daily import pack  # noqa: E402


@pytest.fixture(autouse=True)
def _relaxed_simple_fill_limits(request, monkeypatch):
    """既有測試用 4 格模板；輕鬆填限制由專屬測試以真實門檻驗證。"""
    if "simple_fill" not in request.node.name:
        monkeypatch.setattr(pack, "MAX_SLOTS", 99)
        monkeypatch.setattr(pack, "MAX_FILL_CHARS", 999)

TEMPLATE = "A macro photo of <vessel>. <sea> is a calm ocean and <sun> rises at the horizon. Background: <backdrop>."


def _fills(n=4):
    return [{"name": f"f{i}", "label": f"填空{i}",
             "values": {"vessel": f"bowl {i}", "sea": f"soup {i}", "sun": f"egg {i}", "backdrop": "linen"}}
            for i in range(1, n + 1)]


def _pack_post(post, n=4, kind="image"):
    data = manifest.load(post)
    pack.init(data, TEMPLATE, _fills(n), kind=kind)
    manifest.save(post, data)
    return post


def _pack_round(post, name, scores=GOOD, hard=(), fixes=None):
    """模擬生成一張該變體的圖並登記審核（不碰 gflow/Krea）。"""
    data = manifest.load(post)
    prompt = pack.check_can_generate(data, name, 1)
    n = len(data["rounds"]) + 1
    f = f"media/r{n:02d}_1.png"
    (post / f).write_bytes(b"png")
    rnd = manifest.add_round(data, kind="image", prompt=prompt, model="krea2-turbo", aspect="3:4", files=[f],
                             extra={"variant": name, "template_version": pack.current_version(data)["id"]})
    manifest.record_review(data, rnd["id"], 1, dict(scores), list(hard), fixes=fixes)
    manifest.save(post, data)
    return f


def test_variant_prompts_are_rendered_from_the_template_never_handwritten(post):
    _pack_post(post)
    data = manifest.load(post)
    assert pack.variant_prompt(data, "f2") == (
        "A macro photo of bowl 2. soup 2 is a calm ocean and egg 2 rises at the horizon. Background: linen.")
    with pytest.raises(manifest.ManifestError):
        pack.render(TEMPLATE, {"vessel": "x", "sea": "y", "sun": "z"})  # 缺 backdrop
    with pytest.raises(manifest.ManifestError):
        pack.render(TEMPLATE, {"vessel": "<sea>", "sea": "y", "sun": "z", "backdrop": "w"})


def test_a_pack_needs_at_least_four_fills(post):
    data = manifest.load(post)
    with pytest.raises(manifest.ManifestError):
        pack.init(data, TEMPLATE, _fills(3))


def test_pack_is_approved_only_when_all_four_variants_pass(post):
    _pack_post(post)
    for name in ("f1", "f2", "f3"):
        _pack_round(post, name)
    data = manifest.load(post)
    with pytest.raises(manifest.ManifestError):
        pack.approve(data)
    _pack_round(post, "f4")
    data = manifest.load(post)
    files = pack.approve(data)
    assert len(files) == 4 and data["approved_round"] == "pack:v1"
    manifest.assert_publishable(data)  # 不丟錯


def test_a_hard_fail_in_one_variant_blocks_the_pack(post):
    _pack_post(post)
    for name in ("f1", "f2", "f3"):
        _pack_round(post, name)
    _pack_round(post, "f4", hard=["garbled_text"], fixes=FIX)
    data = manifest.load(post)
    assert not pack.status(data)["passed"]
    with pytest.raises(manifest.ManifestError):
        pack.approve(data)


def test_a_rejection_without_an_executable_fix_is_not_accepted(post):
    _pack_post(post)
    with pytest.raises(manifest.ManifestError):
        _pack_round(post, "f1", scores=dict(GOOD, wow=3.0), fixes=[])


def test_fix_targets_must_name_template_or_a_fill(post):
    with pytest.raises(manifest.ManifestError):
        manifest.validate_fixes([{"target": "somewhere", "replace": "a", "with": "b"}])


def test_editing_a_fill_changes_only_that_variants_prompt_and_is_capped(post):
    _pack_post(post)
    data = manifest.load(post)
    before = {n: pack.variant_prompt(data, n) for n in ("f1", "f2")}
    pack.edit_fill(data, "f1", {"sun": "a golden yolk"})
    assert pack.variant_prompt(data, "f1") != before["f1"]
    assert pack.variant_prompt(data, "f2") == before["f2"]
    pack.edit_fill(data, "f1", {"sun": "a bigger yolk"})
    with pytest.raises(manifest.ManifestError):
        pack.edit_fill(data, "f1", {"sun": "third time"})


def test_new_template_version_regenerates_everything_and_is_capped(post):
    _pack_post(post)
    for name in ("f1", "f2", "f3", "f4"):
        _pack_round(post, name)
    data = manifest.load(post)
    pack.approve(data)
    pack.new_version(data, TEMPLATE + " Soft light.")
    assert not pack.status(data)["passed"]  # 舊版樣本不算數
    with pytest.raises(manifest.ManifestError):
        manifest.assert_publishable(data)  # 核准後改模板：禁止發布
    pack.new_version(data, TEMPLATE + " Soft light. Sharp.")
    with pytest.raises(manifest.ManifestError):
        pack.new_version(data, TEMPLATE + " third")
    with pytest.raises(manifest.ManifestError):
        pack.new_version(data, "A macro photo of <vessel>.")  # 空格集合必須一致


# ---- Discord 審核閘門（不連線，只測決策邏輯）----
from daily import discord_review as dr  # noqa: E402

ALLOWED = {"111"}


def _pack_copy():
    c = _copy()
    c["hashtags"] = ["#Krea2", "#AIArt", "#Prompt"]
    c["slot_hints"] = {k: f"說明 {k}" for k in ("vessel", "sea", "sun", "backdrop")}
    return c


def _sent_pack(post, tmp_path, monkeypatch):
    _pack_post(post)
    for name in ("f1", "f2", "f3", "f4"):
        _pack_round(post, name)
    data = manifest.load(post)
    pack.approve(data)
    manifest.save(post, data)
    (post / "copy.json").write_text(json.dumps(_pack_copy(), ensure_ascii=False), encoding="utf-8")
    compose.compose(post)
    monkeypatch.setattr(publish, "MEDIAOVERLOAD_ROOT", tmp_path / "mo")
    digest = publish.plan(post)["digest"]
    dr.mark_sent(post, digest=digest, message_id=1, channel_id=2)
    return digest


class Spy:
    def __init__(self):
        self.calls = []

    def __call__(self, directory, *, mode, confirm):
        self.calls.append((mode, confirm))
        return {"digest": confirm, "receipts": [{"platform": "facebook_profile", "status": "published"},
                                                {"platform": "twitter", "status": "published"}]}


def test_pack_compose_gives_fb_four_images_plus_card_and_x_three_plus_card(post, tmp_path, monkeypatch):
    _sent_pack(post, tmp_path, monkeypatch)
    comp = manifest.load(post)["composed"]
    assert len(comp["facebook_profile"]["media"]) == 5 and comp["facebook_profile"]["media"][-1].endswith("card.png")
    assert len(comp["twitter"]["media"]) == 4
    fb = (post / "out" / "facebook.txt").read_text(encoding="utf-8")
    assert "<vessel>" in fb and fb.count("【填空") == 4 and "<vessel> = bowl 3" in fb


def test_pack_composes_and_verifies_from_minimal_copy(post, tmp_path, monkeypatch):
    _sent_pack(post, tmp_path, monkeypatch)
    minimal = {"hook": "🐱☕💥", "hashtags": ["#Krea2", "#AIart", "#aiprompt"], "x_text": "🐱☕💥"}
    (post / "copy.json").write_text(json.dumps(minimal, ensure_ascii=False), encoding="utf-8")
    compose.compose(post)
    fb = (post / "out" / "facebook.txt").read_text(encoding="utf-8")
    assert len(pack.verify(manifest.load(post), fb)) == 4 and "Why it works" not in fb


def test_accept_by_an_allowed_reviewer_publishes_with_the_exact_digest(post, tmp_path, monkeypatch):
    digest = _sent_pack(post, tmp_path, monkeypatch)
    spy = Spy()
    result = dr.decide(post, action=dr.ACCEPT, user_id="111", allowed=ALLOWED, button_digest=digest, publisher=spy)
    assert result["status"] == "published" and spy.calls == [("submit", digest)]
    assert manifest.load(post)["review"]["status"] == "published"


def test_unauthorized_user_cannot_publish_or_reject(post, tmp_path, monkeypatch):
    digest = _sent_pack(post, tmp_path, monkeypatch)
    spy = Spy()
    for action in (dr.ACCEPT, dr.REJECT):
        r = dr.decide(post, action=action, user_id="999", allowed=ALLOWED, button_digest=digest, publisher=spy)
        assert r["status"] == "unauthorized"
    assert spy.calls == [] and manifest.load(post)["review"]["status"] == "pending"


def test_a_second_click_never_publishes_twice(post, tmp_path, monkeypatch):
    digest = _sent_pack(post, tmp_path, monkeypatch)
    spy = Spy()
    dr.decide(post, action=dr.ACCEPT, user_id="111", allowed=ALLOWED, button_digest=digest, publisher=spy)
    again = dr.decide(post, action=dr.ACCEPT, user_id="111", allowed=ALLOWED, button_digest=digest, publisher=spy)
    assert again["ok"] is False and len(spy.calls) == 1


def test_content_changed_after_sending_blocks_the_accept(post, tmp_path, monkeypatch):
    digest = _sent_pack(post, tmp_path, monkeypatch)
    x = post / "out" / "x.txt"
    x.write_text(x.read_text(encoding="utf-8") + "!", encoding="utf-8")
    spy = Spy()
    r = dr.decide(post, action=dr.ACCEPT, user_id="111", allowed=ALLOWED, button_digest=digest, publisher=spy)
    assert r["status"] == "stale" and spy.calls == []


def test_reject_records_the_reason_and_publishes_nothing(post, tmp_path, monkeypatch):
    digest = _sent_pack(post, tmp_path, monkeypatch)
    spy = Spy()
    r = dr.decide(post, action=dr.REJECT, user_id="111", allowed=ALLOWED, button_digest=digest,
                  reason="湯圓那張不夠驚奇", publisher=spy)
    assert r["status"] == "rejected" and spy.calls == []
    assert manifest.load(post)["review"]["reason"] == "湯圓那張不夠驚奇"


def test_a_failed_publish_is_recorded_and_not_left_stuck_in_publishing(post, tmp_path, monkeypatch):
    digest = _sent_pack(post, tmp_path, monkeypatch)

    def boom(directory, *, mode, confirm):
        raise RuntimeError("bridge down")

    r = dr.decide(post, action=dr.ACCEPT, user_id="111", allowed=ALLOWED, button_digest=digest, publisher=boom)
    assert r["status"] == "failed" and manifest.load(post)["review"]["status"] == "failed"


def test_pending_reviews_are_found_again_after_a_restart(post, tmp_path, monkeypatch):
    digest = _sent_pack(post, tmp_path, monkeypatch)
    found = dr.pending_posts(post.parent)
    assert [f["digest"] for f in found] == [digest]
    assert dr.parse_custom_id(dr.custom_id(post, digest, dr.ACCEPT)) == (post.name, digest, dr.ACCEPT)


def test_a_variant_that_never_works_can_be_swapped_but_a_passing_one_cannot(post):
    _pack_post(post)
    _pack_round(post, "f1")
    data = manifest.load(post)
    new = {"name": "g1", "label": "新題材", "values": {"vessel": "cup", "sea": "tea", "sun": "bun", "backdrop": "wood"}}
    with pytest.raises(manifest.ManifestError):
        pack.swap_variant(data, "f1", new)  # 已過關
    pack.swap_variant(data, "f2", new)
    assert [f["name"] for f in data["pack"]["fills"]] == ["f1", "g1", "f3", "f4"]
    assert data["pack"]["swapped"][0]["name"] == "f2"


# ---- hashtag 必須包含實際使用的模型 ----
def test_model_hashtag_is_required_and_must_be_in_the_first_three(post, tmp_path, monkeypatch):
    _sent_pack(post, tmp_path, monkeypatch)
    data = manifest.load(post)
    for r in data["rounds"]:
        r["model"] = "mystery-model"
    manifest.save(post, data)
    with pytest.raises(manifest.ManifestError, match="未知的生圖模型"):
        compose.required_model_tags(manifest.load(post))
    c = _pack_copy()
    c["hashtags"] = ["#AIArt", "#Prompt", "#Midjourney"]
    assert compose.check_model_tags(c, ["#Krea2"])  # 缺
    c["hashtags"] = ["#a", "#b", "#c", "#Krea2"]
    assert any("前 3" in e for e in compose.check_model_tags(c, ["#Krea2"]))
    c["hashtags"] = ["#krea2", "#b", "#c"]
    assert compose.check_model_tags(c, ["#Krea2"]) == []


def test_compose_refuses_copy_without_the_model_tag(post, tmp_path, monkeypatch):
    _sent_pack(post, tmp_path, monkeypatch)
    bad = _pack_copy()
    bad["hashtags"] = ["#AIArt", "#Prompt", "#Midjourney"]
    (post / "copy.json").write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(manifest.ManifestError, match="Krea2"):
        compose.compose(post)
    c = _pack_copy()
    (post / "copy.json").write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")
    compose.compose(post)
    assert "#Krea2" in (post / "out" / "x.txt").read_text(encoding="utf-8")


def test_every_published_image_must_come_from_the_public_template_and_fills(post, tmp_path, monkeypatch):
    _sent_pack(post, tmp_path, monkeypatch)
    data = manifest.load(post)
    fb = (post / "out" / "facebook.txt").read_text(encoding="utf-8")
    assert len(pack.verify(data, fb)) == 4
    # 私下改了某張圖的 prompt（與公開模板+填空不符）→ 必須擋下
    data["rounds"][0]["prompt"] += " secretly add dramatic lighting"
    with pytest.raises(manifest.ManifestError):
        pack.verify(data, fb)


def test_post_text_must_contain_the_template_and_every_fill_verbatim(post, tmp_path, monkeypatch):
    _sent_pack(post, tmp_path, monkeypatch)
    data = manifest.load(post)
    fb = (post / "out" / "facebook.txt").read_text(encoding="utf-8")
    with pytest.raises(manifest.ManifestError, match="模板"):
        pack.verify(data, fb.replace(TEMPLATE, "something else"))
    with pytest.raises(manifest.ManifestError, match="填空"):
        pack.verify(data, fb.replace("<sea> = soup 2", "<sea> = soup two"))


def test_a_published_post_can_never_be_recomposed_or_resent_for_review(post, tmp_path, monkeypatch):
    _sent_pack(post, tmp_path, monkeypatch)
    data = manifest.load(post)
    data["publish"] = [{"platform": k, "status": "published"} for k in publish.default_platforms(data)]
    manifest.save(post, data)
    with pytest.raises(manifest.ManifestError, match="已經發布"):
        compose.compose(post)
    with pytest.raises(dr.ReviewError):
        dr.mark_sent(post, digest="abc", message_id=1, channel_id=2)
    with pytest.raises(dr.ReviewError):
        dr.review_message(post)


# ---- 社團發文（Group A等）：與個人專頁同一份文案與圖序、每個社團獨立收據 ----

def test_group_post_is_the_profile_post_except_the_last_image_is_the_group_formula_card(post, tmp_path, monkeypatch):
    _sent_pack(post, tmp_path, monkeypatch)
    composed = manifest.load(post)["composed"]
    profile = composed["facebook_profile"]["media"]
    assert profile[-1] == "card/prompt_card.png"
    for key in publish.GROUPS:
        assert composed[key]["media"] == profile[:-1] + ["card/group_card.png"]
        assert (post / "card" / "group_card.png").is_file()
    group = (post / "out" / "group.txt").read_text(encoding="utf-8")
    assert group == (post / "out" / "facebook.txt").read_text(encoding="utf-8")


def test_group_caption_rejects_links():
    assert compose.render_group("模板在內文。") == "模板在內文。"
    for text in ("看更多 https://example.com", "更多在 mysite.com 喔"):
        with pytest.raises(manifest.ManifestError, match="連結"):
            compose.render_group(text)


def test_each_group_has_its_own_filename_safe_key_and_is_part_of_the_digest(post, tmp_path, monkeypatch):
    _sent_pack(post, tmp_path, monkeypatch)
    built = publish.plan(post)
    for key, group in publish.GROUPS.items():
        assert ":" not in key and key in built["platforms"]
        assert built["platforms"][key]["group_id"] == group["id"] and group["id"].isdigit()
        assert Path(built["platforms"][key]["media"][-1]).name == f"{key}_group_card.png"
    before = built["digest"]
    g = post / "out" / "group.txt"
    g.write_text(g.read_text(encoding="utf-8") + "!", encoding="utf-8")
    assert publish.plan(post)["digest"] != before


def test_a_post_composed_before_groups_existed_goes_to_x_only_until_groups_are_added(post, tmp_path, monkeypatch):
    _sent_pack(post, tmp_path, monkeypatch)
    data = manifest.load(post)
    for key in publish.GROUPS:
        del data["composed"][key]
    manifest.save(post, data)
    assert set(publish.plan(post)["platforms"]) == {"twitter"}
    with pytest.raises(manifest.ManifestError, match="compose"):
        publish.plan(post, ("fbgroup_1000000000000001",))
    compose.compose_groups(post)  # 可以只補社團版
    assert set(publish.plan(post)["platforms"]) == {"facebook_profile", "twitter", *publish.GROUPS}


def _fake_bridge(monkeypatch, calls, fail=()):
    def fake_post(platform, item, submit):
        calls.append((platform, item.get("group_id"), submit))
        status = "unconfirmed" if platform in fail else "published"
        return {"platform": platform, "status": status, "verified": status == "published"}
    monkeypatch.setattr(publish, "_post", fake_post)


def _approved_in_discord(post, digest):
    """模擬按鈕回呼搶占後的狀態：只有這個狀態 submit 才會動。"""
    data = manifest.load(post)
    data["review"] = {"status": "publishing", "digest": digest}
    manifest.save(post, data)


def test_submit_is_refused_without_a_matching_discord_approval(post, tmp_path, monkeypatch):
    _sent_pack(post, tmp_path, monkeypatch)
    calls = []
    _fake_bridge(monkeypatch, calls)
    digest = publish.plan(post)["digest"]
    for review in ({}, {"status": "pending", "digest": digest}, {"status": "publishing", "digest": "0" * 12}):
        data = manifest.load(post)
        data["review"] = review
        manifest.save(post, data)
        with pytest.raises(manifest.ManifestError, match="Discord"):
            publish.run(post, mode="submit", confirm=digest)
    assert calls == []


def test_submit_spaces_groups_apart_and_keeps_group_receipts_independent(post, tmp_path, monkeypatch):
    digest = _sent_pack(post, tmp_path, monkeypatch)
    calls, naps = [], []
    _fake_bridge(monkeypatch, calls)
    monkeypatch.setattr(publish, "LEDGER", tmp_path / "ledger.jsonl")
    _approved_in_discord(post, digest)
    result = publish.run(post, mode="submit", confirm=digest, sleep=naps.append)
    assert [c[0] for c in calls] == ["facebook_profile", "twitter", *publish.GROUPS]
    assert [c[1] for c in calls[2:]] == [g["id"] for g in publish.GROUPS.values()]  # 各社團拿到自己的 id
    assert len(naps) == len(publish.GROUPS) - 1  # 第一個社團不用等，之後每個都隔開
    assert all(publish.GROUP_GAP_SECONDS - 5 <= n <= publish.GROUP_GAP_SECONDS for n in naps)
    assert {r["platform"] for r in result["receipts"]} == {"facebook_profile", "twitter", *publish.GROUPS}
    data = manifest.load(post)  # 其中一個社團有收據，不會擋另一個社團
    assert publish._prior_blocks(data, "fbgroup_1000000000000001") == "published"
    assert publish._prior_blocks({"publish": [data["publish"][2]]}, "fbgroup_1000000000000002") is None


def test_submit_holds_a_lock_so_two_approved_posts_cannot_post_at_the_same_time(post, tmp_path, monkeypatch):
    digest = _sent_pack(post, tmp_path, monkeypatch)
    held = []
    monkeypatch.setattr(publish, "_post", lambda platform, item, submit: held.append(publish._SUBMIT_LOCK.locked())
                        or {"platform": platform, "status": "published", "verified": True})
    monkeypatch.setattr(publish, "LEDGER", tmp_path / "ledger.jsonl")
    _approved_in_discord(post, digest)
    publish.run(post, mode="submit", confirm=digest, sleep=lambda s: None)
    assert held and all(held) and not publish._SUBMIT_LOCK.locked()


def test_group_gap_also_applies_across_posts(post, tmp_path, monkeypatch):
    digest = _sent_pack(post, tmp_path, monkeypatch)
    calls, naps = [], []
    _fake_bridge(monkeypatch, calls)
    ledger = tmp_path / "ledger.jsonl"
    monkeypatch.setattr(publish, "LEDGER", ledger)
    ledger.write_text(json.dumps({"post": "earlier", "platform": "fbgroup_1000000000000002", "status": "published",
                                  "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}) + "\n", encoding="utf-8")
    _approved_in_discord(post, digest)
    publish.run(post, mode="submit", confirm=digest, sleep=naps.append)
    assert naps and naps[0] > publish.GROUP_GAP_SECONDS - 5  # 另一則貼文剛發過社團：第一個社團也要等


def test_an_unconfirmed_group_post_is_never_retried(post, tmp_path, monkeypatch):
    digest = _sent_pack(post, tmp_path, monkeypatch)
    calls = []
    _fake_bridge(monkeypatch, calls, fail={"fbgroup_1000000000000001"})
    monkeypatch.setattr(publish, "LEDGER", tmp_path / "ledger.jsonl")
    _approved_in_discord(post, digest)
    publish.run(post, mode="submit", confirm=digest, sleep=lambda s: None)
    again = publish.run(post, mode="submit", confirm=digest, sleep=lambda s: None)
    assert all(r["status"] == "skipped" for r in again["receipts"])  # 全部已有收據，一個都不重發
    assert len(calls) == 2 + len(publish.GROUPS)


def test_the_daily_group_cap_stops_a_group_and_is_reported_as_not_posted(post, tmp_path, monkeypatch):
    digest = _sent_pack(post, tmp_path, monkeypatch)
    calls = []
    _fake_bridge(monkeypatch, calls)
    ledger = tmp_path / "ledger.jsonl"
    monkeypatch.setattr(publish, "LEDGER", ledger)
    old = datetime(2020, 1, 1, tzinfo=timezone.utc).isoformat(timespec="seconds")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = [{"post": "x", "platform": "fbgroup_1000000000000002", "status": "published", "at": now}] * publish.GROUP_DAILY_LIMIT
    rows.append({"post": "x", "platform": "fbgroup_1000000000000001", "status": "published", "at": old})
    ledger.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    _approved_in_discord(post, digest)
    result = publish.run(post, mode="submit", confirm=digest, sleep=lambda s: None)
    by = {r["platform"]: r["status"] for r in result["receipts"]}
    assert by["fbgroup_1000000000000002"] == "deferred" and by["fbgroup_1000000000000001"] == "published"
    assert "fbgroup_1000000000000002" not in [c[0] for c in calls]
    assert not [r for r in manifest.load(post)["publish"] if r["platform"] == "fbgroup_1000000000000002"]


def test_the_bridge_payload_names_the_group_and_unreadable_replies_become_unconfirmed(monkeypatch):
    sent = []

    class Resp:
        def __init__(self, status, body, text=""):
            self.status_code, self._body, self.text = status, body, text or str(body)

        def json(self):
            if isinstance(self._body, Exception):
                raise self._body
            return self._body

    monkeypatch.setattr(publish.requests, "get", lambda *a, **k: Resp(200, {"ok": True}))
    replies = iter([Resp(200, {"ok": True, "receipt": {"platform": "facebook_group", "status": "published"}}),
                    Resp(200, ValueError("not json"), "<html>"), Resp(200, {"ok": True}),
                    Resp(500, {"ok": False, "error": "boom"}), Resp(400, {"ok": False, "error": "bad"})])
    monkeypatch.setattr(publish.requests, "post", lambda url, **k: (sent.append(k["json"]), next(replies))[1])
    item = {"caption": "c", "media": ["m.png"], "group_id": "1000000000000001"}
    receipt = publish._post("fbgroup_1000000000000001", item, submit=True)
    assert sent[0]["platform"] == "facebook_group" and sent[0]["group_id"] == "1000000000000001"
    assert receipt["platform"] == "fbgroup_1000000000000001"  # 收據用我們的鍵
    assert publish._post("fbgroup_1000000000000001", item, submit=True)["status"] == "unconfirmed"  # 非 JSON
    assert publish._post("fbgroup_1000000000000001", item, submit=True)["status"] == "unconfirmed"  # 缺 receipt
    assert publish._post("fbgroup_1000000000000001", item, submit=True)["status"] == "unconfirmed"  # 500 可能已發
    assert publish._post("fbgroup_1000000000000001", item, submit=True)["status"] == "failed"  # 400 明確失敗


def test_a_post_already_on_profile_and_x_is_never_backfilled_to_groups(post, tmp_path, monkeypatch):
    digest = _sent_pack(post, tmp_path, monkeypatch)
    data = manifest.load(post)
    data["publish"] = [{"platform": "facebook_profile", "status": "published"},
                       {"platform": "twitter", "status": "published"}]
    manifest.save(post, data)
    assert publish.default_platforms(data) == publish.PLATFORMS  # 社團版有 compose 也不補發
    assert publish.remaining_platforms(data) == ()
    assert set(publish.plan(post)["platforms"]) == set(publish.PLATFORMS)
    with pytest.raises(dr.ReviewError, match="不補發"):
        dr.review_message(post)
    with pytest.raises(dr.ReviewError, match="不補發"):
        dr.mark_sent(post, digest=digest, message_id=3, channel_id=4)


def test_after_a_post_is_out_only_the_groups_it_already_tried_can_be_retried(post, tmp_path, monkeypatch):
    _sent_pack(post, tmp_path, monkeypatch)
    done, failed, *never_tried = publish.GROUPS
    data = manifest.load(post)
    data["publish"] = [{"platform": "facebook_profile", "status": "published"},
                       {"platform": "twitter", "status": "published"},
                       {"platform": done, "status": "published"},
                       {"platform": failed, "status": "failed"}]
    manifest.save(post, data)
    assert never_tried
    assert publish.default_platforms(data) == (*publish.PLATFORMS, done, failed)
    assert publish.remaining_platforms(data) == (failed,)
    msg = dr.review_message(post)
    assert "已發過、會略過" in msg["content"]
    assert f"按 ✅ 會立刻發到：{publish.GROUPS[failed]['short']}；" in msg["content"]


def test_a_group_rule_problem_never_breaks_the_x_post(post, tmp_path, monkeypatch):
    _sent_pack(post, tmp_path, monkeypatch)
    bad = _pack_copy()
    bad["cta"] = "詳見 https://example.com 喔"
    (post / "copy.json").write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    result = compose.compose(post)
    assert "連結" in result["group_warning"]
    data = manifest.load(post)
    assert not [k for k in data["composed"] if k.startswith("fbgroup_")] and not (post / "out" / "group.txt").exists()
    assert (post / "out" / "x.txt").is_file() and set(publish.plan(post)["platforms"]) == {"twitter"}
    assert "連結" in dr.review_message(post)["content"] and "社團版沒有產生" in dr.review_message(post)["content"]
    assert "不發個人 FB（這包沒有社團版）" in dr.review_message(post)["content"]


def test_discord_review_message_shows_the_group_variant_and_attaches_group_text(post, tmp_path, monkeypatch):
    _sent_pack(post, tmp_path, monkeypatch)
    msg = dr.review_message(post)
    assert "與個人 FB 相同的全文" in msg["content"] and "group.txt" in msg["content"] and "Group B" in msg["content"]
    assert [p.name for p in msg["texts"]] == ["facebook.txt", "x.txt", "group.txt"]
    assert len(msg["images"]) + len(msg["texts"]) <= 10  # Discord 一則訊息最多 10 個附件
    assert len(msg["content"]) <= 1990 and "按 ✅" in msg["content"]


def test_user_override_lets_an_ai_rejected_variant_through_and_is_disclosed(post):
    _pack_post(post)
    for name in ("f1", "f2", "f3"):
        _pack_round(post, name)
    _pack_round(post, "f4", hard=["garbled_text"], fixes=FIX)
    data = manifest.load(post)
    assert not pack.status(data)["passed"]
    with pytest.raises(manifest.ManifestError):
        pack.override(data, "f4", "r04", 1, "  ")  # 沒原因不給放行
    pack.override(data, "f4", "r04", 1, "使用者看圖認可")
    assert pack.status(data)["passed"]
    assert pack.overridden(data) == [{"name": "f4", "reason": "使用者看圖認可"}]
    review = next(r for r in data["rounds"] if r["id"] == "r04")["samples"][0]["review"]
    assert review["verdict"] == "reject" and review["hard_fails"]  # AI 的結論原樣保留
    pack.approve(data)


def test_discord_review_message_names_every_user_override_and_its_reason(post, tmp_path, monkeypatch):
    _pack_post(post)
    for name in ("f1", "f2", "f3"):
        _pack_round(post, name)
    _pack_round(post, "f4", hard=["garbled_text"], fixes=FIX)
    data = manifest.load(post)
    pack.override(data, "f4", "r04", 1, "使用者看圖認可")
    pack.approve(data)
    manifest.save(post, data)
    (post / "copy.json").write_text(json.dumps(_pack_copy(), ensure_ascii=False), encoding="utf-8")
    compose.compose(post)
    monkeypatch.setattr(publish, "MEDIAOVERLOAD_ROOT", tmp_path / "mo")
    content = dr.review_message(post)["content"]
    assert "f4" in content and "使用者指名放行" in content and "使用者看圖認可" in content


def test_simple_fill_rule_also_covers_fill_edits_and_swaps(post):
    fills = [{"name": f"v{i}", "values": {"animal": f"cat {i}"}} for i in range(4)]
    data = manifest.load(post)
    pack.init(data, "A giant <animal> asleep", fills)
    long_value = "a very long sentence describing a whole scene in detail"
    with pytest.raises(manifest.ManifestError, match="太長"):
        pack.edit_fill(data, "v0", {"animal": long_value})
    with pytest.raises(manifest.ManifestError, match="太長"):
        pack.swap_variant(data, "v1", {"name": "v9", "values": {"animal": long_value}})


def test_simple_fill_rule_rejects_many_slots_and_long_fills(post):
    fills = [{"name": f"v{i}", "values": {"animal": f"cat {i}", "place": "town"}} for i in range(4)]
    d = manifest.load(post)
    pack.init(d, "A giant <animal> asleep, tiny <place> on its back", fills)  # 2 格短詞：通過

    d2 = manifest.load(post)
    d2["pack"] = None
    many = "<a> <b> <c> <d>"
    with pytest.raises(manifest.ManifestError, match="空格太多"):
        pack.init(d2, many, [{"name": f"v{i}", "values": {k: "x" for k in "abcd"}} for i in range(4)])

    long_fills = [{"name": f"v{i}", "values": {"animal": "a very long sentence describing a whole scene in detail", "place": "town"}}
                  for i in range(4)]
    with pytest.raises(manifest.ManifestError, match="太長"):
        pack.init(d2, "A <animal> in <place>", long_fills)


# ---- 影片模板包 ----
import shutil as _shutil  # noqa: E402
import subprocess  # noqa: E402

from daily import video  # noqa: E402

MOTION = "<sun> slowly <action> out of <sea> inside <vessel> and splashes over the rim. No speech, no text."
NAMES = ("f1", "f2")  # 影片包剛好 2 組：2 張首幀 → 2 支片
ACTIONS = {name: {"action": f"move {i}"} for i, name in enumerate(NAMES, 1)}
HAS_FFMPEG = bool(_shutil.which("ffmpeg") and _shutil.which("ffprobe"))


def _frame_round(post, name, aspect="9:16"):
    """影片包的首幀：生一張、不評分（影片包不做 AI 審核），再由作者 pack-pick 選出來給使用者看。"""
    data = manifest.load(post)
    prompt = pack.check_can_generate(data, name, 1)
    n = len(data["rounds"]) + 1
    f = f"media/r{n:02d}_1.png"
    (post / f).write_bytes(b"png")
    rnd = manifest.add_round(data, kind="image", prompt=prompt, model="krea2-turbo", aspect=aspect, files=[f],
                             extra={"variant": name, "template_version": pack.current_version(data)["id"]})
    pack.human_pick(data, name, rnd["id"], 1)
    manifest.save(post, data)
    return rnd["id"]


def _accept_frames(post):
    """使用者在 Discord 接受首幀（走真正的 decide_frames，不是直接改欄位）。"""
    data = manifest.load(post)
    dr.mark_frames_sent(post, digest=dr.frames_digest(post, data), message_id=7, channel_id=8)
    r = dr.decide(post, action=dr.FRAMES_ACCEPT, user_id="111", allowed=ALLOWED,
                  button_digest=dr.frames_digest(post, manifest.load(post)),
                  publisher=lambda *a, **k: pytest.fail("首幀階段絕不能發布"))
    assert r["status"] == "frames_accepted"


def _video_pack(post, aspect="9:16", accept=True):
    """2 張首幀（使用者已接受）+ 登記動作模板 + 核准。"""
    _pack_post(post, n=2, kind="video")
    for name in NAMES:
        _frame_round(post, name, aspect)
    data = manifest.load(post)
    pack.set_motion(data, MOTION, ACTIONS)
    manifest.save(post, data)
    if accept:
        _accept_frames(post)
        data = manifest.load(post)
        pack.approve(data)
        manifest.save(post, data)


def _clip_round(post, name, content=b"mp4"):
    data = manifest.load(post)
    plan = pack.check_can_generate_clip(data, name)
    f = f"media/r{len(data['rounds']) + 1:02d}_1.mp4"
    (post / f).write_bytes(content)
    manifest.add_round(data, kind="video", prompt=plan["prompt"], model="veo-lite", aspect=plan["aspect"],
                       files=[f], reference=plan["start_frame"],
                       extra={"variant": name, "template_version": "v1",
                              "motion_version": pack.current_motion(data)["id"]})
    manifest.save(post, data)
    return f


def test_a_video_pack_has_exactly_two_fills_and_an_image_pack_never_gets_a_video(post):
    data = manifest.load(post)
    with pytest.raises(manifest.ManifestError, match="剛好 2 組"):
        pack.init(data, TEMPLATE, _fills(4), kind="video")
    _pack_post(post, n=4)  # 圖片包：4 組
    with pytest.raises(manifest.ManifestError, match="pack-init --video"):
        pack.set_motion(manifest.load(post), MOTION, ACTIONS)


def test_video_prompt_sent_to_flow_is_exactly_the_public_motion_template(post, monkeypatch):
    # Given 影片包（首幀已被使用者接受）；When 花點數生一支片段
    _video_pack(post)
    calls = []

    def fake_run(argv):
        calls.append(argv)
        Path(argv[argv.index("--out-file") + 1]).write_bytes(b"mp4")
        return 0

    monkeypatch.setattr(flow, "_run", fake_run)
    flow.generate_clip(post, "f1")
    # Then prompt 逐字等於動作模板代入填空，不偷加字；veo-lite 有 10 點上限、不帶解析度
    argv = calls[0]
    assert argv[argv.index("--initial-frame") + 2] == (
        "egg 1 slowly move 1 out of soup 1 inside bowl 1 and splashes over the rim. No speech, no text.")
    assert argv[argv.index("--max-credits") + 1] == "10"
    assert "--resolution" not in argv and "--duration" not in argv  # 這個帳號的 veo-lite 帶了會被擋


def test_credits_are_never_spent_on_a_start_frame_that_cannot_become_a_video(post):
    _video_pack(post, aspect="3:4")
    with pytest.raises(manifest.ManifestError, match="9:16"):
        pack.check_can_generate_clip(manifest.load(post), "f1")


def test_no_credits_are_spent_before_the_user_accepts_the_frames(post, monkeypatch):
    _video_pack(post, accept=False)
    monkeypatch.setattr(flow, "_run", lambda argv: pytest.fail("首幀還沒被接受，不能花點數"))
    with pytest.raises(manifest.ManifestError, match="首幀還沒經你在 Discord 接受"):
        flow.generate_clip(post, "f1")
    with pytest.raises(manifest.ManifestError, match="首幀還沒經使用者"):
        pack.approve(manifest.load(post))  # 也不能核准


def test_accepting_the_frames_unlocks_video_but_never_publishes(post):
    _video_pack(post, accept=False)
    spy = Spy()
    data = manifest.load(post)
    dr.mark_frames_sent(post, digest=dr.frames_digest(post, data), message_id=7, channel_id=8)
    assert [f["stage"] for f in dr.pending_posts(post.parent)] == ["frames"]  # 重啟後會掛回首幀按鈕
    r = dr.decide(post, action=dr.FRAMES_ACCEPT, user_id="111", allowed=ALLOWED,
                  button_digest=dr.frames_digest(post, data), publisher=spy)
    assert r["status"] == "frames_accepted" and spy.calls == []
    after = manifest.load(post)
    assert not after.get("review") and not after.get("publish")  # 沒有任何發布紀錄
    assert pack.frames_accepted(after) and pack.check_can_generate_clip(after, "f1")["aspect"] == "9:16"


def test_changing_a_frame_after_it_was_accepted_locks_the_video_again(post):
    _video_pack(post)
    data = manifest.load(post)
    _frame_round(post, "f1")  # 第 2 批：換了一張首幀（沒有重新驗證）
    data = manifest.load(post)
    assert not pack.frames_accepted(data)
    with pytest.raises(manifest.ManifestError, match="首幀還沒經你在 Discord 接受"):
        pack.check_can_generate_clip(data, "f1")


def test_rejecting_frames_needs_a_reason_and_allows_one_more_batch(post):
    _video_pack(post, accept=False)
    data = manifest.load(post)
    digest = dr.frames_digest(post, data)
    dr.mark_frames_sent(post, digest=digest, message_id=7, channel_id=8)
    before = pack.batch_allowance(data)
    r = dr.decide(post, action=dr.FRAMES_REJECT, user_id="111", allowed=ALLOWED, button_digest=digest, reason="  ")
    assert r["status"] == "reason_required"
    assert manifest.load(post)["frames_review"]["status"] == "pending"  # 沒原因就什麼都不改
    r = dr.decide(post, action=dr.FRAMES_REJECT, user_id="111", allowed=ALLOWED, button_digest=digest,
                  reason="第 2 張的小動物太小了")
    assert r["status"] == "frames_rejected"
    after = manifest.load(post)
    assert after["frames_review"]["reason"] == "第 2 張的小動物太小了" and not pack.frames_accepted(after)
    assert pack.batch_allowance(after) == before + 1  # 人退回才多給一批，不是 AI 迴圈
    pack.check_can_generate(after, "f2", 1)


def test_unauthorized_users_cannot_decide_the_frames(post):
    _video_pack(post, accept=False)
    digest = dr.frames_digest(post, manifest.load(post))
    dr.mark_frames_sent(post, digest=digest, message_id=7, channel_id=8)
    r = dr.decide(post, action=dr.FRAMES_ACCEPT, user_id="999", allowed=ALLOWED, button_digest=digest)
    assert r["status"] == "unauthorized" and manifest.load(post)["frames_review"]["status"] == "pending"


def test_the_final_rejection_also_needs_a_reason(post, tmp_path, monkeypatch):
    digest = _sent_pack(post, tmp_path, monkeypatch)
    r = dr.decide(post, action=dr.REJECT, user_id="111", allowed=ALLOWED, button_digest=digest, reason="")
    assert r["status"] == "reason_required" and manifest.load(post)["review"]["status"] == "pending"


def test_video_packs_get_no_ai_review_at_all(post):
    _video_pack(post, accept=False)
    data = manifest.load(post)
    with pytest.raises(manifest.ManifestError, match="影片包不做 AI 審核"):
        pack.check_can_review(data, data["rounds"][0]["id"])


def test_swapping_an_accepted_frame_file_locks_the_video_again(post, monkeypatch):
    _video_pack(post)
    (post / "media" / "r01_1.png").write_bytes(b"different picture, same file name")
    monkeypatch.setattr(flow, "_run", lambda argv: pytest.fail("首幀內容被換掉，不能花點數"))
    with pytest.raises(manifest.ManifestError, match="首幀還沒經你在 Discord 接受"):
        flow.generate_clip(post, "f1")


def test_a_pack_without_the_video_kind_never_gets_a_paid_clip(post):
    _pack_post(post, n=4)  # 舊版影片包沒有 kind：不能繞過首幀驗證直接花點數
    data = manifest.load(post)
    data["pack"]["motion"] = {"versions": []}
    with pytest.raises(manifest.ManifestError, match="pack-init --video"):
        pack.check_can_generate_clip(data, "f1")


def test_ai_reviews_a_sample_only_once_and_never_after_a_backend_switch(post):
    _pack_post(post)
    rid = _batch(post, "f1", [(dict(GOOD, wow=6.0), [])])
    with pytest.raises(manifest.ManifestError, match="AI 審過"):
        pack.check_can_review(manifest.load(post), rid)  # 同一張不能重審改分
    data = manifest.load(post)
    data["rounds"][-1]["model"] = "nano3"
    data["image_backend"] = "krea"  # gflow 失敗改 Krea：換了後端也不算 AI 的新機會
    second = _batch_krea(post, "f1")
    with pytest.raises(manifest.ManifestError, match="不再經 AI 審核"):
        pack.check_can_review(manifest.load(post), second)


def test_a_variant_must_be_reviewed_by_the_ai_once_before_it_goes_to_the_human(post):
    _pack_post(post)
    rid = _batch(post, "f1", [None])
    with pytest.raises(manifest.ManifestError, match="還沒有經過 AI 審核"):
        pack.human_pick(manifest.load(post), "f1", rid, 1)


def test_every_variant_needs_its_own_video_fill(post):
    _pack_post(post, n=2, kind="video")
    data = manifest.load(post)
    with pytest.raises(manifest.ManifestError, match="影片填空"):
        pack.set_motion(data, MOTION, {"f1": {"action": "jumps"}})
    with pytest.raises(manifest.ManifestError, match="必須不同"):
        pack.set_motion(data, "A cat <action>. No speech.", {n: {"action": "jumps"} for n in NAMES})
    with pytest.raises(manifest.ManifestError, match="No speech"):
        pack.set_motion(data, "<sun> <action> from <vessel>.", ACTIONS)
    with pytest.raises(manifest.ManifestError, match="影片專屬空格"):
        pack.set_motion(data, "<sun> rises from <vessel>. No speech.")
    assert not pack.is_video(data)


def test_video_blanks_never_change_the_image_prompts(post):
    _pack_post(post, n=2, kind="video")
    data = manifest.load(post)
    before = [pack.variant_prompt(data, n) for n in NAMES]
    pack.set_motion(data, MOTION, ACTIONS)
    pack.edit_fill(data, "f2", {"action": "spins"})
    assert [pack.variant_prompt(data, n) for n in NAMES] == before
    assert "spins" in pack.motion_prompt(data, "f2")
    assert pack.fill_of(data, "f2")["edits"] == []  # 影片填空不佔圖片修改次數


def test_every_fill_needs_a_clip_before_publishing(post):
    _video_pack(post)
    _clip_round(post, "f1")
    data = manifest.load(post)
    with pytest.raises(manifest.ManifestError, match="f2"):
        pack.approve_video(data)
    with pytest.raises(manifest.ManifestError, match="approve --video"):
        pack.assert_publishable(data)


def test_changing_one_video_fill_voids_only_that_clip(post):
    _video_pack(post)
    for name in NAMES:
        _clip_round(post, name)
    data = manifest.load(post)
    pack.approve_video(data)
    pack.edit_fill(data, "f2", {"action": "spins"})
    assert [c["passed"] for c in pack.status(data)["clips"]] == [True, False]
    with pytest.raises(manifest.ManifestError, match="重新核准"):
        pack.assert_publishable(data)


def test_changing_the_motion_template_voids_all_approved_clips(post):
    _video_pack(post)
    for name in NAMES:
        _clip_round(post, name)
    data = manifest.load(post)
    pack.approve_video(data)
    pack.set_motion(data, "<sun> <action> into <sea>. No speech.")  # 空格相同：沿用影片填空
    assert [c["passed"] for c in pack.status(data)["clips"]] == [False] * 2
    with pytest.raises(manifest.ManifestError, match="重新核准"):
        pack.assert_publishable(data)


def test_a_pack_refuses_handwritten_video_prompts(post, monkeypatch):
    _video_pack(post)
    monkeypatch.setattr(flow, "_run", lambda argv: pytest.fail("不應該花點數"))
    with pytest.raises(manifest.ManifestError, match="video --variant"):
        flow.generate_video(post, "anything", start_frame="media/r01_1.png")


def test_a_swapped_variant_cannot_reuse_another_video_prompt(post):
    _pack_post(post, n=2, kind="video")
    data = manifest.load(post)
    pack.set_motion(data, "A cat <action>. No speech.", ACTIONS)
    fill = {"name": "f9", "values": dict(data["pack"]["fills"][0]["values"]), "motion_values": {"action": "move 2"}}
    with pytest.raises(manifest.ManifestError, match="一模一樣"):
        pack.swap_variant(data, "f1", fill)
    pack.swap_variant(data, "f1", {**fill, "motion_values": {"action": "naps"}})
    assert pack.motion_prompt(data, "f9") == "A cat naps. No speech."


def test_a_video_pack_can_fall_back_to_an_image_pack(post):
    # Given 影片做不出來；When 放棄影片
    _video_pack(post)
    data = manifest.load(post)
    pack.drop_motion(data)
    # Then 照樣可發，而且不能偷偷重開影片
    pack.assert_publishable(data)
    assert not pack.is_video(data)
    with pytest.raises(manifest.ManifestError, match="放棄影片"):
        pack.set_motion(data, MOTION, ACTIONS)


@pytest.mark.skipif(not HAS_FFMPEG, reason="需要 ffmpeg")
def test_video_pack_publishes_one_stitched_clip_with_both_prompts_public(post, tmp_path, monkeypatch):
    # Given 每組填空各一支片段（真的 mp4，本機 ffmpeg 產生）
    _video_pack(post)
    for name, color in zip(NAMES, ("red", "blue")):
        clip = tmp_path / f"{color}.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color={color}:s=180x320:d=1:r=24",
                        "-f", "lavfi", "-i", "sine=duration=1", "-shortest", "-pix_fmt", "yuv420p", str(clip)],
                       check=True)
        _clip_round(post, name, content=clip.read_bytes())
    data = manifest.load(post)
    pack.approve_video(data)
    manifest.save(post, data)
    copy = {"hook": "🥚🌅", "hashtags": ["#Krea2", "#Veo3", "#AIart"], "x_text": "🥚🌅"}
    (post / "copy.json").write_text(json.dumps(copy, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(manifest.ManifestError, match="compile"):  # 還沒接片就組文案：清楚擋下
        compose.compose(post)
    # When 接片、組文案
    video.compile_post(post)
    compose.compose(post)
    monkeypatch.setattr(publish, "MEDIAOVERLOAD_ROOT", tmp_path / "mo")
    built = publish.plan(post)["platforms"]
    # Then FB 與 X 都只發那支影片；兩段模板在 FB 全文逐字公開；審核訊息附上影片
    assert [Path(p).name for p in built["facebook_profile"]["media"]] == ["facebook_profile_final.mp4"]
    assert [Path(p).name for p in built["twitter"]["media"]] == ["twitter_final.mp4"]
    fb = built["facebook_profile"]["caption"]
    assert MOTION in fb and TEMPLATE in fb
    assert all(f"<action> = move {i}" in fb for i in range(1, 3))  # 影片填空也公開
    assert pack.verify(manifest.load(post), fb)
    assert 1.6 < video.probe(post / "media" / "final.mp4")["duration"] < 2.6
    assert [Path(p).suffix for p in dr.review_message(post)["images"]] == [".mp4"]
    assert len(video.extract_frames(post / "media" / "final.mp4", tmp_path / "frames")) == video.FRAMES_PER_CLIP
    # And 影片檔事後被換掉就拒絕發布
    (post / "media" / "final.mp4").write_bytes(b"other")
    with pytest.raises(manifest.ManifestError, match="重新 compile"):
        publish.plan(post)


def test_a_failed_paid_video_call_still_counts_against_the_limit(post, monkeypatch):
    # Given gflow 每次都在送出後失敗（可能已扣點）
    _video_pack(post)
    calls = []
    monkeypatch.setattr(flow, "_run", lambda argv: calls.append(argv) or 1)
    for _ in range(pack.MAX_TRIES_PER_CLIP):
        with pytest.raises(manifest.ManifestError, match="已算一次嘗試"):
            flow.generate_clip(post, "f1")
    # Then 同一支不能再花第三次
    with pytest.raises(manifest.ManifestError, match="不要原樣重抽"):
        flow.generate_clip(post, "f1")
    assert len(calls) == pack.MAX_TRIES_PER_CLIP
    assert manifest.load(post)["spent"]["videos"] == pack.MAX_TRIES_PER_CLIP


def test_video_models_get_a_video_hashtag(post):
    _video_pack(post)
    for name in NAMES:
        _clip_round(post, name)
    data = manifest.load(post)
    pack.approve_video(data)
    assert compose.required_model_tags(data) == ["#Krea2", "#Veo3"]


# ---- 原創性（2026-12-12）：中文先講、自己的一句話、社團各自的開頭、空話與重複句 ----

GROUP_OPENINGS = {"Group A": "A 社的朋友，這招兩個詞就能換", "Group B": "B 社的朋友，今天換你出題",
                  "Group C": "完整模板在下面，直接複製", "Group D": "同一個模板，四種現場"}


def _recompose(post, **changes):
    copy = {**_pack_copy(), **changes}
    (post / "copy.json").write_text(json.dumps(copy, ensure_ascii=False), encoding="utf-8")
    return compose.compose(post)


def test_hook_must_not_open_in_english_but_chinese_or_emoji_is_fine():
    ok = {**_pack_copy(), "hook": "拉一下線，蛋糕就散開了 🧶"}
    assert compose.validate_copy(ok, pack=True) == []
    assert compose.validate_copy({**ok, "hook": "🧶🎂"}, pack=True) == []
    errors = compose.validate_copy({**ok, "hook": "Pull one thread and the cake unravels"}, pack=True)
    assert any("英文先講" in e for e in errors)
    assert compose.validate_copy({**ok, "hook": "🐱☕💥 did NOT see that coming"}, pack=True) == []


def test_my_take_is_one_chinese_line_and_sits_right_under_the_hook(post, tmp_path, monkeypatch):
    _sent_pack(post, tmp_path, monkeypatch)
    _recompose(post, my_take="我家的貓真的幹過這件事，所以做了這張")
    lines = (post / "out" / "facebook.txt").read_text(encoding="utf-8").split("\n")
    assert lines[0] == _pack_copy()["hook"] and lines[1] == "我家的貓真的幹過這件事，所以做了這張"
    publish.plan(post)  # 公開模板與填空仍逐字一致
    for bad in ("two\nlines 我", "only english here", "我" * (compose.MAX_MY_TAKE + 1)):
        assert any("my_take" in e for e in compose.validate_copy({**_pack_copy(), "my_take": bad}, pack=True))


def test_stock_phrases_are_sent_back_for_a_rewrite():
    errors = compose.validate_copy({**_pack_copy(), "cta": "不看後悔，快收藏"}, pack=True)
    assert any("範本空話" in e and "不看後悔" in e for e in errors)


def test_each_group_can_get_its_own_opening_while_template_and_images_stay_the_same(post, tmp_path, monkeypatch):
    _sent_pack(post, tmp_path, monkeypatch)
    before = publish.plan(post)["digest"]
    _recompose(post, group_hooks=GROUP_OPENINGS)
    profile = (post / "out" / "facebook.txt").read_text(encoding="utf-8")
    built = publish.plan(post)
    assert built["digest"] != before and not (post / "out" / "group.txt").exists()
    firsts = set()
    for key, group in publish.GROUPS.items():
        caption = built["platforms"][key]["caption"]
        first, rest = caption.split("\n", 1)
        assert first == GROUP_OPENINGS[group["short"]] and rest == profile.split("\n", 1)[1]  # 模板仍在內文
        firsts.add(first)
    assert len(firsts) == len(publish.GROUPS)
    msg = dr.review_message(post)
    assert [p.name for p in msg["texts"]] == ["facebook.txt", "x.txt", "groups_review.txt"]
    assert "各自換開頭" in msg["content"] and GROUP_OPENINGS["Group B"] in msg["content"]
    _recompose(post)  # 拿掉 group_hooks：回到共用 group.txt，不留舊的各社團檔
    assert (post / "out" / "group.txt").is_file()
    assert not any((post / "out" / f"{k}.txt").exists() for k in publish.GROUPS)


def test_group_openings_must_cover_every_group_and_differ_from_each_other():
    partial = dict(list(GROUP_OPENINGS.items())[:2])
    assert any("缺" in e for e in compose.validate_copy({**_pack_copy(), "group_hooks": partial}, pack=True))
    same = {k: "同一句開頭" for k in GROUP_OPENINGS}
    assert any("不一樣" in e for e in compose.validate_copy({**_pack_copy(), "group_hooks": same}, pack=True))
    unknown = {**GROUP_OPENINGS, "沒加入的社團": "哈囉"}
    assert any("不在發文名單" in e for e in compose.validate_copy({**_pack_copy(), "group_hooks": unknown}, pack=True))
    english = {**GROUP_OPENINGS, "Group D": "Same template, four scenes"}
    assert any("英文先講" in e for e in compose.validate_copy({**_pack_copy(), "group_hooks": english}, pack=True))


def test_lines_copied_from_recent_posts_are_flagged_in_review(post, tmp_path, monkeypatch):
    _sent_pack(post, tmp_path, monkeypatch)
    older = manifest.create("older", "舊貼文", root=tmp_path)
    data = manifest.load(older)
    data["copy"] = {"hook": "別的開頭", "cta": "你家那隻的前科是什麼？\n" + _pack_copy()["cta"]}
    manifest.save(older, data)
    _recompose(post)
    assert _pack_copy()["cta"] in manifest.load(post)["repeat_warning"]
    assert "一模一樣" in dr.review_message(post)["content"]
    _recompose(post, cta="這次換你出題，留言給我")
    assert "repeat_warning" not in manifest.load(post)


# ---- 個人頁先發、社團隔幾小時（DAILY_GROUP_STAGGER_HOURS，預設關閉） ----

def _staggered(post, tmp_path, monkeypatch, hours=3):
    digest = _sent_pack(post, tmp_path, monkeypatch)
    monkeypatch.setattr(publish, "GROUP_STAGGER_HOURS", hours)
    monkeypatch.setattr(publish, "LEDGER", tmp_path / "ledger.jsonl")
    calls = []
    _fake_bridge(monkeypatch, calls)
    return digest, calls


def test_staggered_approval_posts_profile_and_x_now_and_only_schedules_groups(post, tmp_path, monkeypatch):
    digest, calls = _staggered(post, tmp_path, monkeypatch)
    result = dr.decide(post, action=dr.ACCEPT, user_id="1", allowed={"1"}, button_digest=digest)
    assert result["status"] == "published"  # scheduled 不算出問題
    assert [c[0] for c in calls] == ["facebook_profile", "twitter"]
    schedule = manifest.load(post)["group_schedule"]
    assert [i["platform"] for i in schedule] == list(publish.GROUPS)
    dues = [datetime.fromisoformat(i["due"]) for i in schedule]
    assert all(round((b - a).total_seconds() / 3600) == 3 for a, b in pairwise(dues))
    assert publish.run_due(post, now=dues[0] - timedelta(minutes=1)) == []  # 還沒到：什麼都不發
    assert [c[0] for c in calls] == ["facebook_profile", "twitter"]


def test_publish_due_sends_each_group_once_when_its_time_comes(post, tmp_path, monkeypatch):
    digest, calls = _staggered(post, tmp_path, monkeypatch)
    dr.decide(post, action=dr.ACCEPT, user_id="1", allowed={"1"}, button_digest=digest)
    dues = [datetime.fromisoformat(i["due"]) for i in manifest.load(post)["group_schedule"]]
    got = publish.run_due(post, now=dues[1] + timedelta(minutes=1), sleep=lambda s: None)
    assert [r["platform"] for r in got] == list(publish.GROUPS)[:2]
    assert publish.run_due(post, now=dues[1] + timedelta(minutes=2), sleep=lambda s: None) == []  # 不重發
    results = publish.run_all_due(root=post.parent, now=dues[-1] + timedelta(minutes=1), sleep=lambda s: None)
    assert [r["platform"] for r in results[post.name]] == list(publish.GROUPS)[2:]
    assert [c[0] for c in calls] == ["facebook_profile", "twitter", *publish.GROUPS]
    assert {"post", "platform"} <= set(json.loads((tmp_path / "ledger.jsonl").read_text().splitlines()[-1]))


def test_a_schedule_missed_by_more_than_a_day_is_dropped_not_backfilled(post, tmp_path, monkeypatch):
    digest, calls = _staggered(post, tmp_path, monkeypatch)
    dr.decide(post, action=dr.ACCEPT, user_id="1", allowed={"1"}, button_digest=digest)
    last = datetime.fromisoformat(manifest.load(post)["group_schedule"][-1]["due"])
    got = publish.run_due(post, now=last + timedelta(hours=30), sleep=lambda s: None)
    assert {r["status"] for r in got} == {"expired"} and len(calls) == 2


def test_scheduled_groups_never_go_out_if_the_content_changed_after_approval(post, tmp_path, monkeypatch):
    digest, calls = _staggered(post, tmp_path, monkeypatch)
    dr.decide(post, action=dr.ACCEPT, user_id="1", allowed={"1"}, button_digest=digest)
    g = post / "out" / "group.txt"
    g.write_text(g.read_text(encoding="utf-8") + "改過", encoding="utf-8")
    later = datetime.now(timezone.utc) + timedelta(hours=13)
    with pytest.raises(manifest.ManifestError, match="被改過"):
        publish.run_due(post, now=later, sleep=lambda s: None)
    assert len(calls) == 2


# ---- 模板特色卡（使用者 2026-12-13：模板要有自己的特色，換題材仍是同一個系列）----

SIG_TEMPLATE = ("<who> as a glazed cobalt porcelain figurine with hairline cracks, holding <thing>. "
                "Cobalt blue and white with one gold accent. Soft white studio light from above. "
                "Centered three-quarter view, waist-up. Gold kintsugi seams on every crack. No text.")
SIGNATURE = {"series": "青花瓷", "medium": "glazed cobalt porcelain figurine with hairline cracks",
             "palette": "Cobalt blue and white with one gold accent",
             "light": "Soft white studio light from above", "framing": "Centered three-quarter view, waist-up",
             "anchor": "Gold kintsugi seams on every crack"}


def _sig_fills(n=4):
    return [{"name": f"f{i}", "label": f"題材{i}", "values": {"who": f"a cat {i}", "thing": f"a teacup {i}"}}
            for i in range(1, n + 1)]


def test_pack_with_signature_keeps_it_and_shows_it_in_status(post):
    data = manifest.load(post)
    pack.init(data, SIG_TEMPLATE, _sig_fills(), dict(SIGNATURE))
    assert pack.status(data)["signature"]["series"] == "青花瓷"


@pytest.mark.parametrize("change", [
    {"palette": ""},                                   # 缺一項就不是有特色的模板
    {"medium": "funny bright photo"},                  # 空泛畫材
    {"light": "golden hour backlight"},                # 寫在卡上卻沒寫進模板
    {"anchor": "<thing> glows"},                       # 特色不能給讀者換
])
def test_signature_must_be_complete_specific_and_written_into_the_template(post, change):
    data = manifest.load(post)
    with pytest.raises(manifest.ManifestError):
        pack.init(data, SIG_TEMPLATE, _sig_fills(), {**SIGNATURE, **change})


def test_signature_is_matched_regardless_of_case_and_spacing(post):
    data = manifest.load(post)
    pack.init(data, SIG_TEMPLATE, _sig_fills(), {**SIGNATURE, "light": "soft  WHITE studio light from above"})


def test_new_template_version_cannot_drop_the_signature(post):
    data = manifest.load(post)
    pack.init(data, SIG_TEMPLATE, _sig_fills(), dict(SIGNATURE))
    with pytest.raises(manifest.ManifestError):
        pack.new_version(data, SIG_TEMPLATE.replace("Soft white studio light from above", "Bright daylight"))
    assert pack.new_version(data, SIG_TEMPLATE.replace("No text.", "No text, no logo.")) == "v2"


def test_cli_pack_init_requires_a_signature_file(capsys):
    import daily_post
    with pytest.raises(SystemExit):  # argparse 在碰任何檔案之前就擋下
        daily_post.main(["pack-init", "x", "--template-file", "t", "--fills-file", "f"])
    assert "--signature-file" in capsys.readouterr().err


# ---- 精緻度（rubric v11，使用者 2026-12-14：要精緻，但審核不能寫太難、一直狂退件）----

FINE = dict(GOOD, finish=8.5)


def _batch(post, name, reviews, model="krea2-turbo"):
    """模擬一輪生成 len(reviews) 張，依序登記審核；reviews 的元素是 (scores, hard_fails) 或 None（不評）。"""
    data = manifest.load(post)
    prompt = pack.check_can_generate(data, name, len(reviews))
    n = len(data["rounds"]) + 1
    files = []
    for i in range(1, len(reviews) + 1):
        f = f"media/r{n:02d}_{i}.png"
        (post / f).write_bytes(b"png")
        files.append(f)
    rnd = manifest.add_round(data, kind="image", prompt=prompt, model=model, aspect="3:4", files=files,
                             extra={"variant": name, "template_version": pack.current_version(data)["id"]})
    for i, review in enumerate(reviews, 1):
        if review:
            scores, hard = review
            manifest.record_review(data, rnd["id"], i, dict(scores), list(hard), notes="邊緣有點糊", fixes=FIX)
    manifest.save(post, data)
    return rnd["id"]


def _batch_krea(post, name):
    data = manifest.load(post)
    data["image_backend"] = "krea"
    manifest.save(post, data)
    return _batch(post, name, [None], model="krea2-turbo")


def test_finish_below_target_is_a_note_not_a_reject():
    review = manifest.score_review(dict(GOOD, finish=6.0), [])
    assert review["verdict"] == "pass"
    assert review["below_target"] == ["finish 6.0 < 8.0"]
    assert manifest.score_review(dict(GOOD), [])["below_target"] == []  # 舊紀錄沒有 finish 照常


def test_a_passing_sample_below_the_finish_target_carries_the_reviewers_note(post):
    _pack_post(post)
    _batch(post, "f1", [(dict(GOOD, finish=7.0), [])])
    state = pack.variant_status(manifest.load(post), "f1")
    assert state["passed"] and state["note"] == "邊緣有點糊"


def test_each_variant_gets_one_image_then_at_most_one_regeneration(post):
    _pack_post(post)
    data = manifest.load(post)
    assert pack.next_batch_size(data, "f1") == pack.PACK_CANDIDATES == 1
    with pytest.raises(manifest.ManifestError, match="最多生 1 張"):
        pack.check_can_generate(data, "f1", 2)
    _batch(post, "f1", [(dict(GOOD, wow=6.0), [])])  # AI 審核一次，沒過
    data = manifest.load(post)
    assert not pack.variant_status(data, "f1")["passed"] and pack.next_batch_size(data, "f1") == 1
    _batch(post, "f1", [None])  # 依它的建議多生一次：這一批不再經 AI
    with pytest.raises(manifest.ManifestError, match="不要原樣重抽"):
        pack.check_can_generate(manifest.load(post), "f1", 1)  # 沒有第三批


def test_changing_the_template_does_not_reset_the_generation_cap(post):
    # v1→v2→v3 每版都生一批，就是舊流程繞過上限的路：現在批數跨版本一起算
    _pack_post(post)
    _batch(post, "f1", [(dict(GOOD, wow=6.0), [])])
    data = manifest.load(post)
    pack.new_version(data, TEMPLATE + " Soft light.")
    manifest.save(post, data)
    _batch(post, "f1", [None])
    data = manifest.load(post)
    pack.new_version(data, TEMPLATE + " Soft light. Warm tones.")
    with pytest.raises(manifest.ManifestError, match="不要原樣重抽"):
        pack.check_can_generate(data, "f1", 1)


def test_an_ai_passed_variant_is_not_regenerated_even_when_finish_is_low(post):
    _pack_post(post)
    _batch(post, "f1", [(dict(GOOD, finish=7.0), [])])  # 精緻度只是備註，不再多生一輪精修
    with pytest.raises(manifest.ManifestError, match="AI 過關"):
        pack.check_can_generate(manifest.load(post), "f1", 1)


def test_the_regenerated_image_skips_the_ai_and_goes_to_the_human(post):
    _pack_post(post)
    for name in ("f1", "f2", "f3"):
        _batch(post, name, [(FINE, [])])
    weak = dict(GOOD, wow=6.0, finish=7.0)
    _batch(post, "f4", [(weak, [])])
    second = _batch(post, "f4", [None])
    data = manifest.load(post)
    with pytest.raises(manifest.ManifestError, match="不再經 AI 審核"):
        pack.check_can_review(data, second)  # AI 不能審第二次
    assert not pack.status(data)["ready"]  # 還沒選：不會自動挑一張送出去
    with pytest.raises(manifest.ManifestError, match="還不能送審"):
        pack.approve(data)
    pack.human_pick(data, "f4", second, 1)
    state = pack.status(data)
    assert state["ready"] and not state["passed"]
    f4 = next(v for v in state["variants"] if v["name"] == "f4")
    assert f4["needs_your_call"] and "AI 審核一次沒過" in f4["note"] and "wow 6.0 < 7.0" in f4["note"]
    pack.approve(data)
    assert len(data["approved"]) == 4 and data["approved"][-1] == f4["pick"]["file"]  # 待決定的排最後
    assert data["quality_notes"] == [{"name": "f4", "note": f4["note"], "needs_your_call": True}]
    pack.assert_publishable(data)  # 使用者在 Discord 按 ✅ 才會真的發


def test_a_variant_without_a_pick_is_never_sent(post):
    _pack_post(post)
    for name in ("f1", "f2", "f3"):
        _batch(post, name, [(FINE, [])])
    _batch(post, "f4", [(dict(GOOD), ["ip_or_real_person"])])
    _batch(post, "f4", [None])
    state = pack.status(manifest.load(post))
    assert not state["ready"]  # 一定要作者明確 pack-pick，不會自動把硬傷的那張送出去


@pytest.mark.parametrize("medium, ok", [
    ("3D animated comedy movie still", False),          # 只有風格標籤
    ("1990s flash snapshot", False),
    ("3D animated movie still with soft subsurface clay-like skin and plush fur", True),
    ("1970s Kodachrome snapshot with warm film grain", True),
    ("1950s gouache travel-poster painting with visible dry brush strokes", True),
])
def test_medium_must_name_a_visible_surface(post, medium, ok):
    template = SIG_TEMPLATE.replace("glazed cobalt porcelain figurine with hairline cracks", medium)
    data = manifest.load(post)
    signature = {**SIGNATURE, "medium": medium}
    if ok:
        pack.init(data, template, _sig_fills(), signature)
    else:
        with pytest.raises(manifest.ManifestError, match="太空泛"):
            pack.init(data, template, _sig_fills(), signature)


def test_discord_review_message_lists_finish_notes_and_variants_left_to_the_user(post, tmp_path, monkeypatch):
    _pack_post(post)
    _batch(post, "f1", [(dict(GOOD, finish=7.0), [])])
    for name in ("f2", "f3"):
        _batch(post, name, [(FINE, [])])
    weak = dict(GOOD, wow=6.0, finish=7.0)
    _batch(post, "f4", [(weak, [])])
    second = _batch(post, "f4", [None])
    data = manifest.load(post)
    pack.human_pick(data, "f4", second, 1)
    pack.approve(data)
    manifest.save(post, data)
    (post / "copy.json").write_text(json.dumps(_pack_copy(), ensure_ascii=False), encoding="utf-8")
    compose.compose(post)
    monkeypatch.setattr(publish, "MEDIAOVERLOAD_ROOT", tmp_path / "mo")
    content = dr.review_message(post)["content"]
    assert "📝 f1：精緻度還差一點｜邊緣有點糊" in content
    assert "❓ f4：AI 審核一次沒過" in content and "送你決定" in content and "wow 6.0 < 7.0" in content


# ---- 社團輪替與社團專用圖解卡（原創性：同一組素材不要在所有社團重複出現） ----

def _rotating(monkeypatch, per_pack=2):
    monkeypatch.setattr(publish, "GROUPS_PER_PACK", per_pack)


def _hooks_for(*shorts):
    return {s: GROUP_OPENINGS[s] for s in shorts}


def test_rotation_sends_each_pack_to_only_some_groups_and_never_backfills_the_rest(post, tmp_path, monkeypatch):
    _rotating(monkeypatch)
    monkeypatch.setattr(publish, "LEDGER", tmp_path / "ledger.jsonl")
    _sent_pack(post, tmp_path, monkeypatch)
    data = manifest.load(post)
    chosen = data["group_rotation"]
    assert len(chosen) == 2 and chosen == [k for k in publish.GROUPS if k in chosen]
    assert {k for k in data["composed"] if k.startswith("fbgroup_")} == set(chosen)
    assert set(publish.plan(post)["platforms"]) == {"facebook_profile", "twitter", *chosen}
    skipped = next(k for k in publish.GROUPS if k not in chosen)
    with pytest.raises(manifest.ManifestError, match="compose"):
        publish.plan(post, (skipped,))
    assert skipped not in publish.default_platforms(data)
    before = list(chosen)
    compose.compose(post)  # 重新 compose 不會換人
    assert manifest.load(post)["group_rotation"] == before


def test_rotation_covers_every_group_each_two_packs_and_changes_partners(tmp_path, monkeypatch):
    _rotating(monkeypatch)
    a, b, c, d = list(publish.GROUPS)
    picks = []
    for day in range(7):
        directory = manifest.create(f"p{day}", "包", date=f"2026-12-0{day + 1}", root=tmp_path)
        data = manifest.load(directory)
        chosen = publish.select_groups(directory, data)
        picks.append(chosen)
        data["group_rotation"] = list(chosen)
        manifest.save(directory, data)
        # 先備好、還沒挑社團的工作區不佔輪次
        manifest.create(f"queued{day}", "佇列", date=f"2027-01-0{day + 1}", root=tmp_path)
        # 被退回、放棄的包挑過社團也不佔輪次
        for slug, mark in (("rejected", {"review": {"status": "rejected"}}), ("dropped", {"abandoned": {"reason": "x"}})):
            dead = manifest.create(f"{slug}{day}", "沒發", date=f"2026-12-0{day + 1}", root=tmp_path)
            manifest.save(dead, {**manifest.load(dead), "group_rotation": [a, b], **mark})
    assert picks == [(a, b), (c, d), (a, c), (b, d), (a, d), (b, c), (a, b)]


def test_group_hooks_only_have_to_cover_the_groups_in_todays_rotation():
    keys = list(publish.GROUPS)
    shorts = [publish.GROUPS[k]["short"] for k in keys]
    today = tuple(keys[:2])
    ok = {**_pack_copy(), "group_hooks": _hooks_for(*shorts[:2])}
    assert compose.validate_copy(ok, pack=True, groups=today) == []
    errors = compose.validate_copy({**_pack_copy(), "group_hooks": _hooks_for(shorts[0], shorts[2])}, pack=True, groups=today)
    assert any("輪到" in e and shorts[1] in e for e in errors)
    assert any("缺" in e for e in compose.validate_copy(ok, pack=True))  # 沒指定輪替＝舊規則：全部社團都要寫


def test_group_card_is_drawn_by_code_deterministically_and_differs_from_the_profile_card(post, tmp_path, monkeypatch):
    from PIL import Image
    _sent_pack(post, tmp_path, monkeypatch)
    data = manifest.load(post)
    for i, f in enumerate(data["approved"]):  # 換成真的圖，驗證縮圖與對照路徑
        Image.new("RGB", (300, 400), (40 * (i + 1), 90, 160)).save(post / f)
    compose.render_group_card(data, post, post / "card" / "a.png")
    compose.render_group_card(data, post, post / "card" / "b.png")
    a, b = (post / "card" / "a.png").read_bytes(), (post / "card" / "b.png").read_bytes()
    assert a == b  # 沒有時間戳或亂數：指紋才能在核准到排程之間保持一致
    assert a != (post / "card" / "prompt_card.png").read_bytes()
    with Image.open(post / "card" / "a.png") as im:
        assert im.size == (1080, 1350)


@pytest.mark.parametrize("label, expected", [
    ("🐱☕", "cat_cafe"),  # 純 emoji：卡片字型畫不出來，改用 name
    ("❤️", "cat_cafe"), ("👩‍🍳", "cat_cafe"), ("👍🏽", "cat_cafe"), ("🐱 + ☕", "cat_cafe"), ("", "cat_cafe"),
    ("🐱☕ Cat cafe", "Cat cafe"), ("貓咖啡", "貓咖啡"),
])
def test_group_card_label_never_keeps_emoji_the_card_font_cannot_draw(label, expected):
    assert compose._card_label({"name": "cat_cafe", "label": label}) == expected


def test_group_card_draws_the_fill_name_for_an_emoji_only_label(post, tmp_path, monkeypatch):
    _sent_pack(post, tmp_path, monkeypatch)
    data = manifest.load(post)
    fill = next(f for f in data["pack"]["fills"] if f["name"] == data["approved_variants"][0])
    cards = []
    for label in ("🐱☕", fill["name"]):
        fill["label"] = label
        cards.append(compose.render_group_card(data, post, post / "card" / f"{len(cards)}.png").read_bytes())
    assert cards[0] == cards[1]


def test_group_card_fails_loudly_and_only_costs_the_group_version_when_a_fill_will_not_fit(post, tmp_path, monkeypatch):
    _sent_pack(post, tmp_path, monkeypatch)
    data = manifest.load(post)
    data["pack"]["fills"][0]["values"]["vessel"] = "word " * 300
    with pytest.raises(manifest.ManifestError, match="圖解卡"):
        compose.render_group_card(data, post, post / "card" / "x.png")


def test_rotation_keeps_the_approval_digest_valid_for_scheduled_groups(post, tmp_path, monkeypatch):
    _rotating(monkeypatch)
    digest, calls = _staggered(post, tmp_path, monkeypatch)
    chosen = manifest.load(post)["group_rotation"]
    assert len(chosen) == 2
    dr.decide(post, action=dr.ACCEPT, user_id="1", allowed={"1"}, button_digest=digest)
    dues = [datetime.fromisoformat(i["due"]) for i in manifest.load(post)["group_schedule"]]
    assert [i["platform"] for i in manifest.load(post)["group_schedule"]] == chosen
    got = publish.run_due(post, now=dues[-1] + timedelta(minutes=1), sleep=lambda s: None)  # 指紋對得上才會發
    assert [r["platform"] for r in got] == chosen
    assert [c[0] for c in calls] == ["facebook_profile", "twitter", *chosen]


def test_review_message_tells_the_reviewer_about_rotation_and_attaches_the_group_card(post, tmp_path, monkeypatch):
    _rotating(monkeypatch)
    _sent_pack(post, tmp_path, monkeypatch)
    msg = dr.review_message(post)
    assert "輪替" in msg["content"] and "2／4" in msg["content"]
    assert msg["images"][-1].name.endswith("group_card.png") and len(msg["images"]) == 6


def test_group_card_still_fits_five_fills(post, tmp_path, monkeypatch):
    _sent_pack(post, tmp_path, monkeypatch)
    data = manifest.load(post)
    fills = data["pack"]["fills"]
    for i in range(5, 6):
        fills.append({**fills[0], "name": f"f{i}", "label": f"填空{i}"})
    data["approved_variants"] = [f["name"] for f in fills]
    data["approved"] = (data["approved"] * 2)[: len(fills)]
    compose.render_group_card(data, post, post / "card" / "many.png")
    assert (post / "card" / "many.png").is_file()


def test_a_failed_group_card_keeps_the_rotation_and_leaves_the_profile_post_alone(post, tmp_path, monkeypatch):
    _rotating(monkeypatch)
    monkeypatch.setattr(publish, "LEDGER", tmp_path / "ledger.jsonl")
    _sent_pack(post, tmp_path, monkeypatch)
    first = manifest.load(post)["group_rotation"]
    monkeypatch.setattr(compose, "render_group_card", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    compose.compose(post)  # 不會整個 compose 失敗
    data = manifest.load(post)
    assert "group_warning" in data and not [k for k in data["composed"] if k.startswith("fbgroup_")]
    assert data["group_rotation"] == first and "facebook_profile" in data["composed"]


def test_group_text_cannot_be_changed_while_groups_are_scheduled(post, tmp_path, monkeypatch):
    digest, _ = _staggered(post, tmp_path, monkeypatch)
    dr.decide(post, action=dr.ACCEPT, user_id="1", allowed={"1"}, button_digest=digest)
    with pytest.raises(manifest.ManifestError, match="排程"):
        compose.compose_groups(post)


# ---------------------------------------------------------------- 2026-12-22 健檢

def test_an_image_with_a_hard_fail_cannot_be_picked_for_the_human(post):
    _pack_post(post)
    bad = _batch(post, "f1", [(dict(GOOD), ["garbled_text"])])
    data = manifest.load(post)
    with pytest.raises(manifest.ManifestError, match="硬傷"):
        pack.human_pick(data, "f1", bad, 1)
    fixed = _batch(post, "f1", [None])
    data = manifest.load(post)
    assert "重生一次後" in pack.human_pick(data, "f1", fixed, 1)["review"]["notes"]


def test_picking_the_reviewed_image_itself_does_not_claim_it_was_regenerated(post):
    _pack_post(post)
    first = _batch(post, "f1", [(dict(GOOD, wow=6.0), [])])
    note = pack.human_pick(manifest.load(post), "f1", first, 1)["review"]["notes"]
    assert "沒有重生" in note and "重生一次後" not in note


def test_retired_nano_pro_is_refused_before_calling_gflow(tmp_path):
    with pytest.raises(manifest.ManifestError, match="退場"):
        flow.build_image_argv("p", model="nano-pro", aspect="3:4", count=1, out_dir=tmp_path, reference=None, project="")


@pytest.mark.parametrize("seconds, resolution, credits", [
    (8, "360p", 8), (8, "720p", 24), (12, "360p", 14), (12, "720p", 42)])
def test_omni_credit_cap_follows_the_resolution(tmp_path, seconds, resolution, credits):
    argv = flow.build_video_argv("p", start_frame=tmp_path / "a.png", model="omni-1.2", seconds=seconds, aspect="9:16",
                                 resolution=resolution, target=tmp_path / "o.mp4", project="")
    assert argv[argv.index("--max-credits") + 1] == str(credits)


def test_preview_sized_images_are_reported_but_unreadable_ones_never_block(tmp_path):
    from PIL import Image
    for name, size in {"tiny.png": (288, 512), "krea.png": (576, 1024), "full.png": (1752, 2336)}.items():
        Image.new("RGB", size).save(tmp_path / name)
    (tmp_path / "broken.png").write_bytes(b"x")
    assert flow.small_images(tmp_path, ["tiny.png", "krea.png", "full.png", "broken.png"]) == ["tiny.png（288×512）"]


def test_claude_and_agents_rules_stay_identical():
    root = Path(__file__).resolve().parents[1]
    assert (root / "AGENTS.md").read_text(encoding="utf-8") == (root / "CLAUDE.md").read_text(encoding="utf-8"), \
        "改了 CLAUDE.md 就把同一份內容複製到 AGENTS.md（兩邊的代理要讀到同一套規則）"


# ---- 「全發」按鈕：審核者讓好作品進全部社團（使用者 2026-12-30） ----

def _all_ready(post, tmp_path, monkeypatch):
    _rotating(monkeypatch)
    monkeypatch.setattr(publish, "LEDGER", tmp_path / "ledger.jsonl")
    _sent_pack(post, tmp_path, monkeypatch)
    msg = dr.review_message(post)
    dr.mark_sent(post, digest=msg["digest"], digest_all=msg["digest_all"], message_id=1, channel_id=2)
    return msg


def _click(post, action, digest, spy, user="111"):
    if action == dr.ACCEPT_ALL:  # 全發按鈕帶的是那則訊息的 digest_all
        digest = (manifest.load(post).get("review") or {}).get("digest_all") or digest
    return dr.decide(post, action=action, user_id=user, allowed=ALLOWED, button_digest=digest, publisher=spy)


def test_the_ordinary_accept_still_sends_only_the_rotated_groups(post, tmp_path, monkeypatch):
    msg = _all_ready(post, tmp_path, monkeypatch)
    assert msg["digest_all"] and msg["digest_all"] != msg["digest"] and "全部 4 個社團" in msg["content"]
    spy = Spy()
    _click(post, dr.ACCEPT, msg["digest"], spy)
    assert spy.calls == [("submit", msg["digest"])]
    assert len([p for p in publish.plan(post)["platforms"] if p in publish.GROUPS]) == 2


def test_accept_all_publishes_every_group_with_the_recorded_digest_once(post, tmp_path, monkeypatch):
    msg = _all_ready(post, tmp_path, monkeypatch)
    rotation = manifest.load(post)["group_rotation"]
    spy = Spy()
    assert _click(post, dr.ACCEPT_ALL, msg["digest"], spy)["status"] == "published"
    data = manifest.load(post)
    assert spy.calls == [("submit", msg["digest_all"])] and data["review"]["digest"] == msg["digest_all"]
    assert set(publish.plan(post)["platforms"]) == {"facebook_profile", "twitter", *publish.GROUPS}
    assert publish.plan(post)["digest"] == msg["digest_all"] and data["group_rotation"] == rotation
    assert _click(post, dr.ACCEPT_ALL, msg["digest"], spy)["ok"] is False and len(spy.calls) == 1


def test_accept_all_is_blocked_for_strangers_changed_text_and_old_reviews(post, tmp_path, monkeypatch):
    msg = _all_ready(post, tmp_path, monkeypatch)
    spy = Spy()
    assert _click(post, dr.ACCEPT_ALL, msg["digest"], spy, user="999")["status"] == "unauthorized"
    extra = next(iter(manifest.load(post)["composed_extra"]))
    path = compose.group_caption_path(post, extra)
    original = path.read_text(encoding="utf-8")
    path.write_text(original + "!", encoding="utf-8")
    assert _click(post, dr.ACCEPT_ALL, msg["digest"], spy)["ok"] is False
    dr.mark_sent(post, digest=publish.plan(post)["digest"], message_id=3, channel_id=2)  # 舊式待審：沒有 digest_all
    assert _click(post, dr.ACCEPT_ALL, publish.plan(post)["digest"], spy)["status"] == "blocked"
    assert spy.calls == [] and manifest.load(post)["review"]["status"] == "pending"


def test_accept_all_is_not_offered_after_anything_went_out(post, tmp_path, monkeypatch):
    _all_ready(post, tmp_path, monkeypatch)
    data = manifest.load(post)
    assert publish.all_groups_offer(data)
    data["publish"] = [{"platform": "twitter", "status": "published"}]
    assert not publish.all_groups_offer(data)


def test_accept_all_keeps_the_digest_valid_for_scheduled_groups(post, tmp_path, monkeypatch):
    _rotating(monkeypatch)
    _, calls = _staggered(post, tmp_path, monkeypatch)
    msg = dr.review_message(post)
    dr.mark_sent(post, digest=msg["digest"], digest_all=msg["digest_all"], message_id=1, channel_id=2)
    dr.decide(post, action=dr.ACCEPT_ALL, user_id="1", allowed={"1"}, button_digest=msg["digest_all"])
    dues = [datetime.fromisoformat(i["due"]) for i in manifest.load(post)["group_schedule"]]
    assert len(dues) == 4
    got = publish.run_due(post, now=dues[-1] + timedelta(minutes=1), sleep=lambda s: None)
    assert [r["platform"] for r in got] == list(publish.GROUPS)


def test_an_old_messages_all_button_cannot_send_group_text_it_never_showed(post, tmp_path, monkeypatch):
    old = _all_ready(post, tmp_path, monkeypatch)
    extra = next(iter(manifest.load(post)["composed_extra"]))
    own = post / "out" / f"{extra}.txt"  # 這個社團自己的版本，不動到輪到的社團
    own.write_text(compose.group_caption_path(post, extra).read_text(encoding="utf-8") + "!", encoding="utf-8")
    new = dr.review_message(post)
    dr.mark_sent(post, digest=new["digest"], digest_all=new["digest_all"], message_id=3, channel_id=2)
    assert new["digest"] == old["digest"] and new["digest_all"] != old["digest_all"]
    spy = Spy()
    r = dr.decide(post, action=dr.ACCEPT_ALL, user_id="111", allowed=ALLOWED,
                  button_digest=old["digest_all"], publisher=spy)
    assert r["status"] == "stale" and spy.calls == []


def test_after_a_failed_accept_all_the_ordinary_accept_is_back_to_the_rotated_groups(post, tmp_path, monkeypatch):
    msg = _all_ready(post, tmp_path, monkeypatch)

    def broken(directory, **kwargs):
        raise RuntimeError("bridge down")

    assert _click(post, dr.ACCEPT_ALL, msg["digest"], broken)["status"] == "failed"
    again = dr.review_message(post)
    assert again["digest"] == msg["digest"] and again["digest_all"] == msg["digest_all"]
    assert len([p for p in publish.plan(post)["platforms"] if p in publish.GROUPS]) == 2


@pytest.mark.parametrize("case", ["missing", "complete"])
def test_all_groups_is_only_offered_when_every_group_has_its_own_opening(post, tmp_path, monkeypatch, case):
    _rotating(monkeypatch)
    monkeypatch.setattr(publish, "LEDGER", tmp_path / "ledger.jsonl")
    _sent_pack(post, tmp_path, monkeypatch)
    chosen = manifest.load(post)["group_rotation"]
    shorts = [publish.GROUPS[k]["short"] for k in publish.GROUPS]
    extra = [publish.GROUPS[k]["short"] for k in publish.GROUPS if k not in chosen]
    hooks = _hooks_for(*shorts)
    if case == "missing":
        del hooks[extra[0]]
    (post / "copy.json").write_text(json.dumps({**_pack_copy(), "group_hooks": hooks}, ensure_ascii=False),
                                    encoding="utf-8")
    compose.compose(post)
    data = manifest.load(post)
    assert [k for k in data["composed"] if k.startswith("fbgroup_")] == chosen
    assert publish.all_groups_offer(data) is (case == "complete")


def test_an_approval_that_sent_nothing_leaves_no_schedule_or_all_scope_behind(post, tmp_path, monkeypatch):
    msg = _all_ready(post, tmp_path, monkeypatch)
    data = manifest.load(post)
    data.update(group_scope="all", group_schedule=[{"platform": next(iter(publish.GROUPS)), "due": "x"}])
    manifest.save(post, data)
    assert dr.review_message(post)["digest"] == msg["digest"]
    assert not {"group_scope", "group_schedule"} & set(manifest.load(post))


def test_group_text_is_frozen_once_an_all_groups_approval_has_sent_something(post, tmp_path, monkeypatch):
    _all_ready(post, tmp_path, monkeypatch)
    data = manifest.load(post)
    data.update(group_scope="all", publish=[{"platform": "twitter", "status": "published"}])
    manifest.save(post, data)
    with pytest.raises(manifest.ManifestError, match="定案"):
        compose.compose_groups(post)


# ---- 個人頁只在社團版規要求時才發（使用者 2027-01-01） ----

def _only_requires(monkeypatch, *keys):
    monkeypatch.setattr(publish, "GROUPS", {k: {**g, "requires_profile": k in keys} for k, g in publish.GROUPS.items()})


def test_a_pack_skips_the_profile_when_none_of_its_groups_requires_it(post, tmp_path, monkeypatch):
    _only_requires(monkeypatch)
    _sent_pack(post, tmp_path, monkeypatch)
    built = publish.plan(post)["platforms"]
    assert list(built) == ["twitter", *publish.GROUPS]
    # 社團版照樣從個人頁全文產生：文案一字不差、4 張圖加圖解卡
    profile_text = (post / "out" / "facebook.txt").read_text(encoding="utf-8")
    for key in publish.GROUPS:
        assert built[key]["caption"] == profile_text and len(built[key]["media"]) == 5
    msg = dr.review_message(post)
    assert "不發個人 FB" in msg["content"] and "FB 會發" not in msg["content"]
    assert "個人 FB" not in msg["content"].split("按 ✅ 會立刻發到：")[1]
    assert [p.name for p in msg["texts"]] == ["x.txt", "group.txt"]
    assert len(msg["images"]) == 6  # 4 張圖、圖解卡、X 用的 Prompt 卡：要發的都看得到
    assert "附圖第 5 張" in msg["content"] and msg["images"][4].name.endswith("group_card.png")


def test_only_the_packs_that_go_to_a_requiring_group_post_to_the_profile(post, tmp_path, monkeypatch):
    _rotating(monkeypatch)
    first, *_, last = publish.GROUPS
    _only_requires(monkeypatch, first)
    _sent_pack(post, tmp_path, monkeypatch)
    data = manifest.load(post)
    assert first in data["group_rotation"] and "facebook_profile" in publish.default_platforms(data)
    _only_requires(monkeypatch, last)  # 要求的社團這包沒輪到：不發個人頁；按 🌟 全發會進它，才發
    assert last not in data["group_rotation"] and "facebook_profile" not in publish.default_platforms(data)
    assert "facebook_profile" in publish.plan(post, all_groups=True)["platforms"]
    msg = dr.review_message(post)
    assert "不發個人 FB" in msg["content"] and "全發＝個人 FB、X" in msg["content"]
    assert "facebook.txt" in [p.name for p in msg["texts"]]


def test_group_text_is_still_checked_against_the_template_without_a_profile_post(post, tmp_path, monkeypatch):
    _only_requires(monkeypatch)
    _sent_pack(post, tmp_path, monkeypatch)
    (post / "out" / "group.txt").write_text("沒有模板的社團文", encoding="utf-8")
    with pytest.raises(manifest.ManifestError, match="模板"):
        publish.plan(post)


def test_a_staggered_pack_without_a_profile_post_sends_x_now_and_groups_when_due(post, tmp_path, monkeypatch):
    _only_requires(monkeypatch)
    digest, calls = _staggered(post, tmp_path, monkeypatch)
    dr.decide(post, action=dr.ACCEPT, user_id="1", allowed={"1"}, button_digest=digest)
    assert [c[0] for c in calls] == ["twitter"]
    publish.run_due(post, now=datetime.now(timezone.utc) + timedelta(hours=13), sleep=lambda s: None)
    assert [c[0] for c in calls] == ["twitter", *publish.GROUPS]


def test_a_profile_post_already_sent_keeps_the_approved_digest_of_scheduled_groups(post, tmp_path, monkeypatch):
    digest, calls = _staggered(post, tmp_path, monkeypatch)
    dr.decide(post, action=dr.ACCEPT, user_id="1", allowed={"1"}, button_digest=digest)
    _only_requires(monkeypatch)  # 核准後才改設定：已排程的社團照原本核准的內容送
    assert publish.plan(post)["digest"] == digest


def test_without_any_configured_group_the_profile_post_stays(post, tmp_path, monkeypatch):
    monkeypatch.setattr(publish, "GROUPS", {})
    _sent_pack(post, tmp_path, monkeypatch)
    assert publish.default_platforms(manifest.load(post)) == publish.PLATFORMS


def test_requires_profile_is_read_from_the_group_list_and_must_be_a_boolean(tmp_path):
    path = tmp_path / "groups.json"
    path.write_text(json.dumps({"groups": [{"id": "1", "requires_profile": True}, {"id": "2"}]}), encoding="utf-8")
    assert [g["requires_profile"] for g in publish.load_groups(path).values()] == [True, False]
    path.write_text(json.dumps({"groups": [{"id": "1", "requires_profile": "false"}]}), encoding="utf-8")
    with pytest.raises(ValueError, match="requires_profile"):
        publish.load_groups(path)
