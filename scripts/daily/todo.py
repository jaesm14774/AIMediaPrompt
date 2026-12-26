"""最近幾天還沒做完的事：清單只讀 Daily/*/post.json；只有 drop（放棄一包）會寫入 `abandoned`。

排程每天只接續 Reel，被退回的圖片包、做好沒送審的包就一直躺著（2026-12-23 的噴嚏包與 blanket-hog）。
開新題材前先跑一次，照順序處理。
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import manifest

DEFAULT_DAYS = 7
MAX_REDOS = 2  # SKILL.md：同一個原貼文最多重做 2 次，第 3 次仍被退回就請使用者決定
_NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})-(.+?)(?:-v(\d+))?$")


def _parse(name: str) -> tuple[str, str, int]:
    match = _NAME.match(name)
    if not match:
        return "", name, 1
    day, slug, version = match.groups()
    return day, slug, int(version or 1)


def _video_step(data: dict[str, Any]) -> str:
    frames = data.get("frames_review") or {}
    status = frames.get("status")
    if status == "accepted":
        return "首幀已接受：接著生片（已生過的不重生）→ compile → compose → 送終審"
    if status == "pending":
        return "首幀等使用者按，不要重送"
    if status == "rejected":
        return f"首幀被退回：依原因重生（已重生過就直接送驗證）｜原因：{frames.get('reason', '')[:80]}"
    return "首幀還沒送驗證"


def collect(root: Path | None = None, *, days: int = DEFAULT_DAYS, today: date | None = None) -> dict[str, list[str]]:
    today = today or date.today()
    cutoff = (today - timedelta(days=days)).isoformat()
    posts = []
    for path in sorted((root or manifest.DAILY_ROOT).glob("*/post.json")):
        try:
            posts.append((path.parent.name, manifest.load(path.parent)))
        except (OSError, ValueError):
            continue
    newest: dict[str, int] = {}
    finished: dict[str, str] = {}  # 標題 → 送過審或發過的包裡最晚的建立時間（改做成 -reel、-nano 時 slug 不同、標題相同）
    for name, data in posts:
        day, slug, version = _parse(name)
        sent = data.get("review") or data.get("publish")
        # 只建了工作區的新版本不算數；影片包建好就會列在 Reel 那一欄，算數
        if sent or data.get("rounds") or data.get("abandoned") or (data.get("pack") or {}).get("kind") == "video":
            newest[slug] = max(version, newest.get(slug, 1))
        if sent and data.get("title"):
            finished[data["title"]] = max(data.get("created", ""), finished.get(data["title"], ""))

    found: dict[str, list[str]] = {"reel": [], "redo": [], "unsent": [], "publish": [], "waiting": []}
    for name, data in posts:
        day, slug, version = _parse(name)
        if day and day < cutoff:
            continue
        superseded = version < newest.get(slug, 1)
        review = data.get("review") or {}
        status = review.get("status")
        receipts = data.get("publish") or []
        done = {r.get("platform") for r in receipts if r.get("status") in {"published", "unconfirmed"}}
        failed = sorted({r["platform"] for r in receipts if r.get("status") == "failed" and r.get("platform") not in done})
        unsure = sorted({r["platform"] for r in receipts if r.get("status") == "unconfirmed"})
        if failed:
            found["publish"].append(f"{name}：{'、'.join(failed)} 沒發出（重新送審只會補發沒發的）")
        if unsure:
            found["publish"].append(f"{name}：{'、'.join(unsure)} 待確認（到帳號上看，不要重發）")
        if superseded or receipts or data.get("abandoned"):
            continue
        # 只有「比這包晚建立」的同標題貼文送審過，才算做完；重做版與接續的 Reel 不會被舊版蓋掉
        if not review and finished.get(data.get("title", ""), "") > data.get("created", ""):
            continue
        pk = data.get("pack") or {}
        if status == "rejected":
            if version > MAX_REDOS:
                found["waiting"].append(f"{name}：重做 {MAX_REDOS} 次仍被退回，請使用者決定方向")
            elif review.get("reason"):
                found["redo"].append(f"{name}：建 {slug}-v{version + 1} 依原因重做｜原因：{review['reason'][:120]}")
        elif status == "pending":
            found["waiting"].append(f"{name}：終審等使用者按")
        elif not status and pk.get("kind") == "video":
            found["reel"].append(f"{name}：{_video_step(data)}")
        elif not status and data.get("rounds"):
            found["unsent"].append(f"{name}：有生圖但沒送審（接著做完；要放棄用 todo --drop {name} --reason 原因）")
    return found


def drop(directory: Path, reason: str) -> None:
    """放棄一包（畫不出來、改用別的做法）：之後不再列入清單。刪掉 post.json 的 abandoned 就復原。"""
    if not reason.strip():
        raise manifest.ManifestError("放棄要寫原因（--reason）")
    data = manifest.load(directory)
    if any((data.get(key) or {}).get("status") == "pending" for key in ("review", "frames_review")):
        raise manifest.ManifestError("這包還在 Discord 等使用者按，按鈕仍可發布，不能標成放棄")
    data["abandoned"] = {"reason": reason.strip(), "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    manifest.save(directory, data)


_TITLES = (("reel", "1. 沒做完的 Reel（最優先）"), ("redo", "2. 被退回還沒重做"), ("unsent", "3. 做好沒送審"),
           ("publish", "4. 發布待處理（回報給使用者）"), ("waiting", "等使用者（不用動）"))


def report(root: Path | None = None, *, days: int = DEFAULT_DAYS, today: date | None = None) -> str:
    found = collect(root, days=days, today=today)
    lines = []
    for key, title in _TITLES:
        if found[key]:
            lines += [f"## {title}", *[f"- {row}" for row in found[key]], ""]
    return "\n".join(lines).strip() or f"最近 {days} 天沒有未完成的事：可以開新題材。"
