"""模板庫：使用者接受過的模板，整理成同一種格式，給其他專案（MediaOverload）直接從資料庫取用。

一列 = 一個模板，填進空格就能用，不必再讀 `Daily/`、`Prompt/` 或懂它們的寫法：

* 空格一律寫成 `<名稱>`；`slots` 依出現順序列出 `{name, hint}`，hint 說明要填什麼。
* 每日模板包：使用者在 Discord 按 ✅（終審）後，跟著 `post.json` 一起寫入；之後被退回就移除。只接受首幀不算。
* 舊頁面（`Prompt/**/*.md`）：使用者 2026-12-28 同意沿用，由 `db import-legacy` 匯入；`abandon/` 底下的不收。
"""
from __future__ import annotations

import io
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from . import manifest
from .pack import SLOT_RE

PICTURE_LONG_SIDE = 1536  # 取用端改圖用的是 1280，留一點裁切空間
ACCEPTED = {"publishing", "published", "needs_attention", "failed"}  # 按過 ✅ 之後才會有的狀態，發布成不成功不影響
UNDECIDED = {"pending", "superseded"}
_SECTION = re.compile(r"^#{2,3}[^\n]*Prompt Template[^\n]*\n(.*?)(?=^#{2,3} |\Z)", re.MULTILINE | re.DOTALL)
_MARKUP = re.compile(r"\*\*|`+|^\s*(?:#{1,6}\s+|>\s?|-{3,}\s*$)", re.MULTILINE)


# ---------------------------------------------------------------- 每日模板包

def accepted_at(data: dict[str, Any]) -> str | None:
    """使用者最後一次終審決定是接受時的時間，否則 None。重新送審還沒按的不算新決定。"""
    finals = [r for r in data.get("past_reviews") or [] if r.get("stage") == "final"] + [data.get("review") or {}]
    decided = [r for r in finals if r.get("status") and r["status"] not in UNDECIDED]
    if not decided or decided[-1]["status"] not in ACCEPTED:
        return None
    return decided[-1].get("accepted_at") or decided[-1].get("at") or data.get("created")


def pack_row(post_id: str, data: dict[str, Any]) -> dict[str, Any]:
    pk = data["pack"]
    template = pk["versions"][-1]["template"]
    names = list(dict.fromkeys(SLOT_RE.findall(template)))
    return {
        "template_id": f"Daily/{post_id}", "source": "pack", "title": str(data.get("title") or ""), "is_film": 0,
        "template": template, "slots": [{"name": name, "hint": name.replace("_", " ")} for name in names],
        "examples": [_only(fill["values"], names) for fill in pk.get("fills") or []],
        "motion_template": pk["motion"][-1]["template"] if pk.get("motion") else None,
    }


def _only(values: dict[str, str], names: list[str]) -> dict[str, str]:
    return {name: values.get(name, "") for name in names}


def pack_pictures(directory: Path, data: dict[str, Any]) -> Iterator[tuple[Path, dict[str, str]]]:
    """(核准的圖, 那張圖的填空)。只收用最後一版模板畫的，圖和模板才對得起來。"""
    version = data["pack"]["versions"][-1]
    names = SLOT_RE.findall(version["template"])
    fills = {fill["name"]: _only(fill["values"], names) for fill in data["pack"].get("fills") or []}
    made = {s["file"]: r for r in data.get("rounds") or [] if r["kind"] == "image" for s in r["samples"]}
    for file in data.get("approved") or []:
        rnd = made.get(file) or {}
        if rnd.get("template_version") == version["id"] and rnd.get("variant") in fills and (directory / file).is_file():
            yield directory / file, fills[rnd["variant"]]


