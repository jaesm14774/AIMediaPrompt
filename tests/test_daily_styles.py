"""風格配方庫（data/inspiration/styles.json + scripts/daily/styles.py）的行為測試。

兩件事要保證：
1. 配方本身是對的 —— 照配方寫進模板的五段文字要過 pack.check_signature（否則一用就被擋），
   而且每個配方都能從自己的 medium 推回自己（輪替靠這個認出「近幾包用過什麼風格」）。
2. 輪替是對的 —— 剛用過的不再建議、家族分散、同一天結果固定、季節配方只在當季、探索與穩定兼顧。
3. 版型（layouts，整張圖怎麼排）是對的 —— 每個版型的 framing 取代任何「構圖可換」配方的 framing 都過特色卡檢查，
   鎖定構圖的配方不配版型，每天的候選固定、相鄰兩天不重複、每個版型都輪得到。
   版型是範本、可自由調整：試做過的指到成品圖（tried_in）、沒試做過的老實標待試、尚未驗證的改寫（framing_alt）
   過同一道關卡，簡報把這些都印出來；程式不強制任何一個。
另外守住公開 repo 的底線：配方與版型裡不出現 IP／藝術家名、不指向收集資料夾的檔案，中文一律繁體
（下面兩個底線測試是整份 styles.json 一起掃，版型也包含在內）。
"""
import json
import re
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from daily import compose, manifest, pack, styles  # noqa: E402

LIB = styles.load()
RECIPES = LIB["styles"]
IDS = [r["id"] for r in RECIPES]

# 照 Daily/ 裡真的發生過的順序節錄（資料夾, 特色卡 medium）：舊貼文推回風格要認得出來
REAL_PACKS = [
    ("2026-12-13-tan-line-souvenir", "1950s gouache travel-poster painting with visible dry brush strokes and paper grain"),
    ("2026-12-14-worst-hiding-spot", "3D animated comedy movie still"),
    ("2026-12-14-worst-hiding-spot-v2", "3D animated comedy movie still in a super cute chibi style"),
    ("2026-12-14-zoomies-light-trail", "front-flash snapshot with a long shutter and visible soft film grain"),
    ("2026-12-15-clay-face-splat", "Glossy stop-motion claymation still"),
    ("2026-12-16-spicy-great-wave", "traditional Japanese woodblock print with visible washi paper fibers, "
                                    "carved black outlines and soft ink gradients"),
    ("2026-12-17-timer-dash", "faded 1970s colour portrait-studio print with soft film grain and warm dye shift"),
    ("2026-12-17-timer-dash-v2", "faded 1970s colour portrait-studio print with soft film grain and warm dye shift"),
    ("2026-12-18-umbrella-freeloader", "Rainy-day gouache storybook illustration with visible dry-brush strokes, "
                                       "paper grain and thin diagonal rain streaks"),
]


# 同一批真實貼文特色卡裡的 framing 原文（節錄；沒列的就是舊貼文沒寫）
REAL_FRAMINGS = {
    "2026-12-14-worst-hiding-spot-v2": "full body centered in the picture",
    "2026-12-14-zoomies-light-trail": "taken close from the foot of the bed",
    "2026-12-15-clay-face-splat": "camera under a glass plate looking straight up",
    "2026-12-16-spicy-great-wave": "Vertical full-bleed composition, the eater in the lower third and the wave towering above",
    "2026-12-17-timer-dash-v2": "Straight-on chest-height shot, the group centred, the photobomber's face big and sharp at the top centre",
    "2026-12-18-umbrella-freeloader": "Eye-level three-quarter view, both figures full body in the centre, puddle at their feet",
}


def _real_posts():
    posts = []
    for d, m in REAL_PACKS:
        signature = {"medium": m}
        if d in REAL_FRAMINGS:
            signature["framing"] = REAL_FRAMINGS[d]
        posts.append({"dir": d, "title": d[11:], "pack": {"signature": signature}})
    return posts


def _template_from(recipe, palette=None):
    """照配方把五段特色逐字寫進一個最小模板（讀者會做的事）。"""
    parts = [recipe["medium"], palette or recipe["palette"], recipe["light"], recipe["framing"], recipe["anchor"]]
    return "A <subject> doing <action>. " + ". ".join(parts) + "."


def _signature(recipe, palette=None):
    return {"series": "test series", "medium": recipe["medium"], "palette": palette or recipe["palette"],
            "light": recipe["light"], "framing": recipe["framing"], "anchor": recipe["anchor"]}


# ── 1. 配方庫本身 ─────────────────────────────────────────────

