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
