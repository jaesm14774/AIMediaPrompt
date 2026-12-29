"""MySQL 紀錄。整合測試要有資料庫設定才跑，且只用另外建立的 <database>_test_* 測試庫。"""
import json
import os

import pytest

from daily import db, discord_review, manifest, publish

REAL_CONFIG = db.CONFIG  # conftest 會在每個測試把 db.CONFIG 換掉，先記下原本的位置


@pytest.fixture(scope="session")
def test_config(tmp_path_factory):
    if not REAL_CONFIG.is_file():
        pytest.skip("沒有資料庫設定（ops/setup_db.ps1）")
    import pymysql
    cfg = dict(line.split("=", 1) for line in REAL_CONFIG.read_text(encoding="utf-8-sig").splitlines() if "=" in line)
    cfg["database"] = f"{cfg['database']}_test_{os.getpid()}"
    try:
        admin = pymysql.connect(host=cfg["host"], port=int(cfg["port"]), user=cfg["user"], password=cfg["password"],
                                connect_timeout=5)
    except pymysql.MySQLError as exc:
        pytest.skip(f"連不上資料庫：{exc}")
    path = tmp_path_factory.mktemp("db") / "mysql.env"
    path.write_text("\n".join(f"{k}={v}" for k, v in cfg.items()), encoding="utf-8")
    with admin.cursor() as cur:
        cur.execute(f"CREATE DATABASE `{cfg['database']}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
    yield path
    with admin.cursor() as cur:
        cur.execute(f"DROP DATABASE `{cfg['database']}`")
    admin.close()


@pytest.fixture
def database(test_config, monkeypatch, tmp_path):
    root = tmp_path / "project"
    (root / "Daily").mkdir(parents=True)
    monkeypatch.setattr(db, "CONFIG", test_config)
    monkeypatch.setattr(manifest, "PROJECT_ROOT", root)
    monkeypatch.setattr(manifest, "DAILY_ROOT", root / "Daily")
    monkeypatch.setattr(publish, "LEDGER", root / "Daily" / "ledger.jsonl")
    with db.transaction() as cur:
        cur.execute("SET FOREIGN_KEY_CHECKS = 0")
        for table in db.TABLES:
            cur.execute(f"DELETE FROM {table}")
    return root


def rows(sql, *params):
    with db.transaction() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def unreachable(monkeypatch, tmp_path):
    path = tmp_path / "down.env"
    path.write_text("host=127.0.0.1\nport=1\nuser=x\npassword=x\ndatabase=x\n", encoding="utf-8")
    monkeypatch.setattr(db, "CONFIG", path)


def new_post(slug="demo"):
    return manifest.create(slug, "標題", date="2026-12-22")


# ---------------------------------------------------------------- 不需要資料庫

def test_saving_survives_a_database_that_is_down(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(manifest, "DAILY_ROOT", tmp_path)
    unreachable(monkeypatch, tmp_path)
    post = new_post()
    assert manifest.load(post)["title"] == "標題"
    assert "沒有寫進資料庫" in capsys.readouterr().err


def test_a_post_outside_daily_is_never_recorded(monkeypatch, tmp_path, capsys):
    unreachable(monkeypatch, tmp_path)
    manifest.create("demo", "t", root=tmp_path)
    assert capsys.readouterr().err == ""  # 連試都不試


def test_radar_rows_follow_the_header_and_keep_escaped_pipes():
    text = ("# 情報紀錄\n\n| 不在日期底下 | x |\n\n## 2026-12-22\n\n| 類別 | 內容 | 截止日 | 狀態 |\n|---|---|---|---|\n"
            "| 工具 | 用 `1k\\|2k` | 12-31 | 官方 |\n| 平台 | 第二列 | | 轉述 |\n\n## 2026-12-21\n\n"
            "| 類別 | 內容 |\n|---|---|\n| 模型 | 舊的 |\n")
    got = db.parse_radar(text)
    assert [(str(r["entry_date"]), r["ordinal"], r["category"], r["content"], r["status"]) for r in got] == [
        ("2026-12-22", 1, "工具", "用 `1k|2k`", "官方"), ("2026-12-22", 2, "平台", "第二列", "轉述"),
        ("2026-12-21", 1, "模型", "舊的", None)]
    assert json.loads(got[0]["raw"])["截止日"] == "12-31"


@pytest.mark.parametrize("argv,command,post", [
    (["image", "2026-12-22-x", "--variant", "a"], "image", "2026-12-22-x"),
    (["discord", "send", "--send", "2026-12-22-x"], "discord-send", "2026-12-22-x"),
    (["publish-due"], "publish-due", None)])
def test_runs_know_their_command_and_post(argv, command, post):
    row = db._run_row(argv)
    assert (row["command"], row["post_id"]) == (command, post)


@pytest.mark.parametrize("argv", [["status", "x"], ["discord", "serve"], ["discord", "ensure"], ["db", "sync"], ["-h"], []])
def test_read_only_and_resident_commands_are_not_logged(argv):
    assert db._run_row(argv) is None


# ---------------------------------------------------------------- 需要資料庫

def test_every_save_is_recorded_and_a_second_sync_changes_nothing(database):
    post = new_post()
    data = manifest.load(post)
    manifest.add_round(data, kind="image", prompt="p", model="nano3", aspect="3:4", files=["media/r01_1.png"])
    manifest.record_review(data, "r01", 1, {"wow": 8, "want_to_try": 8, "craft": 8, "prompt_fidelity": 8, "finish": 7}, [])
    manifest.save(post, data)
    assert rows("SELECT doc FROM posts")[0]["doc"] == (post / "post.json").read_text(encoding="utf-8")
    sample = rows("SELECT * FROM samples")[0]
    assert (sample["file"], sample["verdict"], float(sample["wow"]), float(sample["finish"])) == ("media/r01_1.png", "pass", 8, 7)
    assert rows("SELECT status FROM posts")[0]["status"] == "generating"
    db.sync()
    assert db.sync()["posts"] == 0


def test_sync_picks_up_hand_edits_and_caption_changes(database):
    post = new_post()
    data = manifest.load(post)
    data["composed"] = {"twitter": {"media": ["media/a.png"], "weight": 10}}
    (post / "out").mkdir()
    (post / "out" / "x.txt").write_text("第一版 🧣", encoding="utf-8")
    manifest.save(post, data)
    (post / "out" / "x.txt").write_text("第二版 🧣", encoding="utf-8")
    assert db.status()["out_of_date"] == [post.name]
    assert db.sync()["posts"] == 1
    assert rows("SELECT caption FROM captions")[0]["caption"] == "第二版 🧣"


def test_an_old_review_stays_after_the_post_is_sent_again(database):
    post = new_post()
    for message, status in ((1, "rejected"), (2, "pending")):
        data = manifest.load(post)
        data["review"] = {"status": status, "digest": "d", "message_id": message, "reason": "太暗"}
        manifest.save(post, data)
    got = rows("SELECT message_id, status FROM discord_reviews ORDER BY message_id")
    assert [(r["message_id"], r["status"]) for r in got] == [("1", "rejected"), ("2", "pending")]


def test_a_rejection_made_while_the_database_was_down_is_not_lost(database, monkeypatch, tmp_path):
    post = new_post()
    good = db.CONFIG
    unreachable(monkeypatch, tmp_path)
    discord_review.mark_sent(post, digest="d1", message_id=1, channel_id=9)
    discord_review.decide(post, action="r", user_id="7", allowed={"7"}, button_digest="d1", reason="看不懂笑點")
    discord_review.mark_sent(post, digest="d2", message_id=2, channel_id=9)
    monkeypatch.setattr(db, "CONFIG", good)
    db.sync()
    got = rows("SELECT message_id, status, reason, reviewer_id FROM discord_reviews ORDER BY message_id")
    assert [tuple(r.values()) for r in got] == [("1", "rejected", "看不懂笑點", "7"), ("2", "pending", None, None)]


def test_resending_before_anyone_clicks_leaves_only_one_pending_review(database):
    post = new_post()
    for message in (1, 2):
        discord_review.mark_sent(post, digest=f"d{message}", message_id=message, channel_id=9)
    got = rows("SELECT message_id, status FROM discord_reviews ORDER BY message_id")
    assert [tuple(r.values()) for r in got] == [("1", "superseded"), ("2", "pending")]


def test_one_bad_document_does_not_stop_the_others(database, monkeypatch):
    for name in ("log.md", "direction.md"):
        (database / "Radar").mkdir(exist_ok=True)
        (database / "Radar" / name).write_text("x", encoding="utf-8")
    monkeypatch.setattr(db, "parse_radar", lambda text: 1 / 0)
    result = db.sync()
    assert list(result["errors"]) == ["Radar/log.md"]
    assert [r["path"] for r in rows("SELECT path FROM documents")] == ["Radar/direction.md"]


def test_a_receipt_survives_the_database_dying_mid_publish(database, monkeypatch, tmp_path):
    post = new_post()
    data = manifest.load(post)
    monkeypatch.setattr(publish, "_post", lambda platform, item, submit: {"platform": platform, "status": "published",
                                                                        "verified": True, "external_id": "42"})
    good = db.CONFIG
    unreachable(monkeypatch, tmp_path)
    receipt = publish._send(post, data, "twitter", {})  # 不可以丟例外：貼文已經在外面了
    assert manifest.load(post)["publish"] == [receipt]
    monkeypatch.setattr(db, "CONFIG", good)
    assert rows("SELECT id FROM publications") == ()
    db.sync()
    got = rows("SELECT platform, status, verified, external_id FROM publications")
    assert got[0] == {"platform": "twitter", "status": "published", "verified": 1, "external_id": "42"}


def test_a_failed_platform_and_its_retry_are_both_kept(database):
    post = new_post()
    data = manifest.load(post)
    data["publish"] = [{"platform": "twitter", "status": "failed", "at": "2026-12-22T01:00:00+08:00"},
                       {"platform": "twitter", "status": "published", "at": "2026-12-21T18:00:00+00:00"}]
    manifest.save(post, data)
    got = rows("SELECT status, published_at FROM publications ORDER BY published_at")
    assert [(r["status"], str(r["published_at"])) for r in got] == [
        ("failed", "2026-12-21 17:00:00"), ("published", "2026-12-21 18:00:00")]


def test_lost_files_come_back_from_the_database(database):
    post = new_post()
    log = database / "Radar" / "log.md"
    log.parent.mkdir()
    log.write_text("# 情報\n\n## 2026-12-22\n\n| 類別 | 內容 |\n|---|---|\n| 模型 | 新的 |\n", encoding="utf-8")
    db.sync()
    before = {p: p.read_bytes().replace(b"\r\n", b"\n") for p in (post / "post.json", log)}
    assert rows("SELECT content FROM radar_entries")[0]["content"] == "新的"
    for path in before:
        path.unlink()
    db.sync()  # 檔案不見了，資料庫那份要留著
    assert db.restore(post.name) and db.restore("Radar/log.md")
    assert {p: p.read_bytes().replace(b"\r\n", b"\n") for p in before} == before
    assert db.restore(post.name) == []  # 已存在的檔案不覆蓋


def test_one_broken_post_does_not_stop_the_others(database):
    good, bad = new_post("good"), new_post("bad")
    (bad / "post.json").write_text("{", encoding="utf-8")
    (good / "post.json").write_text((good / "post.json").read_text(encoding="utf-8") + "\n", encoding="utf-8")
    result = db.sync()
    assert result["posts"] == 1 and list(result["errors"]) == [bad.name]


def test_runs_record_success_and_the_reason_for_failure(database):
    def blocked(argv):
        db.last_error = "預算用盡"
        return 2

    assert db.logged(lambda argv: 0, ["image", "a"]) == 0
    assert db.logged(blocked, ["video", "b"]) == 2
    with pytest.raises(RuntimeError):
        db.logged(lambda argv: (_ for _ in ()).throw(RuntimeError("boom")), ["compose", "c"])
    got = {r["command"]: (r["status"], r["exit_code"], r["error"]) for r in rows("SELECT * FROM runs")}
    assert got == {"image": ("success", 0, None), "video": ("failed", 2, "預算用盡"),
                   "compose": ("failed", 1, "RuntimeError: boom")}


# ---------------------------------------------------------------- 模板庫（給 MediaOverload 讀的表）

def template_pack(slug="mirror", status=None, **review):
    """一個有圖的模板包；status 是使用者在 Discord 終審的結果，None 表示還沒送審。"""
    from PIL import Image
    post = new_post(slug)
    (post / "media" / "r01_1.png").parent.mkdir(exist_ok=True)
    Image.new("RGB", (900, 2000), "tan").save(post / "media" / "r01_1.png")
    data = manifest.load(post)
    data["pack"] = {"versions": [{"id": "v1", "template": "draft <critter>"},
                                 {"id": "v2", "template": "A <critter> brushes with a <tool>; the mirror <critter> sulks."}],
                    "fills": [{"name": "cat", "values": {"critter": "tabby cat", "tool": "red brush"}}],
                    "motion": [{"id": "m1", "template": "The <critter> <twist>."}]}
    data["rounds"] = [{"id": "r01", "kind": "image", "variant": "cat", "template_version": "v2", "prompt": "p",
                       "samples": [{"file": "media/r01_1.png", "review": None}]}]
    data["approved"] = ["media/r01_1.png"]
    if status:
        data["review"] = {"status": status, "message_id": 1, **review}
    manifest.save(post, data)
    return post


def kept_templates():
    return {row["template_id"] for row in rows("SELECT template_id FROM prompt_templates")}


def test_an_accepted_pack_can_be_filled_from_the_database_alone(database):
    post = template_pack(status="published", accepted_at="2026-12-25T03:03:03+00:00")
    row = rows("SELECT * FROM prompt_templates")[0]
    assert (row["template_id"], row["source"], str(row["accepted_at"])) == (f"Daily/{post.name}", "pack", "2026-12-25 03:03:03")
    assert row["template"].startswith("A <critter> brushes")
    assert json.loads(row["slots"]) == [{"name": "critter", "hint": "critter"}, {"name": "tool", "hint": "tool"}]
    assert json.loads(row["examples"]) == [{"critter": "tabby cat", "tool": "red brush"}]
    assert row["motion_template"] == "The <critter> <twist>."
    picture = rows("SELECT * FROM prompt_template_pictures")[0]
    assert max(picture["width"], picture["height"]) <= 1536 and picture["image"][:2] == b"\xff\xd8"
    assert json.loads(picture["fills"])["critter"] == "tabby cat"


@pytest.mark.parametrize("review,kept", [
    ({}, False),
    ({"status": "pending"}, False),
    ({"status": "rejected", "accepted_at": "2026-12-17T10:35:22+00:00"}, False),
    ({"status": "cancelled"}, False),
    ({"status": "publishing", "accepted_at": "2026-12-17T10:35:22+00:00"}, True),
    ({"status": "needs_attention", "accepted_at": "2026-12-17T10:35:22+00:00"}, True),
    ({"status": "failed", "accepted_at": "2026-12-17T10:35:22+00:00"}, True),
    ({"status": "published", "at": "2026-12-08T10:00:00+00:00"}, True)],
    ids=["not-sent", "waiting", "taken-back", "cancelled", "publishing", "partly-published", "publish-failed", "old-receipt"])
def test_only_what_the_user_accepted_is_kept(database, review, kept):
    template_pack(**review)
    assert bool(kept_templates()) is kept


def test_accepting_only_the_first_frames_is_not_accepting_the_template(database):
    post = template_pack()
    data = manifest.load(post)
    data["frames_review"] = {"status": "accepted", "accepted_at": "2026-12-29T01:00:00+00:00", "message_id": 5}
    data["past_reviews"] = [{"stage": "frames", "status": "accepted", "accepted_at": "2026-12-29T01:00:00+00:00"}]
    manifest.save(post, data)
    assert kept_templates() == set()


def test_sending_again_keeps_the_template_until_the_user_decides_otherwise(database):
    post = template_pack(status="needs_attention", accepted_at="2026-12-25T02:28:19+00:00")
    data = manifest.load(post)
    data["past_reviews"] = [{"stage": "final", **data["review"]}]
    data["review"] = {"status": "pending", "message_id": 2}
    manifest.save(post, data)
    assert kept_templates() == {f"Daily/{post.name}"}
    data["review"] = {"status": "rejected", "message_id": 2, "reason": "膩了"}
    manifest.save(post, data)
    assert kept_templates() == set() and rows("SELECT file FROM prompt_template_pictures") == ()


def test_an_acceptance_made_while_the_database_was_down_reaches_the_library_later(database, monkeypatch, tmp_path):
    working = db.CONFIG
    unreachable(monkeypatch, tmp_path)
    post = template_pack(status="published", accepted_at="2026-12-25T03:03:03+00:00")
    monkeypatch.setattr(db, "CONFIG", working)
    assert kept_templates() == set()
    db.sync()
    assert kept_templates() == {f"Daily/{post.name}"}


def test_editing_after_acceptance_stores_nothing_new_until_the_user_accepts_again(database):
    post = template_pack(status="published", accepted_at="2026-12-25T03:03:03+00:00")
    data = manifest.load(post)
    data["pack"]["versions"].append({"id": "v3", "template": "An unseen <critter>."})
    manifest.save(post, data)
    data["past_reviews"] = [{"stage": "final", **data["review"]}]
    data["review"] = {"status": "pending", "message_id": 2}
    manifest.save(post, data)
    assert rows("SELECT template FROM prompt_templates")[0]["template"].startswith("A <critter> brushes")
    assert len(rows("SELECT file FROM prompt_template_pictures")) == 1
    data["review"] = {"status": "published", "message_id": 2, "accepted_at": "2026-12-26T03:03:03+00:00"}
    manifest.save(post, data)
    assert rows("SELECT template FROM prompt_templates")[0]["template"] == "An unseen <critter>."


@pytest.mark.parametrize("damage", [lambda png: b"half a picture", lambda png: png.replace(b"IDAT", b"I\0AT", 1), lambda png: png[:len(png) // 2]],
                         ids=["not-a-picture", "broken-chunk", "cut-off"])
def test_a_damaged_picture_does_not_lose_the_template_or_the_post(database, capsys, damage):
    post = template_pack()
    picture = post / "media" / "r01_1.png"
    picture.write_bytes(damage(picture.read_bytes()))
    data = manifest.load(post)
    data["review"] = {"status": "published", "accepted_at": "2026-12-25T03:03:03+00:00", "message_id": 1}
    manifest.save(post, data)
    assert kept_templates() == {f"Daily/{post.name}"} and rows("SELECT status FROM posts")[0]["status"] == "published"
    assert "讀不了" in capsys.readouterr().err


def test_old_pages_are_imported_on_request_in_the_same_format(database):
    folder = database / "Prompt"
    for name, text in {
        "Image/meeting.md": "### 開會\n\n說明。\n\n## Prompt Template\n\n**[IP：例 \"a [red] fox\"]** asleep on [桌子]. [IP：例 \"a [red] fox\"] snores.\n\n## Example\n\nx",
        "Video/peek.md": "### 躲貓貓\n\nA film of [角色].\n\n## Notes\nx",
        "Image/fixed.md": "### 固定\n\nA house.",
        "Image/abandon/old.md": "### 舊\n\nA [thing].",
    }.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
    db.sync()
    assert kept_templates() == set()  # 自動同步不會替使用者接受
    assert db.import_legacy() == {"legacy_templates": 2}
    meeting = rows("SELECT * FROM prompt_templates WHERE template_id = 'Prompt/Image/meeting'")[0]
    assert (meeting["title"], meeting["template"]) == ("開會", "<slot_1> asleep on <slot_2>. <slot_1> snores.")
    assert json.loads(meeting["slots"])[0] == {"name": "slot_1", "hint": 'IP：例 "a [red] fox"'}
    assert rows("SELECT is_film FROM prompt_templates WHERE template_id = 'Prompt/Video/peek'")[0]["is_film"] == 1
    (folder / "Video/peek.md").unlink()
    db.import_legacy()
    again = rows("SELECT template_id, accepted_at FROM prompt_templates")
    assert again == [{"template_id": "Prompt/Image/meeting", "accepted_at": meeting["accepted_at"]}]
