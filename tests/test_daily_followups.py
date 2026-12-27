"""2026-12-20～26 發文回顧的修正：繁簡誤判、社團圖解卡提早檢查、發布結果訊息、未完成清單、配樂。"""
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import daily_post  # noqa: E402
from daily import compose, discord_review as dr, manifest, pack, publish, todo, video  # noqa: E402

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
GROUPS = {"fbgroup_1": {"id": "1", "name": "Alpha Group", "short": "Alpha"}}


def test_taiwan_standard_characters_are_not_called_simplified():
    assert compose.find_simplified("偷吃秘密、床邊、山峰、嘴唇、爐灶、花痴、肥皂、肉粽，制度") == []
    assert compose.find_simplified("占卜、托盤、伙伴、划船、游泳、仆倒") == []  # 單字轉換會誤改的合法用字
    assert compose.find_simplified("这个图片") == sorted({"这", "个", "图"})
    assert compose.find_simplified("游戏画面") == sorted({"戏", "画"})
    assert compose.find_simplified("旅游的女仆拜托你策划") == sorted({"游", "仆", "托", "划"})


def _pack(template):
    return {"slots": ["pet"], "kind": "image", "versions": [{"id": "v1", "template": template}],
            "fills": [{"name": f"f{i}", "label": f"f{i}", "values": {"pet": f"cat {i}"}, "edits": []}
                      for i in range(4)]}


def test_group_card_fit_is_checked_before_any_image_is_made():
    compose.check_group_card_fits(_pack("A tiny <pet> sneezes over a tower."))
    with pytest.raises(manifest.ManifestError, match="圖解卡"):
        compose.check_group_card_fits(_pack("A tiny <pet> sneezes. " + "very long scene description\n" * 80))


