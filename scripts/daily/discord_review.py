"""Discord 人工審核閘門：貼文送進 Discord，使用者按「通過並發布」才會真的發到 FB / X。

沿用 mediaoverload 的作法（同一個 bot token / 頻道 / 允許審核者名單，設定從它的 env 檔在執行時讀取，
不複製進本 repo、不印出）。安全規則：

* 訊息裡顯示的就是將要發出的內容：全部圖片（依發布順序）+ FB 全文與 X 全文（以附檔給原文）+ 內容指紋。
* 只有 `discord_review_allowed_user_ids` 內的人按得動；其他人只會得到「無權限」。
* 按下通過時重新計算內容指紋，與送審當下不同（文案或圖被改過）就拒絕，要重新送審。
* 通過 → 先把狀態搶占成 publishing（防連點、防重複發），再呼叫 publish.run(mode="submit", confirm=指紋)。
* 逾時不會自動發（按鈕不會過期，但沒有人按就什麼都不會發）；退回會把原因記進 post.json。
* 邏輯（decide）與 Discord 傳輸分開，測試不需要連線。

影片包有兩道人工關卡（使用者 2026-12-20）：
1. 首幀階段（stage=frames，狀態存在 post.json 的 `frames_review`）：送 2 張首幀 + 各自的影片 prompt，
   使用者按「接受」才准花 Flow 點數生影片；按「退回」必須附原因，原因寫進 `frames_review` 並多給一批生圖額度。
   這一階段的 ✅ 只寫下 `frames_review`，**絕不會**呼叫 publish.run。
2. 終審階段（stage=final，沿用原本的 `review`）：2 支影片接成的成品，通過才發各社群；退回同樣必須附原因。
兩個階段的按鈕用不同動作碼（fa／fr 與 a／r），舊的待審貼文重啟後照常掛回按鈕。
"""
from __future__ import annotations

import asyncio
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import manifest, pack, publish

ENV_FILE = Path(os.getenv(
    "MEDIAOVERLOAD_ENV", r"C:\Users\jaesm14774\Desktop\self_project\mediaoverload\media_overload.env"))
ACCEPT, REJECT = "a", "r"
ACCEPT_ALL = "aa"  # 通過，而且這一包進全部社團（略過輪替）
FRAMES_ACCEPT, FRAMES_REJECT = "fa", "fr"  # 首幀階段的按鈕
REASON_REQUIRED = "退回必須附原因（說哪裡不對、想要什麼），沒有原因不處理。"
NOTHING_LEFT = "這則貼文沒有可發的平台（已有發布收據；已發布過的貼文不補發社團），不能再送審。"
DISCORD_FILE_LIMIT = 10_000_000
_CLAIM_LOCK = threading.Lock()  # 兩顆通過按鈕幾乎同時按：只有一個能把狀態搶占成 publishing


