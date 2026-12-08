"""每日貼文流程的行為測試：只驗證使用者看得到的規則（品質閘門、預算、發布守門），不碰實作細節。"""
import json
import sys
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

TEMPLATE = "A macro photo of <vessel>. <sea> is a calm ocean and <sun> rises at the horizon. Background: <backdrop>."


def _fills(n=4):
    return [{"name": f"f{i}", "label": f"填空{i}",
             "values": {"vessel": f"bowl {i}", "sea": f"soup {i}", "sun": f"egg {i}", "backdrop": "linen"}}
            for i in range(1, n + 1)]


def _pack_post(post, n=4):
    data = manifest.load(post)
    pack.init(data, TEMPLATE, _fills(n))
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
    data["publish"] = [{"platform": "twitter", "status": "published"}]
    manifest.save(post, data)
    with pytest.raises(manifest.ManifestError, match="已經發布"):
        compose.compose(post)
    with pytest.raises(dr.ReviewError):
        dr.mark_sent(post, digest="abc", message_id=1, channel_id=2)
    with pytest.raises(dr.ReviewError):
        dr.review_message(post)