def test_an_overlong_template_is_refused_at_pack_init_when_groups_exist(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(publish, "GROUPS", GROUPS)
    post = manifest.create("long", "長模板", date="2026-12-23", root=tmp_path)
    look = {"series": "s", "medium": "soft clay figures with visible fingerprints", "palette": "black and one pink",
            "light": "neon rim light", "framing": "side view", "anchor": "a small tower"}
    template = "A <pet> sneezes. " + ". ".join(v for k, v in look.items() if k != "series") + ".\n" * 80
    files = {"t.txt": template, "f.json": str([{"name": f"f{i}", "values": {"pet": f"cat {i}"}} for i in range(4)]),
             "s.json": str(look)}
    for name, text in files.items():
        (tmp_path / name).write_text(text.replace("'", '"'), encoding="utf-8")
    code = daily_post.main(["pack-init", str(post), "--template-file", str(tmp_path / "t.txt"),
                            "--fills-file", str(tmp_path / "f.json"), "--signature-file", str(tmp_path / "s.json")])
    assert code == 2 and "圖解卡" in capsys.readouterr().err
    assert not manifest.load(post).get("pack")  # 沒存檔：縮短模板再跑一次即可


def test_result_message_names_groups_and_drops_the_raw_bridge_dump(monkeypatch):
    monkeypatch.setattr(publish, "GROUPS", GROUPS)
    error = ('bridge HTTP 502：facebook_group: 已按下發佈但平台沒有確認結果 '
             'Create response: {"data":{"story_create":{}}} Screenshot: C:\\logs\\x.png')
    text = dr.result_message("2026-12-26-scale", {"ok": False, "receipts": [
        {"platform": "facebook_profile", "status": "failed", "error": "Locator.wait_for: Timeout\nCall log:\n  - x"},
        {"platform": "twitter", "status": "published", "url": None},
        {"platform": "fbgroup_1", "status": "unconfirmed", "error": error}]})
    assert "Alpha" in text and "fbgroup_1" not in text
    assert "story_create" not in text and "Screenshot" not in text and "Call log" not in text
    assert "不要重發" in text and "個人 FB：沒發出去" in text


def _post(root, day, slug, **fields):
    directory = manifest.create(slug, slug, date=day, root=root)
    manifest.save(directory, {**manifest.load(directory), **fields})
    return directory


def test_todo_lists_rejected_unsent_and_failed_work_in_priority_order(tmp_path):
    image = {"kind": "image"}
    _post(tmp_path, "2026-12-23", "sneeze", pack=image, review={"status": "rejected", "reason": "噴嚏要從鼻子出來"})
    _post(tmp_path, "2026-12-20", "hat", pack=image, review={"status": "rejected", "reason": "看不出偷帽子"})
    _post(tmp_path, "2026-12-23", "hat-v2", pack=image, review={"status": "pending"})
    _post(tmp_path, "2026-12-23", "blanket-hog", pack=image, rounds=[{"id": "r01"}])
    _post(tmp_path, "2026-12-25", "mirror", pack={"kind": "video"}, frames_review={"status": "accepted"})
    _post(tmp_path, "2026-12-20", "tree", review={"status": "needs_attention"},
          publish=[{"platform": "facebook_profile", "status": "failed"}, {"platform": "twitter", "status": "published"}])
    _post(tmp_path, "2026-12-01", "old", pack=image, review={"status": "rejected", "reason": "太舊"})

    found = todo.collect(tmp_path, today=date(2026, 12, 26))

    assert [r.split("：")[0] for r in found["redo"]] == ["2026-12-23-sneeze"]  # hat 已有 v2；old 超過 7 天
    assert "sneeze-v2" in found["redo"][0]
    assert [r.split("：")[0] for r in found["unsent"]] == ["2026-12-23-blanket-hog"]
    assert "首幀已接受" in found["reel"][0]
    assert "2026-12-20-tree" in found["publish"][0] and "facebook_profile" in found["publish"][0]
    text = todo.report(tmp_path, today=date(2026, 12, 26))
    assert text.index("沒做完的 Reel") < text.index("被退回還沒重做") < text.index("做好沒送審")


def test_todo_skips_work_finished_elsewhere_or_dropped(tmp_path):
    image, rounds = {"kind": "image"}, [{"id": "r01"}]
    for slug, fields in (("tree", {}), ("tree-reel", {"review": {"status": "published"}}), ("fur", {})):
        directory = manifest.create(slug, "同一棵樹" if slug.startswith("tree") else slug, date="2026-12-23", root=tmp_path)
        created = "2026-12-23T10:05:00" if slug == "tree-reel" else "2026-12-23T10:00:00"
        manifest.save(directory, {**manifest.load(directory), "created": created, "pack": image, "rounds": rounds,
                                  **fields})
    _post(tmp_path, "2026-12-23", "sneeze", pack=image, review={"status": "rejected", "reason": "鼻子"})
    _post(tmp_path, "2026-12-24", "sneeze-v2", pack=image)  # 只建了工作區就中斷：不能讓原包從清單消失

    def names(key):
        return [r.split("：")[0] for r in todo.collect(tmp_path, today=date(2026, 12, 26))[key]]

    assert names("unsent") == ["2026-12-23-fur"]  # tree 已用同一個標題做成 Reel 送審
    assert names("redo") == ["2026-12-23-sneeze"]

    with pytest.raises(manifest.ManifestError, match="原因"):
        todo.drop(tmp_path / "2026-12-23-fur", "  ")
    todo.drop(tmp_path / "2026-12-23-fur", "模型畫不出靜電吸毛")
    assert names("unsent") == []


def test_todo_never_hides_a_later_redo_or_reel_with_the_same_title(tmp_path):
    def make(slug, minute, **fields):
        directory = manifest.create(slug, f"題材 {slug[0]}", date="2026-12-23", root=tmp_path)
        manifest.save(directory, {**manifest.load(directory), "created": f"2026-12-23T10:{minute:02d}:00", **fields})
        return directory

    make("a", 1, pack={"kind": "image"}, review={"status": "rejected", "reason": "看不懂"})
    make("a-v2", 2, pack={"kind": "image"}, rounds=[{"id": "r01"}])
    reel = make("a-reel", 3, pack={"kind": "video"}, frames_review={"status": "accepted"})
    make("b", 4, pack={"kind": "image"}, review={"status": "rejected", "reason": "呆版"})
    make("b-v2", 5, pack={"kind": "video"})

    found = todo.collect(tmp_path, today=date(2026, 12, 26))
    dropped = {"abandoned": {"reason": "x"}}
    dr._keep_past_review(dropped, "frames_review")
    assert dropped == {}  # 首幀或終審重新送出就清掉放棄標記

    assert [r.split("：")[0] for r in found["unsent"]] == ["2026-12-23-a-v2"]
    assert [r.split("：")[0] for r in found["reel"]] == ["2026-12-23-a-reel", "2026-12-23-b-v2"]
    assert found["redo"] == []  # a 有 v2、b 有影片版 v2：都不能再叫人建一次

    manifest.save(reel, {**manifest.load(reel), "frames_review": {"status": "pending"}})
    with pytest.raises(manifest.ManifestError, match="等使用者"):
        todo.drop(reel, "不做了")


def test_brief_flags_tricks_repeated_across_topics():
    import inspiration_brief

    def post(folder, template):
        return {"dir": folder, "pack": {"versions": [{"template": template}]}}

    posts = [post("2026-12-20-a", "a cat, one eye winking, tongue out"),
             post("2026-12-21-b", "a dog, one eye winking, tongue sticking out"),
             post("2026-12-21-b-v2", "a dog, one eye winking, tongue out"),  # 同一題材只算一次
             post("2026-12-22-c", "a fox sticks out its tongue"),
             post("2026-12-23-d", "a quiet lake at dawn")]
    assert inspiration_brief.repeated_tics(posts) == ["吐舌頭（近 4 個題材有 3 個）"]


def _clip(path, color, seconds=1, tone=True):
    sound = ["-f", "lavfi", "-i", f"sine=frequency=440:d={seconds}"] if tone else []
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color={color}:s=180x320:d={seconds}:r=24",
                    *sound, "-shortest", "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def _music(path, seconds):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency=220:d={seconds}", str(path)],
                   check=True)
    return path


@pytest.mark.skipif(not HAS_FFMPEG, reason="需要 ffmpeg")
@pytest.mark.parametrize("tracks", [1, 2])
@pytest.mark.parametrize("tone", [True, False])
def test_music_is_mixed_in_without_changing_the_length(tmp_path, tracks, tone):
    clips = [_clip(tmp_path / "a.mp4", "red", tone=tone), _clip(tmp_path / "b.mp4", "blue", tone=tone)]
    music = [_music(tmp_path / f"m{i}.wav", 0.3 if i else 5) for i in range(tracks)]  # 太長、太短都要對齊
    video.concat(clips, tmp_path / "final.mp4", music=music)
    info = video.probe(tmp_path / "final.mp4")
    assert info["audio"] and info["duration"] == pytest.approx(2.0, abs=0.2)


def test_wrong_number_of_music_tracks_is_refused(tmp_path):
    with pytest.raises(manifest.ManifestError, match="配樂"):
        video.concat([tmp_path / "a", tmp_path / "b", tmp_path / "c"], tmp_path / "f.mp4",
                     music=[tmp_path / "m1", tmp_path / "m2"])