class ReviewError(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_config(env_file: Path = ENV_FILE) -> dict[str, Any]:
    """讀 mediaoverload 的 env 檔；只取 Discord 三個設定，不寫入 os.environ、不印出。"""
    if not env_file.is_file():
        raise ReviewError(f"找不到 Discord 設定檔：{env_file}")
    values: dict[str, str] = {}
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    token = values.get("discord_review_bot_token", "")
    channel = values.get("discord_review_channel_id", "")
    allowed = {x.strip() for x in values.get("discord_review_allowed_user_ids", "").split(",") if x.strip().isdigit()}
    if not token or not channel.isdigit() or not allowed:
        raise ReviewError("Discord 設定不完整：需要 bot token、頻道 id、至少一個允許的審核者 id。")
    return {"token": token, "channel_id": int(channel), "allowed": allowed}


# ---------------------------------------------------------------- 純邏輯（可測）

def custom_id(directory: Path, digest: str, action: str) -> str:
    cid = f"daily:{directory.name}:{digest}:{action}"
    if len(cid) > 100:
        raise ReviewError(f"custom_id 超過 Discord 上限 100：{cid}")
    return cid


def parse_custom_id(cid: str) -> tuple[str, str, str]:
    prefix, _, rest = cid.partition(":")
    if prefix != "daily":
        raise ReviewError(f"不是每日貼文的按鈕：{cid}")
    name, digest, action = rest.rsplit(":", 2)
    return name, digest, action


def _keep_past_review(data: dict[str, Any], key: str) -> None:
    """重新送審會蓋掉上一次的審核：先移進 past_reviews，退回原因才不會只剩最後一次。還沒人按就重送的，改記 superseded。"""
    data.pop("abandoned", None)  # 重新送審（終審或首幀）就不再是放棄的包，之後才會列進 todo
    if old := data.get(key):
        status = "superseded" if old.get("status") == "pending" else old.get("status")
        data.setdefault("past_reviews", []).append(
            {"stage": "frames" if key == "frames_review" else "final", **old, "status": status})


def mark_sent(directory: Path, *, digest: str, message_id: int, channel_id: int, digest_all: str = "") -> None:
    data = manifest.load(directory)
    if not publish.remaining_platforms(data):
        raise ReviewError(NOTHING_LEFT)
    _keep_past_review(data, "review")
    data["review"] = {"status": "pending", "digest": digest, "message_id": message_id,
                      "channel_id": channel_id, "sent_at": _now()}
    if digest_all:  # 「全發」按鈕實際會發出的內容指紋
        data["review"]["digest_all"] = digest_all
    manifest.save(directory, data)


def pending_posts(root: Path | None = None) -> list[dict[str, Any]]:
    """開機時要重新掛上按鈕的貼文：終審（review）與首幀驗證（frames_review）各自 status=pending 的都要。"""
    found = []
    for path in sorted((root or manifest.DAILY_ROOT).glob("*/post.json")):
        directory = path.parent
        data = manifest.load(directory)
        review = data.get("review") or {}
        if review.get("status") == "pending":
            found.append({"directory": directory, "stage": "final", **review})
        frames = data.get("frames_review") or {}
        if frames.get("status") == "pending":
            found.append({"directory": directory, "stage": "frames", **frames})
    return found


def frames_digest(directory: Path, data: dict[str, Any]) -> str:
    """首幀階段的指紋：每張首幀的檔案內容 + 圖片 prompt + 影片 prompt。不走 publish.plan（那要求整包已核准）。"""
    import hashlib
    h = hashlib.sha256()
    for row in pack.frames_plan(data):
        h.update((directory / row["file"]).read_bytes())
        h.update(row["prompt"].encode("utf-8"))
        h.update(row["motion_prompt"].encode("utf-8"))
    return h.hexdigest()[:12]


def mark_frames_sent(directory: Path, *, digest: str, message_id: int, channel_id: int) -> None:
    data = manifest.load(directory)
    _keep_past_review(data, "frames_review")
    data["frames_review"] = {"status": "pending", "digest": digest, "message_id": message_id,
                             "channel_id": channel_id, "sent_at": _now()}
    manifest.save(directory, data)


def decide_frames(directory: Path, *, action: str, user_id: str, allowed: set[str], button_digest: str,
                  reason: str = "") -> dict[str, Any]:
    """首幀階段的按鈕。接受只寫 frames_review（解鎖影片生成），不發布任何東西；退回必須附原因。"""
    if str(user_id) not in allowed:
        return {"ok": False, "status": "unauthorized", "message": "你不在允許的審核者名單內。"}
    data = manifest.load(directory)
    review = data.get("frames_review") or {}
    if review.get("status") != "pending":
        return {"ok": False, "status": review.get("status", "none"), "message": "這批首幀已處理過或沒有待審紀錄。"}
    if button_digest != review.get("digest"):
        return {"ok": False, "status": "stale", "message": "這顆按鈕屬於舊版首幀；請看最新一則審核訊息。"}
    if action == FRAMES_REJECT:
        if not reason.strip():
            return {"ok": False, "status": "reason_required", "message": REASON_REQUIRED}
        pack.record_frames_rejection(data, reason, str(user_id), _now())
        review.update({"status": "rejected", "by": str(user_id), "reason": reason.strip(), "at": _now()})
        data["frames_review"] = review
        manifest.save(directory, data)
        return {"ok": True, "status": "frames_rejected", "reason": review["reason"]}
    if action != FRAMES_ACCEPT:
        return {"ok": False, "status": "error", "message": f"未知動作：{action}"}
    try:
        current = frames_digest(directory, data)
    except (manifest.ManifestError, OSError) as exc:
        return {"ok": False, "status": "blocked", "message": str(exc)}
    if current != button_digest:
        return {"ok": False, "status": "stale",
                "message": f"首幀在送審後被改過（{button_digest} → {current}）；請重新送審。"}
    frames = [{**row, "sha256": pack.file_sha256(directory, row["file"])} for row in pack.frames_plan(data)]
    review.update({"status": "accepted", "by": str(user_id), "accepted_at": _now(), "frames": frames})
    data["frames_review"] = review
    manifest.save(directory, data)
    return {"ok": True, "status": "frames_accepted"}


def frames_message(directory: Path) -> dict[str, Any]:
    """首幀驗證訊息：2 張首幀（依序）+ 各自的影片 prompt。"""
    data = manifest.load(directory)
    if not pack.is_video_kind(data) or not (data.get("pack") or {}).get("motion"):
        raise ReviewError("只有已登記影片動作模板的影片包才能送首幀驗證（pack-init --video、pack-motion）。")
    plan = pack.frames_plan(data)
    digest = frames_digest(directory, data)
    labels = {f["name"]: f.get("label", f["name"]) for f in data["pack"]["fills"]}
    notes = {v["name"]: v["note"] for v in pack.status(data)["variants"] if v.get("note")}
    lines = "".join(
        f"{i}. {labels[r['variant']]}（{r['variant']}）\n　影片動作：{r['motion_prompt'][:260]}\n"
        + (f"　📝 {notes[r['variant']][:120]}\n" if r["variant"] in notes else "")
        for i, r in enumerate(plan, 1))
    head = f"**首幀驗證｜{data['title']}**　指紋 `{digest}`\n{lines}\n"
    tail = ("按 ✅ 接受這幾張首幀，我才會花 Flow 點數生影片；按 ❌ 退回並填原因（哪一張、哪裡不對、想要什麼）。"
            "首幀若在這之後被改過，按鈕會自動失效。")
    out = directory / "out"
    out.mkdir(parents=True, exist_ok=True)
    detail = out / "frames_review.txt"
    detail.write_text(
        "圖片模板：\n" + pack.current_version(data)["template"] + "\n\n影片動作模板：\n" + pack.current_motion(data)["template"]
        + "\n\n" + "\n".join(f"[{r['variant']}]\n圖片 prompt：{r['prompt']}\n影片 prompt：{r['motion_prompt']}\n" for r in plan),
        encoding="utf-8")
    return {"digest": digest, "content": (head + tail)[:1990], "images": [directory / r["file"] for r in plan],
            "texts": [detail]}


def decide(directory: Path, *, action: str, user_id: str, allowed: set[str], button_digest: str,
           reason: str = "", publisher: Callable[..., dict[str, Any]] = publish.run) -> dict[str, Any]:
    """處理一次按鈕。回傳 {ok, status, ...}；任何拒絕都不會改動貼文狀態。

    「全發」按鈕的 button_digest 是那則訊息當時的 digest_all，舊訊息的按鈕發不出後來才改過的社團版。
    """
    if action in (FRAMES_ACCEPT, FRAMES_REJECT):  # 首幀階段：絕不進入發布
        return decide_frames(directory, action=action, user_id=user_id, allowed=allowed,
                             button_digest=button_digest, reason=reason)
    if str(user_id) not in allowed:
        return {"ok": False, "status": "unauthorized", "message": "你不在允許的審核者名單內。"}
    with _CLAIM_LOCK:
        claimed = _claim(directory, action=action, user_id=user_id, button_digest=button_digest, reason=reason)
    if "confirm" not in claimed:
        return claimed
    return _publish(directory, claimed["review"], claimed["confirm"], publisher)


def _claim(directory: Path, *, action: str, user_id: str, button_digest: str, reason: str) -> dict[str, Any]:
    """退回或拒絕回傳結果；通過則搶占成 publishing，回傳 {review, confirm}。"""
    data = manifest.load(directory)
    review = data.get("review") or {}
    if review.get("status") != "pending":
        return {"ok": False, "status": review.get("status", "none"), "message": "這則貼文已處理過或沒有待審紀錄。"}
    expected = review.get("digest_all") if action == ACCEPT_ALL else review.get("digest")
    if action == ACCEPT_ALL and not expected:
        return {"ok": False, "status": "blocked", "message": "這則貼文沒有送審全發版本。"}
    if button_digest != expected:
        return {"ok": False, "status": "stale", "message": "這顆按鈕屬於舊版內容；請看最新一則審核訊息。"}

    if action == REJECT:
        if not reason.strip():  # 不只靠 Discord 視窗的必填：這裡擋，任何呼叫路徑都一樣
            return {"ok": False, "status": "reason_required", "message": REASON_REQUIRED}
        review.update({"status": "rejected", "by": str(user_id), "reason": reason.strip(), "at": _now()})
        data["review"] = review
        manifest.save(directory, data)
        return {"ok": True, "status": "rejected", "reason": review["reason"]}
    if action not in (ACCEPT, ACCEPT_ALL):
        return {"ok": False, "status": "error", "message": f"未知動作：{action}"}

    try:
        current = publish.plan(directory)["digest"]
    except manifest.ManifestError as exc:
        return {"ok": False, "status": "blocked", "message": str(exc)}
    if current != review["digest"]:
        return {"ok": False, "status": "stale",
                "message": f"內容在送審後被改過（{review['digest']} → {current}）；請重新送審，不會發出。"}

    confirm = current
    if action == ACCEPT_ALL:
        if not publish.all_groups_offer(data):
            return {"ok": False, "status": "blocked", "message": "這則貼文不能全發（沒有其他社團版，或已有發布收據）。"}
        try:
            confirm = publish.plan(directory, all_groups=True)["digest"]
        except manifest.ManifestError as exc:
            return {"ok": False, "status": "blocked", "message": str(exc)}
        if confirm != button_digest:
            return {"ok": False, "status": "stale", "message": "其他社團的內容在送審後被改過；請重新送審，不會發出。"}
        data["group_scope"] = "all"
        review["digest"] = confirm  # publish.run 與 publish-due 比對的是實際核准的那一份

    review.update({"status": "publishing", "by": str(user_id), "accepted_at": _now()})
    data["review"] = review
    manifest.save(directory, data)  # 先搶占：此後任何重複點擊都會看到 publishing
    return {"review": review, "confirm": confirm}


def _publish(directory: Path, review: dict[str, Any], confirm: str,
             publisher: Callable[..., dict[str, Any]]) -> dict[str, Any]:
    try:
        result = publisher(directory, mode="submit", confirm=confirm)
    except Exception as exc:  # noqa: BLE001 — 發布失敗要留紀錄，不能讓狀態卡在 publishing
        review.update({"status": "failed", "error": str(exc), "at": _now()})
        data = manifest.load(directory)
        data["review"] = review
        manifest.save(directory, data)
        return {"ok": False, "status": "failed", "message": str(exc)}
    receipts = result.get("receipts", [])
    good = {"published", "skipped", "scheduled"}  # scheduled：社團交給 publish-due
    final = "published" if receipts and all(r.get("status") in good for r in receipts) else "needs_attention"
    review.update({"status": final, "at": _now(), "receipts": [
        {k: r.get(k) for k in ("platform", "status", "verified", "url", "error", "reason", "due")} for r in receipts]})
    data = manifest.load(directory)
    data["review"] = review
    manifest.save(directory, data)
    return {"ok": final == "published", "status": final, "receipts": review["receipts"]}


_RESULT_LABELS = {"published": "✅ 已發布", "unconfirmed": "❓ 待確認", "failed": "❌ 沒發出", "skipped": "⏭️ 略過",
                  "scheduled": "⏰ 已排程", "deferred": "⏸️ 今天沒發", "expired": "⌛ 過期沒發"}
_ERROR_NOISE = ("Create response:", "Screenshot:", "Call log:")  # 橋接錯誤後面整包的原始資料，原文留在 post.json


def platform_name(key: str) -> str:
    if key in publish.GROUPS:
        return publish.GROUPS[key]["short"]
    return {"facebook_profile": "個人 FB", "twitter": "X"}.get(key, key)


def short_error(text: str, limit: int = 110) -> str:
    for marker in _ERROR_NOISE:
        text = text.split(marker, 1)[0]
    lines = text.strip().splitlines()
    first = lines[0].strip() if lines else ""
    return first if len(first) <= limit else first[: limit - 1] + "…"


def result_message(post_name: str, result: dict[str, Any]) -> str:
    """按下通過後回到 Discord 的結果：社團用名字、錯誤只留一句、講清楚下一步（不貼整包原始回應）。"""
    lines = [f"{'✅ 已發布' if result['ok'] else '⚠️ 需要人工確認'}：{post_name}"]
    for r in result["receipts"]:
        status = r.get("status", "")
        extra = r.get("url") or ("" if status == "published" else short_error(str(r.get("error") or r.get("reason") or "")))
        lines.append(f"• {platform_name(r.get('platform', ''))}：{_RESULT_LABELS.get(status, status)} {extra}".rstrip())
    by_status = {s: "、".join(platform_name(r["platform"]) for r in result["receipts"] if r.get("status") == s)
                 for s in ("unconfirmed", "failed")}
    if by_status["unconfirmed"]:
        lines.append(f"\n❓ {by_status['unconfirmed']}：已按下發佈但沒收到確認。先到帳號上看，**不要重發**。")
    if by_status["failed"]:
        lines.append(f"\n❌ {by_status['failed']}：沒發出去。要補發就重新送審，只會發還沒發的平台。")
    return "\n".join(lines)


def review_message(directory: Path) -> dict[str, Any]:
    """送審訊息的內容：文字 + 要附的檔案（依發布順序）。"""
    publish.reset_group_scope(directory)
    data = manifest.load(directory)
    todo = publish.remaining_platforms(data)
    if not todo:
        raise ReviewError(NOTHING_LEFT)
    built = publish.plan(directory)
    digest = built["digest"]
    already = [p for p in built["platforms"] if p not in todo]
    fb, x = built["platforms"].get("facebook_profile"), built["platforms"]["twitter"]  # fb 是 None＝這包不發個人頁
    groups = {k: v for k, v in built["platforms"].items() if k in publish.GROUPS}
    order: list[Path] = []  # 附圖：每張會發出的圖各一次，個人頁 → 社團 → X
    shown: set[str] = set()
    for key in [k for k in ("facebook_profile", *groups, "twitter") if k in built["platforms"]]:
        for path in map(Path, built["platforms"][key]["media"]):
            if (name := path.name.replace(f"{key}_", "", 1)) not in shown:
                shown.add(name)
                order.append(path)
    x_names = [Path(p).name.replace("twitter_", "", 1) for p in x["media"]]
    big = [p.name for p in order if p.stat().st_size > DISCORD_FILE_LIMIT]
    if big:
        raise ReviewError(f"附件超過 Discord 上限 {DISCORD_FILE_LIMIT} bytes：{big}")
    unit = "個檔案" if pack.is_video(data) else "張圖"
    built_all = publish.plan(directory, all_groups=True) if publish.all_groups_offer(data) else {"digest": "", "platforms": {}}
    digest_all, all_fb = built_all["digest"], "facebook_profile" in built_all["platforms"]
    group_lines = ""
    own = (directory / "out" / "groups_review.txt").is_file()
    if groups:
        sample = next(iter(groups.values()))
        names = "、".join(publish.GROUPS[k]["short"] for k in groups)
        timing = (f"{'個人頁與 X' if fb else 'X'} 先發，社團每隔 {publish.GROUP_STAGGER_HOURS:g} 小時一個（publish-due 送出）"
                  if publish.GROUP_STAGGER_HOURS > 0 else f"社團之間隔 {publish.GROUP_GAP_SECONDS // 60} 分鐘送出")
        if len(groups) < len(publish.GROUPS):  # 輪替：這一包只進部分社團，其餘社團這一包不發
            timing += f"；輪替：這包只進 {len(groups)}／{len(publish.GROUPS)} 個社團，{'其餘要按 🌟 才發' if digest_all else '其餘不發'}"
        if sample["media"][-1].endswith("group_card.png"):
            at = next(i for i, p in enumerate(order, 1) if p.name.endswith("group_card.png"))
            timing += f"；最後一張換成社團專用公式圖解卡（附圖第 {at} 張）"
        if own:
            openings = "".join(f"　{publish.GROUPS[k]['short']}：{v['caption'].split(chr(10), 1)[0][:60]}\n"
                               for k, v in groups.items())
            group_lines = (f"社團（{names}）：{'全文同個人 FB，但' if fb else '同一份全文，'}各自換開頭 + {len(sample['media'])} {unit}，{timing}；"
                           f"全文見 `groups_review.txt`。\n{openings}")
        else:
            group_lines = (f"社團（{names}）：{'與個人 FB 相同的全文' if fb else '全文'}（含模板）+ {len(sample['media'])} {unit}，"
                           f"{timing}；全文見 `group.txt`。\n")
    names_of = {"facebook_profile": "個人 FB", "twitter": "X", **{k: v["short"] for k, v in publish.GROUPS.items()}}
    all_line = ""
    if digest_all:
        every = [k for k in publish.GROUPS if k in data["composed"] or k in data["composed_extra"]]
        pace = (f"每隔 {publish.GROUP_STAGGER_HOURS:g} 小時一個" if publish.GROUP_STAGGER_HOURS > 0
                else f"約需 {max(1, len(every) * publish.GROUP_GAP_SECONDS // 60)} 分鐘")
        all_line = f"🌟 全發＝{'個人 FB、' if all_fb else ''}X＋全部 {len(every)} 個社團（{'、'.join(names_of[k] for k in every)}），{pace}。\n"
    targets = "、".join(names_of[p] for p in built["platforms"] if p in todo)
    warn_line = f"⚠️ {data['group_warning']}\n" if data.get("group_warning") else ""
    warn_line += f"💡 {data['repeat_warning'][:300]}\n" if data.get("repeat_warning") else ""
    override_line = "".join(
        f"⚠️ {r['name']}：AI 審核退回，由使用者指名放行（原因：{r['reason'][:120]}）\n"
        for r in (pack.overridden(data) if data.get("pack") else []))
    # 精緻度提醒與「AI 沒過、交給你決定」（rubric v11：審核不退件，只把還差在哪寫清楚）
    notes = (data.get("quality_notes") or []) if data.get("pack") else []
    note_line = "".join(
        (f"❓ {n['name']}：{n['note'][:160]}（送你決定）\n" if n.get("needs_your_call")
         else f"📝 {n['name']}：精緻度還差一點｜{n['note'][:140]}\n") for n in notes)
    sig = pack.signature_of(data) if data.get("pack") else None
    signature_line = (f"🎨 特色｜{sig['series']}：{sig['medium']}；{sig['palette']}；{sig['light']}；{sig['framing']}"[:400] + "\n"
                      if sig else "⚠️ 這包沒有特色卡（舊流程建立）\n" if data.get("pack") else "")
    skip_line = f"（已發過、會略過：{'、'.join(names_of[p] for p in already)}）\n" if already else ""
    media_line = (f"不發個人 FB（{'這次要進的社團版規沒有要求' if groups else '這包沒有社團版'}）；" if not fb
                  else f"FB 會發 1 支影片（{len(data['approved_clips'])} 段接成，請開聲音看過）；" if pack.is_video(data)
                  else f"FB 會發 {len(fb['media'])} 張圖（依附圖順序，最後一張是 Prompt Card）；")
    head = (
        f"**待審｜{data['title']}**　指紋 `{digest}`\n"
        f"{media_line}X 會發 {len(x['media'])} {unit}（{', '.join(x_names)}）。\n"
        f"{signature_line}{note_line}{group_lines}{all_line}{override_line}{warn_line}{skip_line}"
        f"{'FB 全文與 X 全文見附檔 `facebook.txt`、`x.txt`' if fb else 'X 全文見附檔 `x.txt`'}（就是將要發出的原文）。\n\n")
    tail = f"按 ✅ 會立刻發到：{targets}；按 ❌ 退回並填原因。內容若在這之後被改過，按鈕會自動失效。"
    preview = f"**X 文案預覽**\n```\n{x['caption'][:700]}\n```\n"
    room = 1990 - len(head) - len(tail)
    content = head + (preview if len(preview) <= room else "") + tail  # 超長就丟預覽，絕不截掉按鈕說明
    texts = ([directory / "out" / "facebook.txt"] if fb or all_fb else []) + [directory / "out" / "x.txt"]
    if groups:
        texts.append(directory / "out" / ("groups_review.txt" if own else "group.txt"))
    return {"digest": digest, "digest_all": digest_all, "content": content[:1990], "images": order, "texts": texts}


# ---------------------------------------------------------------- Discord 傳輸

PID_FILE = manifest.DAILY_ROOT / ".discord_listener.json"
LOG_FILE = manifest.DAILY_ROOT / ".discord_listener.log"


def listener_running() -> int | None:
    """監聽程式是否還活著（pid 檔 + 指令列確認，避免 pid 被別的程式重用）。"""
    import json
    import psutil
    try:
        pid = int(json.loads(PID_FILE.read_text(encoding="utf-8"))["pid"])
        proc = psutil.Process(pid)
        cmd = " ".join(proc.cmdline())
        if "daily_post.py" in cmd and "discord" in cmd and "serve" in cmd and proc.is_running():
            return pid
    except Exception:  # noqa: BLE001 — 沒有檔案、程序不存在、無權限都視為沒在跑
        pass
    return None


def listener_stale(pid: int) -> str:
    """監聽程式啟動之後，scripts/daily 的程式碼有被改過就回傳說明（舊程式碼會算出不同指紋或不認得新規則）。"""
    import psutil
    started = psutil.Process(pid).create_time()
    code = Path(__file__).resolve().parent
    newest = max(f.stat().st_mtime for f in list(code.glob("*.py")) + [code.parent / "daily_post.py"])
    if newest > started + 1:
        return ("監聽程式比程式碼舊，按鈕可能算出不同指紋而失效；請先結束 pid "
                f"{pid}（Stop-Process -Id {pid} -Force）再執行 discord ensure。")
    return ""


def ensure_listener() -> dict[str, Any]:
    """確保有且只有一個常駐監聽程式（脫離目前的 shell，關掉終端機也會繼續跑）。"""
    import subprocess
    import sys
    import time
    pid = listener_running()
    if pid:
        stale = listener_stale(pid)
        if stale:  # 2026-12-09：舊程式碼的監聽程式算出不同指紋，按鈕全數失效；不自動砍行程，交給人重啟
            return {"status": "stale", "pid": pid, "hint": stale}
        return {"status": "running", "pid": pid}
    script = Path(__file__).resolve().parents[1] / "daily_post.py"
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    flags = 0
    if os.name == "nt":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    with LOG_FILE.open("ab") as log:
        proc = subprocess.Popen([sys.executable, str(script), "discord", "serve"], stdin=subprocess.DEVNULL,
                                stdout=log, stderr=subprocess.STDOUT, creationflags=flags, env=env,
                                cwd=str(script.parent.parent))
    for _ in range(30):  # 等它登入並寫下 pid 檔
        time.sleep(1)
        if listener_running():
            return {"status": "started", "pid": proc.pid}
    raise ReviewError(f"監聽程式沒有在 30 秒內就緒，請看 {LOG_FILE}")


def serve(send: Path | None = None, listen: bool = True, stage: str = "final") -> None:  # pragma: no cover — 需要真的 Discord 連線
    import discord
    import json

    if listen and listener_running() and listener_running() != os.getpid():
        raise ReviewError(f"已有監聽程式在跑（pid {listener_running()}）；同時兩個會重複處理按鈕。")
    config = load_config()
    intents = discord.Intents.default()
    client = discord.Client(intents=intents)

    class ReviewView(discord.ui.View):
        def __init__(self, directory: Path, digest: str, stage: str = "final", digest_all: str = ""):
            super().__init__(timeout=None)  # 按鈕不過期；沒人按就不會發
            self.directory, self.digest, self.stage, self.digest_all = directory, digest, stage, digest_all
            frames = stage == "frames"
            accept = discord.ui.Button(label="接受首幀，開始生影片" if frames else "通過並發布", emoji="✅",
                                       style=discord.ButtonStyle.green,
                                       custom_id=custom_id(directory, digest, FRAMES_ACCEPT if frames else ACCEPT))
            reject = discord.ui.Button(label="退回首幀" if frames else "退回", emoji="❌", style=discord.ButtonStyle.red,
                                       custom_id=custom_id(directory, digest, FRAMES_REJECT if frames else REJECT))
            accept.callback, reject.callback = self.on_accept, self.on_reject
            self.add_item(accept)
            if digest_all and not frames:
                every = discord.ui.Button(label="通過＋全部社團發", emoji="🌟", style=discord.ButtonStyle.blurple,
                                          custom_id=custom_id(directory, digest_all, ACCEPT_ALL))
                every.callback = self.on_accept_all
                self.add_item(every)
            self.add_item(reject)

        async def on_accept_all(self, interaction: discord.Interaction) -> None:
            await self.on_accept(interaction, ACCEPT_ALL)

        async def on_accept(self, interaction: discord.Interaction, action: str = ACCEPT) -> None:
            if str(interaction.user.id) not in config["allowed"]:
                await interaction.response.send_message("你不在允許的審核者名單內。", ephemeral=True)
                return
            await interaction.response.defer()
            if self.stage == "final":
                try:
                    await interaction.channel.send(
                        "⏳ 發布中：X 與各社團，有需要時先發個人 FB（社團之間會等幾分鐘，避免被當洗版），結果會回報在這裡。")
                except Exception:  # noqa: BLE001
                    pass
            loop = asyncio.get_running_loop()
            result = await loop.run_in_executor(None, lambda: decide(
                self.directory, action=FRAMES_ACCEPT if self.stage == "frames" else action,
                user_id=str(interaction.user.id), allowed=config["allowed"],
                button_digest=self.digest_all if action == ACCEPT_ALL else self.digest))
            await self._finish(interaction, result)

        async def on_reject(self, interaction: discord.Interaction) -> None:
            if str(interaction.user.id) not in config["allowed"]:
                await interaction.response.send_message("你不在允許的審核者名單內。", ephemeral=True)
                return
            view = self

            class ReasonModal(discord.ui.Modal, title="退回原因（必填，會用來改下一版）"):
                reason = discord.ui.TextInput(label="哪裡不夠好？想要什麼？", style=discord.TextStyle.paragraph,
                                              required=True, max_length=800)

                async def on_submit(self, modal_interaction: discord.Interaction) -> None:
                    await modal_interaction.response.defer()
                    result = decide(view.directory, action=FRAMES_REJECT if view.stage == "frames" else REJECT,
                                    user_id=str(modal_interaction.user.id),
                                    allowed=config["allowed"], button_digest=view.digest, reason=str(self.reason))
                    await view._finish(modal_interaction, result)

            await interaction.response.send_modal(ReasonModal())

        async def _finish(self, interaction: discord.Interaction, result: dict[str, Any]) -> None:
            if result["status"] in {"published", "needs_attention", "failed", "rejected", "frames_accepted", "frames_rejected"}:
                try:
                    await interaction.message.edit(view=None)
                except Exception:  # noqa: BLE001
                    pass
            if result["status"] == "rejected":
                text = f"❌ 已退回，原因已記錄：{result['reason']}"
            elif result["status"] == "frames_rejected":
                text = f"❌ 首幀已退回，原因已記錄（會依它重生、再送你驗證）：{result['reason']}"
            elif result["status"] == "frames_accepted":
                text = f"✅ 首幀已接受：{self.directory.name}。接下來才會花點數生影片，生好會再送你終審。"
            elif result["status"] in {"published", "needs_attention"}:
                text = result_message(self.directory.name, result)
            else:
                text = f"⛔ {result.get('message', result['status'])}"
            try:
                await interaction.followup.send(text[:1900])
            except Exception:  # noqa: BLE001 — 社團間隔讓整段發布可能超過 15 分鐘，followup 權杖已過期：改直接發到頻道
                await interaction.channel.send(text[:1900])

    state = {"started": False}

    @client.event
    async def on_ready() -> None:
        if state["started"]:  # 斷線重連也會觸發 on_ready：不可重複送審
            return
        state["started"] = True
        registered: set[int] = set()

        def register_pending() -> int:
            count = 0
            for item in pending_posts():
                mid = int(item["message_id"])
                if mid not in registered:
                    client.add_view(ReviewView(item["directory"], item["digest"], item.get("stage", "final"),
                                               item.get("digest_all", "")), message_id=mid)
                    registered.add(mid)
                    count += 1
            return count

        async def refresh_loop() -> None:  # 別的程序送審的新貼文，20 秒內掛上按鈕
            while True:
                await asyncio.sleep(20)
                try:
                    if register_pending():
                        print("[discord] 掛上新送審的貼文按鈕", flush=True)
                except Exception as exc:  # noqa: BLE001
                    print(f"[discord] 重新掛按鈕失敗：{exc}", flush=True)

        if listen:
            PID_FILE.write_text(json.dumps({"pid": os.getpid(), "at": _now()}), encoding="utf-8")
            client.loop.create_task(refresh_loop())
        print(f"[discord] 已登入，重新掛上 {register_pending() if listen else 0} 則待審貼文", flush=True)
        if send is not None:
            channel = await client.fetch_channel(config["channel_id"])
            msg = frames_message(send) if stage == "frames" else review_message(send)
            files = [discord.File(str(p), filename=f"{i + 1}_{p.name.split('_', 1)[-1]}") for i, p in enumerate(msg["images"])]
            files += [discord.File(str(p)) for p in msg["texts"]]
            view = ReviewView(send, msg["digest"], stage, msg.get("digest_all", ""))
            sent = await channel.send(content=msg["content"], files=files, view=view,
                                      allowed_mentions=discord.AllowedMentions.none())
            extra = {"digest_all": msg["digest_all"]} if msg.get("digest_all") else {}
            (mark_frames_sent if stage == "frames" else mark_sent)(
                send, digest=msg["digest"], message_id=sent.id, channel_id=channel.id, **extra)
            client.add_view(view, message_id=sent.id)
            print(f"[discord] 已送審：{send.name}（指紋 {msg['digest']}）", flush=True)
            if not listen:
                await client.close()

    client.run(config["token"], log_handler=None)