@pytest.mark.parametrize("recipe", RECIPES, ids=IDS)
def test_every_recipe_can_be_written_into_a_template_that_passes_the_signature_gate(recipe):
    # Given 配方的五段文字（含每個換色票）；When 逐字寫進模板；Then 特色卡檢查不會擋
    for palette in [None, *recipe.get("palette_alts", [])]:
        pack.check_signature(_template_from(recipe, palette), _signature(recipe, palette))


def test_the_signature_gate_really_rejects_a_slot_marker_or_a_label_only_medium():
    # 上一個測試「全部通過」要有意義，閘門本身得真的會擋：配方裡混進 <空格>、或 medium 退化成風格標籤都會被擋
    recipe = next(r for r in RECIPES if r["status"] == "proven")
    for field, bad in (("palette", "<subject> palette"), ("anchor", "a <prop> in the corner"), ("medium", "3d render")):
        broken = {**recipe, field: bad}
        with pytest.raises(manifest.ManifestError):
            pack.check_signature(_template_from(broken), _signature(broken))


def test_recipe_ids_are_unique_and_every_recipe_is_complete():
    all_ids = [*IDS, *(e["id"] for e in LIB["legacy"])]
    assert len(all_ids) == len(set(all_ids))
    for r in RECIPES:
        assert r["status"] in styles.STATE_LABEL, r["id"]
        assert re.fullmatch(r"[a-z]+", r["family"]), r["id"]
        assert all(str(r.get(k) or "").strip() for k in ("zh", "look", "suits", "avoid", *styles.SIGNATURE_FIELDS)), r["id"]
        assert r["match"] and all(isinstance(k, str) and k.strip() for k in r["match"]), r["id"]
        assert 3 <= len(r["checks"]) <= 5 and all(c.strip() for c in r["checks"]), r["id"]
        assert r.get("palette_alts"), f"{r['id']} 至少要有一組換色票，同配方才能換色重用"
        assert all(m in range(1, 13) for m in r.get("months", [])), r["id"]


def test_status_tells_the_truth_about_what_was_actually_made():
    for r in RECIPES:
        if r["status"] == "proven":
            assert r["proven_in"], f"{r['id']} 標 proven 就要指出發布過的貼文"
        elif r["status"] == "tried":
            assert r.get("drafted_in"), f"{r['id']} 標 tried 就要指出生過圖的草稿資料夾"
        else:
            assert not r.get("proven_in") and not r.get("drafted_in"), f"{r['id']} 沒用過就不該有紀錄"
    assert {r["id"] for r in RECIPES if r["status"] == "proven"}, "至少要有一個真的發布過的風格當基準"


DAILY = Path(__file__).resolve().parents[1] / "Daily"
REFS = [(r["id"], r["status"], d) for r in RECIPES for d in (r["proven_in"] if r["status"] == "proven" else r.get("drafted_in", []))]


