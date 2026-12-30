"""每日流程的 MySQL 紀錄：貼文、模板、生成、審核、文案、發布收據、情報與每次執行。

分工：`post.json` 仍是流程讀寫的工作檔（發布判斷只看它），每次 `manifest.save` 後同一份內容寫進 MySQL。

* 寫資料庫失敗只警告、不丟例外：`publish._send` 是貼文已經送出後才存檔，這時丟例外會中斷其他平台並把狀態記錯。
* 沒寫進去的（資料庫沒開、手改檔案、舊程式碼的監聽程式）由 `sync` 補上：比對指紋，不同才重寫，重跑安全。
* 只收 `Daily/` 底下的貼文，測試用的暫存工作區不會進來。
* 沒有設定檔就完全不連線，流程照舊。設定由 `ops/setup_db.ps1` 產生。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

from . import manifest, templates

# 放檔案而不是環境變數：脫離終端機的 Discord 監聽程式與排程都讀得到
CONFIG = Path(os.getenv("DAILY_MYSQL_ENV") or manifest.PROJECT_ROOT / "config" / "credentials" / "mysql.env")
SCHEMA_FILE = Path(__file__).with_name("schema.sql")
SOURCE_VERSION = "2"  # 改了欄位對應就加 1：全部貼文的指紋會變，下次 sync 會重寫一遍
TABLES = ("posts", "pack_templates", "pack_fills", "rounds", "samples", "discord_reviews", "captions",
          "publications", "social_groups", "documents", "radar_entries", "runs",
          "prompt_template_pictures", "prompt_templates")
TEXT_SUFFIXES = {".md", ".txt", ".json", ".jsonl"}
SCORE_COLUMNS = (*manifest.DIMENSIONS, *manifest.SOFT_TARGETS)
QUIET_COMMANDS = {"status", "pack-status", "pack-verify", "frames", "db"}  # 只讀或自己管資料庫的指令不記 runs
SYNC_COMMANDS = {"new", "discord"}  # 每包的開頭與送審：順便把檔案端的落差補齊

_ready: set[tuple[Any, ...]] = set()  # 每個程序對每個資料庫只檢查一次 schema
last_error = ""  # daily_post.main 擋下指令時留給 runs 的原因


class DatabaseError(manifest.ManifestError):
    pass


def _warn(message: str) -> None:
    print(f"[WARN] MySQL：{message}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------- 連線

def settings() -> dict[str, str] | None:
    if not CONFIG.is_file():
        return None
    lines = CONFIG.read_text(encoding="utf-8-sig").splitlines()
    return {k.strip(): v.strip() for k, _, v in (line.partition("=") for line in lines
                                                 if "=" in line and not line.lstrip().startswith("#"))}


def enabled() -> bool:
    return CONFIG.is_file()


@contextmanager
def transaction() -> Iterator[Any]:
    """每次開新連線：監聽程式可能閒置好幾天，也可能從不同執行緒呼叫。"""
    cfg = settings()
    if not cfg:
        raise DatabaseError(f"沒有資料庫設定（{CONFIG}）：請先執行 ops/setup_db.ps1")
    try:
        import pymysql
    except ImportError as exc:
        raise DatabaseError("缺少 pymysql：pip install -r requirements.txt") from exc
    try:
        connection = pymysql.connect(
            host=cfg["host"], port=int(cfg.get("port") or 3306), user=cfg["user"], password=cfg.get("password", ""),
            database=cfg["database"], charset="utf8mb4", autocommit=False, connect_timeout=5, read_timeout=10,
            write_timeout=10,  # 監聽程式的事件迴圈會等它，不能太久
            cursorclass=pymysql.cursors.DictCursor)
    except (KeyError, ValueError) as exc:
        raise DatabaseError(f"資料庫設定不完整（{CONFIG}）：{exc}") from exc
    except pymysql.MySQLError as exc:
        raise DatabaseError(f"連不上資料庫：{exc}") from exc
    try:
        with connection.cursor() as cur:
            target = (cfg["host"], cfg.get("port"), cfg["database"])
            if target not in _ready:
                for statement in _schema():
                    cur.execute(statement)
                _ready.add(target)
            yield cur
        connection.commit()
    except pymysql.MySQLError as exc:
        raise DatabaseError(f"寫入或查詢失敗：{exc}") from exc
    finally:
        connection.close()  # 沒 commit 的一律由伺服器回滾


def _schema() -> list[str]:
    sql = re.sub(r"^--[^\n]*$", "", SCHEMA_FILE.read_text(encoding="utf-8"), flags=re.MULTILINE)
    return [s.strip() for s in sql.split(";") if s.strip()]


# ---------------------------------------------------------------- 小工具

def _utc(value: Any) -> datetime | None:
    """ISO 字串 → 不帶時區的 UTC。先在這裡換算，否則 MySQL 會依連線時區自己換。"""
    if not value:
        return None
    try:
        when = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return when.astimezone(timezone.utc).replace(tzinfo=None) if when.tzinfo else when


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _json(value: Any) -> str | None:
    return None if value is None else json.dumps(value, ensure_ascii=False)


def _number(value: Any) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def _flag(value: Any) -> int | None:
    return None if value is None else int(bool(value))


def _text(value: Any) -> str | None:
    return None if value in (None, "") else str(value)


def _insert(cur: Any, table: str, rows: list[dict[str, Any]], *, update: bool = False) -> None:
    if not rows:
        return
    cols = list(rows[0])
    sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))})"
    if update:
        sql += " AS new ON DUPLICATE KEY UPDATE " + ", ".join(f"{c} = new.{c}" for c in cols)
    cur.executemany(sql, [tuple(row[c] for c in cols) for row in rows])


# ---------------------------------------------------------------- 貼文

def _is_daily(directory: Path) -> bool:
    return directory.resolve().parent == manifest.DAILY_ROOT.resolve()


def _caption_file(directory: Path, platform: str) -> Path:
    from . import compose
    fixed = {"facebook_profile": "facebook.txt", "twitter": "x.txt"}
    return directory / "out" / fixed[platform] if platform in fixed else compose.group_caption_path(directory, platform)


def _read_source(directory: Path) -> tuple[str, dict[str, Any], dict[str, str | None], str]:
    """(post.json 原文, 解析結果, 各平台文案, 指紋)。"""
    raw = (directory / "post.json").read_text(encoding="utf-8")
    data = json.loads(raw)
    digest = hashlib.sha256(f"{SOURCE_VERSION}\n{raw}".encode("utf-8"))
    captions: dict[str, str | None] = {}
    from . import publish  # 延後匯入：publish → manifest → db
    for platform in publish.composed_view(data):
        path = _caption_file(directory, platform)
        captions[platform] = path.read_text(encoding="utf-8") if path.is_file() else None
        digest.update(f"\n{platform}\n{captions[platform]}".encode("utf-8"))
    return raw, data, captions, digest.hexdigest()


def _status(data: dict[str, Any]) -> str:
    review = (data.get("review") or {}).get("status")
    if review:
        return review
    for key, name in (("composed", "composed"), ("approved", "approved"), ("rounds", "generating")):
        if data.get(key):
            return name
    return "new"


def _post_row(post_id: str, raw: str, data: dict[str, Any], digest: str) -> dict[str, Any]:
    pk = data.get("pack") or {}
    sig = pk.get("signature") or {}
    budget, spent = data.get("budget") or {}, data.get("spent") or {}
    try:
        day = date.fromisoformat(post_id[:10])
    except ValueError:
        day = None
    return {
        "post_id": post_id, "post_date": day, "title": str(data.get("title") or ""),
        "kind": pk.get("kind", "image") if pk else "single", "status": _status(data),
        "frames_status": (data.get("frames_review") or {}).get("status"),
        **{key: _text(sig.get(key)) for key in ("series", "medium", "palette", "light", "framing", "anchor")},
        "image_backend": data.get("image_backend"), "master_prompt": _text(data.get("master_prompt")),
        "images_spent": int(spent.get("images") or 0), "videos_spent": int(spent.get("videos") or 0),
        "max_images": budget.get("max_images"), "max_videos": budget.get("max_videos"),
        "created_at": _utc(data.get("created")), "synced_at": _now(), "source_sha256": digest, "doc": raw,
    }


def _sample_row(post_id: str, round_id: str, ordinal: int, sample: dict[str, Any]) -> dict[str, Any]:
    review = sample.get("review") or {}
    scores = review.get("scores") or {}
    return {
        "post_id": post_id, "round_id": round_id, "ordinal": ordinal, "file": sample["file"],
        "verdict": review.get("verdict"), "mean_score": _number(review.get("mean")),
        **{name: _number(scores.get(name)) for name in SCORE_COLUMNS},
        "scores": _json(review.get("scores")), "hard_fails": _json(review.get("hard_fails")),
        "reasons": _json(review.get("reasons")), "fixes": _json(review.get("fixes")),
        "notes": _text(review.get("notes")), "reviewer": _text(review.get("reviewer")),
        "reviewed_at": _utc(review.get("at")), "user_override": _json(review.get("user_override")),
    }


def _review_row(post_id: str, stage: str, review: dict[str, Any]) -> dict[str, Any]:
    return {
        "post_id": post_id, "stage": stage, "message_id": str(review.get("message_id") or ""),
        "channel_id": _text(review.get("channel_id")), "digest": review.get("digest"),
        "status": str(review.get("status") or "unknown"), "reviewer_id": _text(review.get("by")),
        "reason": _text(review.get("reason")), "error": _text(review.get("error")),
        "sent_at": _utc(review.get("sent_at")), "accepted_at": _utc(review.get("accepted_at")),
        "decided_at": _utc(review.get("at")), "raw": _json(review),
    }


def _publication_row(post_id: str, receipt: dict[str, Any], fallback: datetime | None) -> dict[str, Any]:
    return {
        "post_id": post_id, "platform": str(receipt.get("platform") or ""), "status": str(receipt.get("status") or ""),
        "verified": _flag(receipt.get("verified")), "visibility": receipt.get("visibility"),
        "external_id": _text(receipt.get("external_id")),
        "url": _text(receipt.get("url") or (receipt.get("details") or {}).get("post_url")),
        "error": _text(receipt.get("error")),
        "published_at": _utc(receipt.get("at")) or fallback or datetime(1970, 1, 1), "raw": _json(receipt),
    }


def write_post(cur: Any, directory: Path) -> None:
    """把一則貼文整份寫進資料庫。先鎖住該列再讀檔，兩個程序同時存檔時最後寫進去的一定是最新內容。"""
    post_id = directory.name
    cur.execute("INSERT INTO posts (post_id, synced_at, doc) VALUES (%s, %s, '') "
                "ON DUPLICATE KEY UPDATE synced_at = synced_at", (post_id, _now()))
    raw, data, captions, digest = _read_source(directory)
    pk = data.get("pack") or {}
    _insert(cur, "posts", [_post_row(post_id, raw, data, digest)], update=True)
    for table in ("samples", "rounds", "pack_templates", "pack_fills", "captions"):  # 目前狀態：整批換掉
        cur.execute(f"DELETE FROM {table} WHERE post_id = %s", (post_id,))
    _insert(cur, "pack_templates", [
        {"post_id": post_id, "kind": kind, "ordinal": i, "version_id": str(v["id"]), "template": v["template"]}
        for kind, key in (("image", "versions"), ("motion", "motion")) for i, v in enumerate(pk.get(key) or [], 1)])
    _insert(cur, "pack_fills", [
        {"post_id": post_id, "ordinal": i, "name": f["name"], "label": f.get("label"),
         "slot_values": _json(f.get("values") or {}), "motion_values": _json(f.get("motion_values")),
         "edits": _json(f.get("edits"))}
        for i, f in enumerate(pk.get("fills") or [], 1)])
    rounds = data.get("rounds") or []
    _insert(cur, "rounds", [
        {"post_id": post_id, "round_id": r["id"], "kind": r["kind"], "variant": r.get("variant"),
         "template_version": r.get("template_version"), "motion_version": r.get("motion_version"),
         "prompt": r["prompt"], "model": r.get("model") or "", "aspect": r.get("aspect") or "",
         "reference": _text(r.get("reference")), "passed": _flag(r.get("passed")), "created_at": _utc(r.get("created"))}
        for r in rounds])
    _insert(cur, "samples", [_sample_row(post_id, r["id"], i, s)
                             for r in rounds for i, s in enumerate(r.get("samples") or [], 1)])
    from . import publish
    _insert(cur, "captions", [
        {"post_id": post_id, "platform": platform, "caption": captions[platform],
         "media": _json(item.get("media") or []), "weight": item.get("weight")}
        for platform, item in publish.composed_view(data).items()])
    # 以下是歷史：只新增或更新，不刪。post.json 重新送審會蓋掉上一次的 review，這裡會留著。
    reviews = [(r["stage"], r) for r in data.get("past_reviews") or []]
    reviews += [(stage, data[key]) for stage, key in (("final", "review"), ("frames", "frames_review")) if data.get(key)]
    _insert(cur, "discord_reviews", [_review_row(post_id, stage, review) for stage, review in reviews], update=True)
    created = _utc(data.get("created"))
    _insert(cur, "publications", [_publication_row(post_id, r, created) for r in data.get("publish") or []], update=True)
    templates.write_pack(cur, directory, data, _utc(templates.accepted_at(data)), _now())


def record(directory: Path) -> None:
    """manifest.save 之後呼叫。任何失敗都只警告：檔案已經存好，下次 sync 會補上。"""
    try:
        if not enabled() or not _is_daily(directory):
            return
        with transaction() as cur:
            write_post(cur, directory)
    except Exception as exc:  # noqa: BLE001 — 見模組說明：不能讓紀錄失敗影響已經發生的事
        _warn(f"{directory.name} 沒有寫進資料庫（檔案已存，之後 `daily_post.py db sync` 會補上）：{exc}")


# ---------------------------------------------------------------- 文字檔與情報

def _document_files() -> Iterator[tuple[str, str | None, Path]]:
    """(kind, post_id, 路徑)。post.json 已在 posts；out/ 的文案已在 captions。"""
    root, daily = manifest.PROJECT_ROOT, manifest.DAILY_ROOT
    for kind, base, pattern in (("radar", root / "Radar", "**/*"), ("brief", root / "research" / "daily", "*"),
                                ("inbox", root / "research" / "inbox", "*"), ("note", daily, "*"), ("", daily, "*/*")):
        for path in sorted(base.glob(pattern)):
            if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES or path.name.startswith("."):
                continue
            if kind:
                yield kind, None, path
            elif not (path.parent / "post.json").is_file():
                yield "note", None, path  # calibration、版型試做等資料夾
            elif path.name != "post.json":
                yield "post_input", path.parent.name, path


def _document_path(path: Path) -> str:
    try:
        return path.relative_to(manifest.PROJECT_ROOT).as_posix()
    except ValueError:  # Daily 被改到專案外（測試）
        return f"Daily/{path.relative_to(manifest.DAILY_ROOT).as_posix()}"


RADAR_COLUMNS = {"類別": "category", "內容": "content", "對我們的用處": "usefulness", "狀態": "status", "來源": "source"}


def parse_radar(text: str) -> list[dict[str, Any]]:
    """Radar/log.md：每個 `## YYYY-MM-DD` 底下的表格，一列一筆。欄位照表頭名稱對，順序變了也沒關係。"""
    rows: list[dict[str, Any]] = []
    day: date | None = None
    header: list[str] | None = None
    count: dict[date, int] = {}
    for line in text.splitlines():
        if line.startswith("#"):
            found = re.match(r"##\s+(\d{4}-\d{2}-\d{2})", line)
            day, header = date.fromisoformat(found[1]) if found else None, None
            continue
        if day is None or not line.lstrip().startswith("|"):
            header = None if not line.strip() else header
            continue
        cells = [c.strip().replace(r"\|", "|") for c in re.split(r"(?<!\\)\|", line.strip())[1:]]
        cells = cells[:-1] if cells and not cells[-1] else cells
        if header is None:
            header = cells
        elif not all(re.fullmatch(r":?-+:?", c) for c in cells):
            raw = dict(zip(header, cells))
            count[day] = count.get(day, 0) + 1
            rows.append({"entry_date": day, "ordinal": count[day],
                         **{col: _text(raw.get(name)) for name, col in RADAR_COLUMNS.items()},
                         "raw": _json(raw)})
            rows[-1]["content"] = rows[-1]["content"] or line.strip()
    return rows


def sync_documents(cur: Any, errors: dict[str, str]) -> int:
    """文字檔有變才寫；檔案或日期段落不見了也不刪資料庫那份（Radar/ 曾經整個消失過）。單一檔案出錯只跳過它。"""
    cur.execute("SELECT path, sha256 FROM documents")
    known = {row["path"]: row["sha256"] for row in cur.fetchall()}
    changed = 0
    for kind, post_id, path in _document_files():
        name, content = _document_path(path), path.read_bytes().decode("utf-8", errors="replace")
        digest = hashlib.sha256(f"{SOURCE_VERSION}\n{content}".encode("utf-8")).hexdigest()
        if known.get(name) == digest:
            continue
        modified = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).replace(tzinfo=None)
        cur.execute("SAVEPOINT one_document")
        try:
            _insert(cur, "documents", [{"path": name, "kind": kind, "post_id": post_id, "sha256": digest,
                                        "content": content, "modified_at": modified, "synced_at": _now()}], update=True)
            if name == "Radar/log.md":
                entries = parse_radar(content)
                for day in {e["entry_date"] for e in entries}:
                    cur.execute("DELETE FROM radar_entries WHERE entry_date = %s", (day,))
                _insert(cur, "radar_entries", entries)
        except Exception as exc:  # noqa: BLE001 — 回到這個檔案之前，繼續下一個
            cur.execute("ROLLBACK TO SAVEPOINT one_document")
            errors[name] = f"{type(exc).__name__}: {exc}"
            continue
        changed += 1
    return changed


# ---------------------------------------------------------------- 同步、檢查、還原

def _post_dirs() -> list[Path]:
    return sorted(p.parent for p in manifest.DAILY_ROOT.glob("*/post.json"))


def out_of_date() -> list[Path]:
    """檔案和資料庫不一致的貼文。"""
    with transaction() as cur:
        cur.execute("SELECT post_id, source_sha256 FROM posts")
        known = {row["post_id"]: row["source_sha256"] for row in cur.fetchall()}
    stale = []
    for directory in _post_dirs():
        try:
            digest = _read_source(directory)[3]
        except (OSError, ValueError):
            digest = "unreadable"
        if known.get(directory.name) != digest:
            stale.append(directory)
    return stale


def sync() -> dict[str, Any]:
    """把檔案端的落差補進資料庫。單一貼文壞掉不影響其他貼文，會列在 errors。"""
    from . import publish
    result: dict[str, Any] = {"posts": 0, "documents": 0, "errors": {}}
    for directory in out_of_date():
        try:
            with transaction() as cur:
                write_post(cur, directory)
            result["posts"] += 1
        except Exception as exc:  # noqa: BLE001 — 壞檔要列出來，不能擋住其他貼文
            result["errors"][directory.name] = f"{type(exc).__name__}: {exc}"
    with transaction() as cur:
        result["documents"] = sync_documents(cur, result["errors"])
        _insert(cur, "social_groups", [{"platform": key, "group_id": g["id"], "name": g["name"], "short_name": g["short"]}
                                       for key, g in publish.GROUPS.items()], update=True)
    return result


def import_legacy() -> dict[str, int]:
    """把 Prompt/ 的舊頁面匯入模板庫。不放進 sync：沒經過 Discord 的頁面只在使用者要求時才收。"""
    with transaction() as cur:
        return {"legacy_templates": templates.write_legacy(cur, _now())}


def sync_quietly() -> None:
    """流程順手呼叫的版本：沒設定就略過，失敗只警告。"""
    if not enabled():
        return
    try:
        errors = sync()["errors"]
    except Exception as exc:  # noqa: BLE001 — 紀錄失敗不能擋住每日流程
        _warn(f"同步失敗（檔案不受影響，下次會補）：{exc}")
        return
    for name, reason in errors.items():
        _warn(f"{name} 同步失敗：{reason}")


def status() -> dict[str, Any]:
    with transaction() as cur:
        counts = {}
        for table in TABLES:
            cur.execute(f"SELECT COUNT(*) AS n FROM {table}")
            counts[table] = cur.fetchone()["n"]
    return {"rows": counts, "out_of_date": [p.name for p in out_of_date()]}


def restore(name: str) -> list[str]:
    """從資料庫寫回不見的檔案：貼文（post.json 與文案）或文字檔（例如 Radar/log.md）。已存在的檔案一律不動。"""
    with transaction() as cur:
        cur.execute("SELECT doc FROM posts WHERE post_id = %s", (name,))
        post = cur.fetchone()
        cur.execute("SELECT platform, caption FROM captions WHERE post_id = %s AND caption IS NOT NULL", (name,))
        captions = cur.fetchall()
        cur.execute("SELECT path, content FROM documents WHERE path = %s OR post_id = %s", (name.replace("\\", "/"), name))
        documents = cur.fetchall()
    if not post and not documents:
        raise DatabaseError(f"資料庫沒有這則貼文或文件：{name}")
    files: dict[Path, str] = {}
    if post:
        directory = manifest.DAILY_ROOT / name
        fixed = {"facebook_profile": "facebook.txt", "twitter": "x.txt"}
        files[directory / "post.json"] = post["doc"]
        for row in captions:
            files[directory / "out" / fixed.get(row["platform"], f"{row['platform']}.txt")] = row["caption"]
    for row in documents:
        relative = Path(row["path"])
        base = manifest.DAILY_ROOT.parent if relative.parts[0] == "Daily" else manifest.PROJECT_ROOT
        files[base / relative] = row["content"]
    written = []
    for path, content in files.items():
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content.encode("utf-8"))
            written.append(str(path))
    return written


# ---------------------------------------------------------------- 每次執行

def _run_row(argv: list[str]) -> dict[str, Any] | None:
    command = next((a for a in argv if not a.startswith("-")), "")
    if not command or command in QUIET_COMMANDS:
        return None
    target = argv[argv.index(command) + 1:]
    if command == "discord":
        if "send" not in target:  # serve 是常駐程式、ensure 只是檢查
            return None
        command = "discord-send"
        target = target[target.index("--send") + 1:] if "--send" in target else []
    post = Path(target[0]).name if target and not target[0].startswith("-") else None
    return {"run_id": uuid.uuid4().hex, "command": command[:64], "post_id": post[:191] if post else None,
            "argv": _json(argv), "status": "running", "exit_code": None, "error": None, "started_at": _now(),
            "finished_at": None}


def _write_run(row: dict[str, Any]) -> None:
    try:
        with transaction() as cur:
            _insert(cur, "runs", [row], update=True)
    except Exception as exc:  # noqa: BLE001 — 紀錄失敗不能改變指令結果
        _warn(f"這次執行沒有寫進 runs：{exc}")


def logged(main: Callable[[list[str]], int], argv: list[str]) -> int:
    """命令列入口：執行前後各寫一次 runs，所以被中斷的執行會停在 running。"""
    global last_error
    row = _run_row(argv) if enabled() else None
    if row is None:
        return main(argv)
    if argv[0] in SYNC_COMMANDS:
        sync_quietly()
    _write_run(row)
    last_error = ""
    code: Any = 1
    try:
        code = main(argv)
        return code
    except SystemExit as exc:  # argparse 的參數錯誤
        code = exc.code if isinstance(exc.code, int) else 1
        last_error = last_error or ("參數錯誤" if code else "")
        raise
    except BaseException as exc:
        last_error = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        row.update({"status": "success" if code == 0 else "failed", "exit_code": code,
                    "error": last_error or None, "finished_at": _now()})
        _write_run(row)