def shrink(path: Path) -> tuple[int, int, bytes]:
    from PIL import Image
    with Image.open(path) as image:
        picture = image.convert("RGB")
    picture.thumbnail((PICTURE_LONG_SIDE, PICTURE_LONG_SIDE), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    picture.save(out, "JPEG", quality=92)
    return *picture.size, out.getvalue()


# ---------------------------------------------------------------- 舊頁面

def _brackets(text: str) -> list[tuple[int, int, str]]:
    """最外層的 [ ... ]；裡面可以再有中括號。"""
    spans, depth, start = [], 0, 0
    for index, mark in enumerate(text):
        if mark == "[":
            start = index if depth == 0 else start
            depth += 1
        elif mark == "]" and depth:
            depth -= 1
            if depth == 0:
                spans.append((start, index + 1, " ".join(text[start + 1:index].split())))
    return spans


def legacy_row(template_id: str, page: str, *, is_film: bool) -> dict[str, Any] | None:
    """一頁 Markdown → 一列。取 `Prompt Template` 段落，沒有就取標題到第一個 `##`；沒有空格的頁面不是模板，回傳 None。"""
    section = _SECTION.search(page)
    title = re.search(r"\A\s*#{1,3} ([^\n]*)", page)
    body = section[1] if section else re.split(r"^## ", re.sub(r"\A\s*#{1,3} [^\n]*\n", "", page), flags=re.MULTILINE)[0]
    text = _MARKUP.sub("", body)
    spans = _brackets(text)
    if not spans:
        return None
    names = {hint: f"slot_{number}" for number, hint in enumerate(dict.fromkeys(hint for *_, hint in spans), 1)}
    pieces, at = [], 0
    for start, end, hint in spans:
        pieces += [text[at:start], f"<{names[hint]}>"]
        at = end
    return {
        "template_id": template_id, "source": "legacy", "title": title[1].strip() if title else template_id.rsplit("/", 1)[-1],
        "is_film": int(is_film), "template": "".join((*pieces, text[at:])).strip(),
        "slots": [{"name": name, "hint": hint} for hint, name in names.items()], "examples": [], "motion_template": None,
    }


def legacy_rows() -> list[dict[str, Any]]:
    folder = manifest.PROJECT_ROOT / "Prompt"
    rows = []
    for path in sorted(folder.rglob("*.md")):
        relative = path.relative_to(folder)
        if "abandon" not in relative.parts:
            rows.append(legacy_row(f"Prompt/{relative.with_suffix('').as_posix()}", path.read_text(encoding="utf-8"),
                                   is_film=relative.parts[0] == "Video"))
    return [row for row in rows if row]


# ---------------------------------------------------------------- 寫入

def _save(cur: Any, row: dict[str, Any], accepted: datetime, now: datetime) -> None:
    row = {**row, "slots": json.dumps(row["slots"], ensure_ascii=False),
           "examples": json.dumps(row["examples"], ensure_ascii=False), "accepted_at": accepted, "updated_at": now}
    cols = list(row)
    # 再匯入一次不改第一次的接受時間（舊頁面沒有自己的接受時間，用的是匯入時間）
    changes = [c for c in cols if c != "accepted_at" or row["source"] == "pack"]
    cur.execute(f"INSERT INTO prompt_templates ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) AS new "
                "ON DUPLICATE KEY UPDATE " + ", ".join(f"{c} = new.{c}" for c in changes), tuple(row.values()))


def write_pack(cur: Any, directory: Path, data: dict[str, Any], accepted: datetime | None, now: datetime) -> None:
    """跟著 write_post 的交易一起寫：接受的那一刻存下來就固定，沒接受（或後來退回）的不留。

    接受之後又改了模板或填空、還沒重新接受時，不能把使用者沒看過的版本存進來。
    """
    template_id = f"Daily/{directory.name}"
    if accepted is None or not (data.get("pack") or {}).get("versions"):
        cur.execute("DELETE FROM prompt_templates WHERE template_id = %s", (template_id,))  # 圖跟著刪
        return
    cur.execute("SELECT accepted_at FROM prompt_templates WHERE template_id = %s", (template_id,))
    kept = cur.fetchone()
    waiting = (data.get("review") or {}).get("status") in UNDECIDED  # 重新送審中：內容可能已經不是接受過的那份
    if waiting or (kept and kept["accepted_at"] == accepted):
        return
    _save(cur, pack_row(directory.name, data), accepted, now)
    cur.execute("DELETE FROM prompt_template_pictures WHERE template_id = %s", (template_id,))
    for path, fills in pack_pictures(directory, data):
        file = path.name
        try:
            width, height, image = shrink(path)
        except Exception as exc:  # noqa: BLE001 — Pillow 對壞圖會丟好幾種例外；圖壞掉不能連累貼文紀錄
            print(f"[WARN] 模板庫：{directory.name}/{file} 讀不了，先不收：{exc}", file=sys.stderr, flush=True)
            continue
        cur.execute("INSERT INTO prompt_template_pictures (template_id, file, fills, width, height, image) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    (template_id, file, json.dumps(fills, ensure_ascii=False), width, height, image))


def write_legacy(cur: Any, now: datetime) -> int:
    """整批換成現在的舊頁面：移到 abandon/ 或刪掉的頁面會跟著移除，重跑安全。"""
    rows = legacy_rows()
    if not rows:
        raise manifest.ManifestError(f"{manifest.PROJECT_ROOT / 'Prompt'} 沒有任何可用的模板頁面")
    for row in rows:
        _save(cur, row, now, now)
    cur.execute(f"DELETE FROM prompt_templates WHERE source = 'legacy' AND template_id NOT IN ({', '.join(['%s'] * len(rows))})",
                [row["template_id"] for row in rows])
    return len(rows)