@pytest.mark.parametrize("sid,status,folder", REFS, ids=[f"{a}:{c}" for a, _, c in REFS])
def test_the_posts_a_recipe_points_to_really_back_up_its_status(sid, status, folder):
    # 在這份 checkout 找得到資料夾時才驗；找不到（新貼文還沒提交、圖片不進 git）就略過，不讓測試因環境而紅
    post = DAILY / folder / "post.json"
    if not post.exists():
        pytest.skip(f"這份 checkout 沒有 Daily/{folder}")
    if status == "proven":
        review = json.loads(post.read_text(encoding="utf-8")).get("review") or {}
        assert review.get("status") == "published", f"{sid} 標 proven，但 {folder} 沒有發布紀錄"
    else:
        media = DAILY / folder / "media"
        if not media.exists():
            pytest.skip(f"Daily/{folder}/media 不進 git，這份 checkout 沒有")
        assert any(p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"} for p in media.iterdir()), \
            f"{sid} 標 tried，但 {folder}/media 裡沒有圖"


@pytest.mark.parametrize("recipe", RECIPES, ids=IDS)
def test_each_recipe_is_recognised_from_its_own_medium_and_no_other(recipe):
    # 輪替靠 medium 推回風格：自己的 medium 要推到自己，且不含別人的關鍵字（不然會張冠李戴）
    assert styles.infer({"medium": recipe["medium"]}, LIB)["id"] == recipe["id"]
    lowered = recipe["medium"].lower()
    for other in [*RECIPES, *LIB["legacy"]]:
        if other["id"] != recipe["id"]:
            assert not any(k.lower() in lowered for k in other["match"]), (recipe["id"], other["id"])


def test_published_and_model_default_looks_are_recognised_from_real_signatures():
    got = [(d, (styles.infer({"medium": m}, LIB) or {}).get("id")) for d, m in REAL_PACKS]
    assert dict(got) == {
        "2026-12-13-tan-line-souvenir": "travel-poster-gouache",
        "2026-12-14-worst-hiding-spot": "legacy-3d",
        "2026-12-14-worst-hiding-spot-v2": "legacy-3d",
        "2026-12-14-zoomies-light-trail": None,
        "2026-12-15-clay-face-splat": "claymation-neon",
        "2026-12-16-spicy-great-wave": "woodblock-indigo",
        "2026-12-17-timer-dash": "studio-print-1970s",
        "2026-12-17-timer-dash-v2": "studio-print-1970s",
        "2026-12-18-umbrella-freeloader": "gouache-storybook",
    }
    assert styles.infer(None, LIB) is None
    assert styles.infer({"medium": ""}, LIB) is None


def test_public_repo_rules_no_ip_no_artists_no_collection_references():
    text = json.dumps(LIB, ensure_ascii=False).lower()
    banned_en = ["ghibli", "miyazaki", "pokemon", "pokémon", "pikachu", "kirby", "nintendo", "mario", "disney", "pixar",
                 "dreamworks", "sanrio", "hello kitty", "hokusai", "hiroshige", "van gogh", "rembrandt", "vermeer",
                 "monet", "picasso", "in the style of", "style of "]
    banned_zh = ["吉卜力", "宮崎駿", "寶可夢", "神奇寶貝", "卡比", "任天堂", "瑪利歐", "迪士尼", "皮克斯", "三麗鷗",
                 "北齋", "歌川", "梵谷", "林布蘭", "維梅爾", "莫內", "畢卡索", "葛飾"]
    # 收集資料夾是使用者的私人參考（多半是別人的同人圖），不能出現在公開 repo
    banned_refs = ["downloads", "收集", ".png", ".jpg", ".jpeg", ".webp", ".mp4", "\\\\"]
    hits = [w for w in banned_en + banned_zh + banned_refs if w in text]
    assert not hits, hits


def test_chinese_in_the_library_is_traditional():
    assert compose.find_simplified(json.dumps(LIB, ensure_ascii=False)) == []


# ── 2. 輪替邏輯（用合成的小配方庫，不依賴真實配方的數量與內容）──────────

def _medium(sid):
    return f"[{sid}] paper medium"  # 方括號讓 s1 與 s10 不會互相包含，推回風格時不會張冠李戴


def _style(sid, family, status="untested", **extra):
    base = {"id": sid, "zh": f"風格{sid}", "family": family, "status": status, "match": [f"[{sid}]"],
            "look": "長相", "suits": "適合", "avoid": "避開", "proven_in": [], "checks": [f"驗收{sid}"],
            "medium": _medium(sid), "palette": f"{sid} palette", "light": f"{sid} light",
            "framing": f"{sid} framing", "anchor": f"{sid} anchor"}
    base.update(extra)
    return base


def _layout(lid, **extra):
    base = {"id": lid, "zh": f"版型{lid}", "framing": f"{lid} framing", "look": "看圖", "eye_path": "視線",
            "accent": "重點色", "suits": "適合", "avoid": "避開", "checks": [f"驗收{lid}"]}
    base.update(extra)
    return base


def _lib(*entries, layouts=None):
    return {"styles": list(entries), "layouts": list(layouts or []),
            "legacy": [{"id": "legacy-3d", "zh": "3D 預設味", "match": ["3d animated"]}]}


def _post(day, sid, review=None):
    return {"dir": f"2026-12-{day:02d}-{sid}", "title": f"標題{sid}", "review": review,
            "pack": {"signature": {"medium": _medium(sid)}}}


def _ids(picks):
    return [p["id"] for p in picks]


TODAY = date(2026, 12, 19)


def test_suggest_never_repeats_a_style_from_the_last_seven_packs():
    lib = _lib(*[_style(f"s{i}", f"f{i}") for i in range(1, 11)])
    posts = [_post(i, f"s{i}") for i in range(1, 8)]  # s1..s7 都剛用過
    picks = styles.suggest(posts, TODAY, lib, k=3)
    assert set(_ids(picks)) <= {"s8", "s9", "s10"} and len(picks) == 3


def test_suggest_brings_back_the_longest_ago_only_after_never_used_ones():
    lib = _lib(*[_style(f"s{i}", f"f{i}") for i in range(1, 10)])
    posts = [_post(i, f"s{i}") for i in range(1, 9)]  # s1 最久以前，s2..s8 在近 7 包內；s9 從沒用過
    assert _ids(styles.suggest(posts, TODAY, lib, k=2)) == ["s9", "s1"]


def test_suggest_spreads_across_families_and_is_stable_within_a_day():
    lib = _lib(_style("a1", "ink"), _style("a2", "ink"), _style("b1", "print"), _style("c1", "photo"))
    picks = styles.suggest([], TODAY, lib, k=3)
    assert len({p["family"] for p in picks}) == 3
    assert _ids(picks) == _ids(styles.suggest([], TODAY, lib, k=3))


def test_suggest_varies_from_day_to_day_when_nothing_has_been_used():
    lib = _lib(*[_style(f"s{i}", f"f{i}") for i in range(1, 13)])
    firsts = {tuple(_ids(styles.suggest([], date(2026, 12, d), lib, k=3))) for d in range(1, 15)}
    assert len(firsts) > 1


def test_suggest_avoids_the_family_of_the_last_two_packs_but_relaxes_when_it_must():
    lib = _lib(_style("p1", "print"), _style("p2", "print"), _style("k1", "ink"))
    posts = [_post(1, "p1")]  # 剛用過 print 家族
    assert _ids(styles.suggest(posts, TODAY, lib, k=1)) == ["k1"]
    # 只剩同家族可選時還是要給（不是回空）
    only_print = _lib(_style("p1", "print"), _style("p2", "print"))
    assert _ids(styles.suggest([_post(1, "p1")], TODAY, only_print, k=1)) == ["p2"]


def test_suggest_only_offers_seasonal_styles_in_season():
    lib = _lib(_style("snow", "painted", months=[11, 12, 1, 2]), _style("plain", "ink"),
               _style("anytime", "photo", months=[]))  # months 空或沒寫＝全年都可
    assert set(_ids(styles.suggest([], date(2026, 12, 19), lib, k=3))) == {"snow", "plain", "anytime"}
    assert set(_ids(styles.suggest([], date(2026, 7, 19), lib, k=3))) == {"plain", "anytime"}


def test_suggest_mixes_exploration_with_styles_whose_results_were_seen():
    lib = _lib(_style("n1", "f1"), _style("n2", "f2"), _style("n3", "f3"),
               _style("pv", "f4", "proven", proven_in=["x"]), _style("td", "f5", "tried", drafted_in=["y"]))
    picks = styles.suggest([], TODAY, lib, k=3)
    # 三個候選＝兩個待試 + 一個看過成品的（proven／tried）
    assert [p["status"] in styles.SAFE_STATUSES for p in picks] == [False, True, False]


def test_suggest_falls_back_when_one_kind_runs_out():
    only_new = _lib(*[_style(f"n{i}", f"f{i}") for i in range(1, 5)])
    assert len(styles.suggest([], TODAY, only_new, k=3)) == 3
    only_seen = _lib(_style("pv", "f1", "proven", proven_in=["x"]), _style("td", "f2", "tried", drafted_in=["y"]))
    assert set(_ids(styles.suggest([], TODAY, only_seen, k=3))) == {"pv", "td"}


def test_proven_only_offers_nothing_but_styles_that_were_published():
    lib = _lib(_style("n1", "f1"), _style("pv", "f2", "proven", proven_in=["x"]), _style("td", "f3", "tried", drafted_in=["y"]))
    assert _ids(styles.suggest([], TODAY, lib, k=3, proven_only=True)) == ["pv"]


def test_recent_usage_counts_a_redone_pack_once_and_shows_unclassified_ones_honestly():
    rows = styles.recent_usage(_real_posts(), LIB, None)
    assert [r["style"] for r in rows] == ["travel-poster-gouache", "legacy-3d", None, "claymation-neon",
                                          "woodblock-indigo", "studio-print-1970s", "gouache-storybook"]
    assert rows[1]["dir"].endswith("-v2") and rows[5]["dir"].endswith("-v2")  # 重做版：保留最新那包
    assert rows[1]["legacy"] and not rows[0]["legacy"]
    assert rows[2]["zh"].startswith("（未歸類：front-flash snapshot")  # 認不出來就老實寫畫材，不裝作知道


def test_recent_usage_skips_posts_without_a_signature_and_respects_the_window():
    posts = [{"dir": "2026-12-01-old", "title": "舊貼文"}, *[_post(i + 1, f"s{i}") for i in range(1, 11)]]
    rows = styles.recent_usage(posts, _lib(*[_style(f"s{i}", f"f{i}") for i in range(1, 11)]))
    assert len(rows) == styles.RECENT_PACKS and rows[-1]["style"] == "s10"  # s10 沒有被當成 s1


def test_recent_usage_survives_a_malformed_signature_instead_of_hiding_the_whole_section():
    lib = _lib(_style("s1", "f1"))
    posts = [{"dir": "2026-12-01-a", "pack": {"signature": "not a dict"}},
             {"dir": "2026-12-02-b", "pack": "oops"},
             {"dir": "2026-12-03-c", "pack": {"signature": {"medium": None}}},
             _post(4, "s1")]
    rows = styles.recent_usage(posts, lib, None)
    assert [r["style"] for r in rows] == [None, "s1"]
    assert "None" not in rows[0]["zh"] and rows[0]["zh"].startswith("（未歸類：")


def test_real_history_never_gets_a_recently_used_style_suggested():
    recent = {"travel-poster-gouache", "claymation-neon", "woodblock-indigo", "studio-print-1970s", "gouache-storybook"}
    for day in range(19, 31):
        picks = styles.suggest(_real_posts(), date(2026, 12, day), LIB)
        assert len(picks) == styles.PICKS
        assert not recent & set(_ids(picks)), (day, _ids(picks))
        assert len({p["family"] for p in picks}) == len(picks)


# ── 3. 簡報段落 ───────────────────────────────────────────────

def _candidate_ids(lines):
    return [m.group(1) for line in lines if (m := re.match(r"^\d+\. \*\*.*?\*\* `([^`]+)`", line))]


def test_section_lists_recent_styles_and_the_same_candidates_that_suggest_returns():
    lib = _lib(_style("s1", "f1"), _style("s2", "f2"), _style("s3", "f3", "tried", drafted_in=["2026-12-13-demo"]),
               _style("s4", "f4"))
    posts = [_post(1, "s1", review={"status": "approved"})]
    lines = styles.render_section(posts, TODAY, lib)
    text = "\n".join(lines)
    assert "風格s1" in text.split("今日")[0]  # 近 7 包段落有它
    shown = _candidate_ids(lines)
    assert shown == _ids(styles.suggest(posts, TODAY, lib)) and "s1" not in shown
    for s in (s for s in lib["styles"] if s["id"] in shown):  # 每個候選都附五段可逐字貼進模板的文字
        for field in styles.SIGNATURE_FIELDS:
            assert f"- {field}: {s[field]}" in text
    assert "Daily/2026-12-13-demo/media/" in text  # 看過成品的配方指向自己 repo 內的草稿圖
    assert styles.STATE_LABEL["tried"] in text and styles.STATE_LABEL["untested"] in text
    for s in (s for s in lib["styles"] if s["id"] in shown):  # 驗收點要印出來，才貼得進審核簡報
        assert all(c in text for c in s["checks"])


def test_section_flags_the_model_default_look_and_handles_an_empty_history():
    lib = _lib(_style("s1", "f1"))
    posts = [{"dir": "2026-12-14-x", "title": "預設味", "pack": {"signature": {"medium": "3D animated movie still"}}}]
    assert "模型預設味" in "\n".join(styles.render_section(posts, TODAY, lib))
    assert "還沒有帶特色卡的貼文" in "\n".join(styles.render_section([], TODAY, lib))


def test_daily_brief_carries_the_style_section_without_swallowing_a_failure(monkeypatch):
    import inspiration_brief
    monkeypatch.setattr(inspiration_brief, "_daily_posts", _real_posts)
    text = inspiration_brief.build(date(2026, 12, 19), 3, 28)
    assert "## 3b. 風格輪替" in text
    assert "風格庫讀取失敗" not in text  # _style_section 失敗只會留一行，不能因此靜默通過
    assert f"今日 {styles.PICKS} 個候選" in text
    assert "## 3c. 版型" in text and "版型庫讀取失敗" not in text
    assert styles.layout_picks(date(2026, 12, 19), LIB)[0]["framing"] in text


def test_a_broken_layout_section_does_not_hide_the_style_section(monkeypatch):
    import inspiration_brief
    monkeypatch.setattr(inspiration_brief, "_daily_posts", _real_posts)

    def boom(*_a, **_k):
        raise RuntimeError("壞掉了")
    monkeypatch.setattr(styles, "render_layout_section", boom)
    text = inspiration_brief.build(date(2026, 12, 19), 3, 28)
    assert "今日 3 個候選" in text and "版型庫讀取失敗：壞掉了" in text


# ── 4. 版型（整張圖怎麼排）─────────────────────────────────────

LAYOUTS = LIB["layouts"]
LAYOUT_IDS = [e["id"] for e in LAYOUTS]
UNLOCKED = [r for r in RECIPES if not styles.is_locked(r)]


@pytest.mark.parametrize("layout", LAYOUTS, ids=LAYOUT_IDS)
def test_every_layout_can_replace_the_framing_of_every_open_recipe_and_pass_the_signature_gate(layout):
    # Given 一個版型的 framing；When 取代任何「構圖可換」配方的 framing 並逐字寫進模板；Then 特色卡檢查不會擋
    assert UNLOCKED
    for recipe in UNLOCKED:
        mixed = {**recipe, "framing": layout["framing"]}
        pack.check_signature(_template_from(mixed), _signature(mixed))


def test_layout_entries_are_complete_and_distinct():
    assert len(LAYOUT_IDS) == len(set(LAYOUT_IDS)) and not set(LAYOUT_IDS) & set(IDS)
    framings = [e["framing"].lower() for e in LAYOUTS]
    assert len(set(framings)) == len(framings)  # 兩個版型寫成一樣，等於只有一個
    for e in LAYOUTS:
        assert re.fullmatch(r"[a-z]+(-[a-z]+)*", e["id"]), e["id"]
        assert all(str(e.get(k) or "").strip() for k in ("zh", "framing", "look", "eye_path", "accent", "suits", "avoid")), e["id"]
        assert 3 <= len(e["checks"]) <= 4 and all(c.strip() for c in e["checks"]), e["id"]
        assert len(e["framing"]) <= pack.MAX_SIGNATURE_CHARS and not pack.SLOT_RE.search(e["framing"]), e["id"]
        assert all(isinstance(d, str) and d.strip() for d in e.get("tried_in", [])), e["id"]
        assert isinstance(e.get("framing_alt", ""), str), e["id"]


ALTS = [(e["id"], e["framing_alt"]) for e in LAYOUTS if e.get("framing_alt")]
LAYOUT_REFS = [(e["id"], d) for e in LAYOUTS for d in e.get("tried_in", [])]


@pytest.mark.parametrize("lid,alt", ALTS, ids=[a for a, _ in ALTS])
def test_an_untested_rewrite_passes_the_same_gate_and_differs_from_every_other_framing(lid, alt):
    # Given 試做後想到、還沒用圖驗證的改寫；Then 它和 framing 一樣能逐字寫進任何構圖可換的配方，而且不和別的版型撞句
    assert UNLOCKED
    for recipe in UNLOCKED:
        mixed = {**recipe, "framing": alt}
        pack.check_signature(_template_from(mixed), _signature(mixed))
    others = [e["framing"].lower() for e in LAYOUTS] + [a.lower() for i, a in ALTS if i != lid]
    assert alt.lower() not in others


@pytest.mark.parametrize("lid,folder", LAYOUT_REFS, ids=[f"{a}:{b}" for a, b in LAYOUT_REFS])
def test_the_trial_folder_a_layout_points_to_really_has_its_sample_image(lid, folder):
    # 在這份 checkout 找得到成品資料夾時才驗；圖片不進 git，找不到就略過，不讓測試因環境而紅
    media = DAILY / folder / "media"
    if not media.exists():
        pytest.skip(f"Daily/{folder}/media 不進 git，這份 checkout 沒有")
    assert (media / f"{lid}.png").exists(), f"{lid} 寫了 tried_in，但 {folder}/media 裡沒有 {lid}.png"


def test_there_are_enough_layouts_to_rotate_without_repeating_on_consecutive_days():
    assert len(LAYOUTS) >= 2 * styles.LAYOUT_PICKS  # n/k ≥ 2，相鄰兩天才排得開


def test_the_locked_flag_is_a_real_boolean_and_most_recipes_stay_open_to_layouts():
    assert all(isinstance(r.get("locked_framing", False), bool) for r in RECIPES)
    assert {r["id"] for r in RECIPES if styles.is_locked(r)}, "至少有一個風格的構圖就是風格本身（例如照相館合照）"
    assert len(UNLOCKED) >= 6  # 鎖太多，版型就沒有地方用


def test_layout_picks_are_stable_distinct_and_never_repeat_on_consecutive_days():
    n = len(LAYOUTS)
    days = [date.fromordinal(date(2026, 12, 1).toordinal() + i) for i in range(2 * n)]
    sets = [[e["id"] for e in styles.layout_picks(d, LIB)] for d in days]
    assert all(len(s) == styles.LAYOUT_PICKS and len(set(s)) == len(s) for s in sets)
    assert sets == [[e["id"] for e in styles.layout_picks(d, LIB)] for d in days]  # 同一天結果固定
    for a, b in zip(sets, sets[1:]):
        assert not set(a) & set(b), (a, b)  # 相鄰兩天完全不重複
    assert {i for s in sets[:n] for i in s} == set(LAYOUT_IDS)  # 連續 n 天內每個版型都輪得到


def test_layout_picks_cope_with_a_missing_or_short_library():
    assert styles.layout_picks(TODAY, _lib()) == []
    assert styles.layout_picks(TODAY, {"styles": []}) == []  # 舊格式沒有 layouts 這個鍵
    assert styles.layout_picks(TODAY, {}) == []              # 空字典也是「沒有版型」，不能偷偷改讀真實的庫
    two = _lib(layouts=[_layout("a"), _layout("b")])
    assert sorted(_ids(styles.layout_picks(TODAY, two))) == ["a", "b"]


def test_recent_framings_keep_the_raw_text_skip_missing_ones_and_count_a_redone_pack_once():
    posts = [{"dir": "2026-12-01-a", "title": "A", "pack": {"signature": {"framing": " wide shot "}}},
             {"dir": "2026-12-02-b", "title": "B", "pack": {"signature": {"medium": "x"}}},  # 沒寫 framing
             {"dir": "2026-12-03-c", "title": "C", "pack": "oops"},                           # 格式不對
             {"dir": "2026-12-04-d", "title": "D", "pack": {"signature": {"framing": "close crop"}}},
             {"dir": "2026-12-05-d-v2", "title": "D2", "pack": {"signature": {"framing": "close crop"}}}]
    assert [(r["dir"], r["framing"]) for r in styles.recent_framings(posts)] == \
        [("2026-12-01-a", "wide shot"), ("2026-12-05-d-v2", "close crop")]
    many = [{"dir": f"2026-12-{i:02d}-x", "pack": {"signature": {"framing": f"f{i}"}}} for i in range(1, 12)]
    rows = styles.recent_framings(many)
    assert len(rows) == styles.RECENT_PACKS and rows[-1]["framing"] == "f11"


def test_layout_section_shows_what_the_recent_packs_did_and_todays_candidates_verbatim():
    text = "\n".join(styles.render_layout_section(_real_posts(), TODAY, LIB))
    for framing in REAL_FRAMINGS.values():
        assert framing in text  # 近幾包的排法原文（不截斷），讓人一眼看出是不是都「置中、正面」
    picks = styles.layout_picks(TODAY, LIB)
    assert len(picks) == styles.LAYOUT_PICKS and f"今日 {len(picks)} 個版型候選" in text
    for e in picks:
        assert e["framing"] in text and e["zh"] in text and all(c in text for c in e["checks"])
        for d in e.get("tried_in", []):
            assert f"Daily/{d}/media/{e['id']}.png" in text  # 試做過的版型指到成品圖，先看再寫模板
    assert "範本、可自由調整" in text  # 使用者 2026-12-19：版型是很好的範本，不是完全限制


def test_layout_section_is_honest_about_layouts_nobody_tried_and_flags_untested_rewrites():
    lib = _lib(layouts=[_layout("a"), _layout("b", tried_in=["trial-x"], framing_alt="b alt framing")])
    text = "\n".join(styles.render_layout_section([], TODAY, lib))
    assert "待試：沒有試做圖" in text and "先生 1 張" in text   # a 沒試做過，要老實講
    assert "`Daily/trial-x/media/b.png`" in text               # b 指到它的成品圖
    assert "b alt framing" in text and "尚未驗證" in text       # 改寫要標明還沒驗證
    assert styles.layout_sample_line(_layout("c")).startswith("待試")
    assert styles.layout_sample_line(_layout("c", tried_in=[" "])).startswith("待試")  # 空白不算試做過


def test_layout_section_handles_an_empty_history_and_an_empty_library():
    lib = _lib(layouts=[_layout("a")])
    assert "還沒有帶 framing 的貼文" in "\n".join(styles.render_layout_section([], TODAY, lib))
    assert "版型庫是空的" in "\n".join(styles.render_layout_section([], TODAY, _lib()))


def test_style_candidates_say_whether_their_framing_is_locked_or_open_to_a_layout():
    def blocks(lines):  # 候選編號行到下一個空行為一塊（結尾的說明行不算）
        out, cur = {}, None
        for line in lines:
            m = re.match(r"^\d+\. \*\*.*?\*\* `([^`]+)`", line)
            if m:
                cur, out[cur] = m.group(1), []
            elif cur and line.strip():
                out[cur].append(line)
            else:
                cur = None
        return out

    lib = _lib(_style("lk", "f1", locked_framing=True), _style("op", "f2"), layouts=[_layout("x")])
    got = blocks(styles.render_section([], TODAY, lib))
    assert any("構圖鎖定" in x for x in got["lk"]) and not any("構圖可換" in x for x in got["lk"])
    assert any("構圖可換" in x for x in got["op"]) and not any("構圖鎖定" in x for x in got["op"])
    # 版型庫是空的就不要叫人去 3c 挑（3c 只會說庫是空的）
    empty = blocks(styles.render_section([], TODAY, _lib(_style("op", "f2"))))
    assert not any("構圖可換" in x for x in empty["op"])
    # 真實配方庫：每個配方單獨印一次，鎖定與否要和資料一致（鎖定的永遠不會被建議配自由版型）
    for recipe in RECIPES:
        only = {**LIB, "styles": [recipe]}
        one = blocks(styles.render_section([], date(2026, 12, 19), only))[recipe["id"]]
        locked_shown = any("構圖鎖定" in x for x in one)
        assert locked_shown == styles.is_locked(recipe), recipe["id"]
        assert any("構圖可換" in x for x in one) == (not styles.is_locked(recipe)), recipe["id"]


# ── 狀態跟著貼文走：排程發完文不會有人回頭改 styles.json ──────────────

def test_a_published_post_upgrades_its_style_without_editing_the_library():
    lib = _lib(_style("a", "f1"), _style("b", "f2"), _style("c", "f3"))
    drafted = {**_post(2, "b", {"status": "rejected"}), "rounds": [{"kind": "image"}]}
    empty = _post(3, "c")  # 只建了工作區、沒生過圖：仍是待試
    live = styles.live_status([_post(1, "a", {"status": "published"}), drafted, empty], lib)
    assert (live["a"]["status"], live["a"]["proven_in"]) == ("proven", ["2026-12-01-a"])
    assert (live["b"]["status"], live["b"]["drafted_in"]) == ("tried", ["2026-12-02-b"])
    assert live["c"]["status"] == "untested"
    assert lib["styles"][0]["status"] == "untested"  # 不改到傳進來的配方庫


def test_rejected_drafts_are_not_offered_as_samples_once_the_style_is_published():
    lib = _lib(_style("a", "f1", "tried", drafted_in=["good-draft"]))
    rejected = {**_post(1, "a", {"status": "rejected"}), "rounds": [{"kind": "image"}]}
    live = styles.live_status([rejected, _post(2, "a", {"status": "published"})], lib)["a"]
    assert live["status"] == "proven" and live["proven_in"] == ["2026-12-02-a"]
    assert live["drafted_in"] == ["good-draft"]


def test_live_status_never_downgrades_a_proven_style():
    lib = _lib(_style("a", "f1", "proven", proven_in=["old"]))
    post = {**_post(2, "a", {"status": "rejected"}), "rounds": [{"kind": "image"}]}
    assert styles.live_status([post], lib)["a"]["status"] == "proven"


def test_suggest_counts_a_style_published_long_ago_as_already_seen():
    lib = _lib(*[_style(f"s{i}", f"f{i}") for i in range(1, 12)])
    posts = [_post(i, f"s{i}", {"status": "published"}) for i in range(1, 9)]
    picks = styles.suggest(posts, TODAY, lib, k=3)
    seen = [p for p in picks if p["status"] == "proven"]
    assert [p["id"] for p in seen] == ["s1"] and seen[0]["proven_in"] == ["2026-12-01-s1"]


# ── 靈感簡報：避雷要含首幀退回；受眾是全世界 ─────────────────────

def test_rejected_start_frames_reach_the_avoid_list(monkeypatch):
    import inspiration_brief
    posts = [{"dir": "2026-12-20-reel", "review": None,
              "pack": {"rejections": [{"stage": "frames", "reason": "看不出誰偷了帽子", "at": "2026-12-20T05:00:00"}]}},
             {"dir": "2026-12-21-pack", "review": {"status": "rejected", "reason": "太死板", "at": "2026-12-21T05:00:00"}}]
    monkeypatch.setattr(inspiration_brief, "_daily_posts", lambda: posts)
    rows = inspiration_brief.rejected_reasons()
    assert [r["reason"] for r in rows][-2:] == ["看不出誰偷了帽子", "太死板"]


def test_local_festivals_are_flagged_and_never_lead_the_search(monkeypatch):
    import inspiration_brief
    monkeypatch.setattr(inspiration_brief, "_daily_posts", lambda: [])
    text = inspiration_brief.build(date(2026, 12, 22), 3, 28)  # 冬至當天，聖誕還有 3 天
    solstice = next(line for line in text.splitlines() if "Winter Solstice" in line)
    christmas = next(line for line in text.splitlines() if "（Christmas）" in line)
    assert "在地節日" in solstice and "現在就該做" in christmas
    scout = text.split("## 5.")[1]
    assert "Christmas creative visual idea" in scout and "Winter Solstice" not in scout
