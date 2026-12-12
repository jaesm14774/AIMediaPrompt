"""Discord 人工審核閘門：貼文送進 Discord，使用者按「通過並發布」才會真的發到 FB / X。

沿用 mediaoverload 的作法（同一個 bot token / 頻道 / 允許審核者名單，設定從它的 env 檔在執行時讀取，
不複製進本 repo、不印出）。安全規則：

* 訊息裡顯示的就是將要發出的內容：全部圖片（依發布順序）+ FB 全文與 X 全文（以附檔給原文）+ 內容指紋。
* 只有 `discord_review_allowed_user_ids` 內的人按得動；其他人只會得到「無權限」。
* 按下通過時重新計算內容指紋，與送審當下不同（文案或圖被改過）就拒絕，要重新送審。
* 通過 → 先把狀態搶占成 publishing（防連點、防重複發），再呼叫 publish.run(mode="submit", confirm=指紋)。
* 逾時不會自動發（按鈕不會過期，但沒有人按就什麼都不會發）；退回會把原因記進 post.json。
* 邏輯（decide）與 Discord 傳輸分開，測試不需要連線。
"""
from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import group_images, manifest, pack, publish

ENV_FILE = Path(os.getenv(
    "MEDIAOVERLOAD_ENV", r"C:\Users\jaesm14774\Desktop\self_project\mediaoverload\media_overload.env"))
ACCEPT, REJECT = "a", "r"
NOTHING_LEFT = "這則貼文沒有可發的平台（已有發布收據；已發布過的貼文不補發社團），不能再送審。"
DISCORD_FILE_LIMIT = 10_000_000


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


def mark_sent(directory: Path, *, digest: str, message_id: int, channel_id: int) -> None:
    data = manifest.load(directory)
    if not publish.remaining_platforms(data):
        raise ReviewError(NOTHING_LEFT)
    data["review"] = {"status": "pending", "digest": digest, "message_id": message_id,
                      "channel_id": channel_id, "sent_at": _now()}
    manifest.save(directory, data)


def pending_posts(root: Path | None = None) -> list[dict[str, Any]]:
    """開機時要重新掛上按鈕的貼文（status=pending）。"""
    found = []
    for path in sorted((root or manifest.DAILY_ROOT).glob("*/post.json")):
        directory = path.parent
        review = manifest.load(directory).get("review") or {}
        if review.get("status") == "pending":
            found.append({"directory": directory, **review})
    return found


def decide(directory: Path, *, action: str, user_id: str, allowed: set[str], button_digest: str,
           reason: str = "", publisher: Callable[..., dict[str, Any]] = publish.run) -> dict[str, Any]:
    """處理一次按鈕。回傳 {ok, status, ...}；任何拒絕都不會改動貼文狀態。"""
    if str(user_id) not in allowed:
        return {"ok": False, "status": "unauthorized", "message": "你不在允許的審核者名單內。"}
    data = manifest.load(directory)
    review = data.get("review") or {}
    if review.get("status") != "pending":
        return {"ok": False, "status": review.get("status", "none"), "message": "這則貼文已處理過或沒有待審紀錄。"}
    if button_digest != review.get("digest"):
        return {"ok": False, "status": "stale", "message": "這顆按鈕屬於舊版內容；請看最新一則審核訊息。"}

    if action == REJECT:
        review.update({"status": "rejected", "by": str(user_id), "reason": reason.strip(), "at": _now()})
        data["review"] = review
        manifest.save(directory, data)
        return {"ok": True, "status": "rejected", "reason": review["reason"]}
    if action != ACCEPT:
        return {"ok": False, "status": "error", "message": f"未知動作：{action}"}

    try:
        current = publish.plan(directory)["digest"]
    except manifest.ManifestError as exc:
        return {"ok": False, "status": "blocked", "message": str(exc)}
    if current != button_digest:
        return {"ok": False, "status": "stale",
                "message": f"內容在送審後被改過（{button_digest} → {current}）；請重新送審，不會發出。"}

    review.update({"status": "publishing", "by": str(user_id), "accepted_at": _now()})
    data["review"] = review
    manifest.save(directory, data)  # 先搶占：此後任何重複點擊都會看到 publishing
    try:
        result = publisher(directory, mode="submit", confirm=button_digest)
    except Exception as exc:  # noqa: BLE001 — 發布失敗要留紀錄，不能讓狀態卡在 publishing
        review.update({"status": "failed", "error": str(exc), "at": _now()})
        data = manifest.load(directory)
        data["review"] = review
        manifest.save(directory, data)
        return {"ok": False, "status": "failed", "message": str(exc)}
    receipts = result.get("receipts", [])
    good = {"published", "skipped", "scheduled"}  # scheduled：個人頁先發，社團交給 publish-due
    final = "published" if receipts and all(r.get("status") in good for r in receipts) else "needs_attention"
    review.update({"status": final, "at": _now(), "receipts": [
        {k: r.get(k) for k in ("platform", "status", "verified", "url", "error", "reason", "due")} for r in receipts]})
    data = manifest.load(directory)
    data["review"] = review
    manifest.save(directory, data)
    return {"ok": final == "published", "status": final, "receipts": review["receipts"]}


def review_message(directory: Path) -> dict[str, Any]:
    """送審訊息的內容：文字 + 要附的檔案（依發布順序）。"""
    data = manifest.load(directory)
    todo = publish.remaining_platforms(data)
    if not todo:
        raise ReviewError(NOTHING_LEFT)
    built = publish.plan(directory)
    digest = built["digest"]
    already = [p for p in built["platforms"] if p not in todo]
    fb, x = built["platforms"]["facebook_profile"], built["platforms"]["twitter"]
    order = [Path(p) for p in fb["media"]]
    x_names = [Path(p).name.replace("twitter_", "", 1) for p in x["media"]]
    big = [p.name for p in order if p.stat().st_size > DISCORD_FILE_LIMIT]
    if big:
        raise ReviewError(f"附件超過 Discord 上限 {DISCORD_FILE_LIMIT} bytes：{big}")
    unit = "個檔案" if pack.is_video(data) else "張圖"
    groups = {k: v for k, v in built["platforms"].items() if k in publish.GROUPS}
    group_lines = ""
    own = (directory / "out" / "groups_review.txt").is_file()
    if groups:
        sample = next(iter(groups.values()))
        names = "、".join(publish.GROUPS[k]["short"] for k in groups)
        timing = (f"個人頁先發，社團每隔 {publish.GROUP_STAGGER_HOURS:g} 小時一個（publish-due 送出）"
                  if publish.GROUP_STAGGER_HOURS > 0 else f"社團之間隔 {publish.GROUP_GAP_SECONDS // 60} 分鐘送出")
        if own:
            openings = "".join(f"　{publish.GROUPS[k]['short']}：{v['caption'].split(chr(10), 1)[0][:60]}\n"
                               for k, v in groups.items())
            group_lines = (f"社團（{names}）：全文同個人 FB，但各自換開頭 + {len(sample['media'])} {unit}，{timing}；"
                           f"全文見 `groups_review.txt`。\n{openings}")
        else:
            group_lines = (f"社團（{names}）：與個人 FB 相同的全文（含模板）+ {len(sample['media'])} {unit}，"
                           f"{timing}；全文見 `group.txt`。\n")
    names_of = {"facebook_profile": "個人 FB", "twitter": "X", **{k: v["short"] for k, v in publish.GROUPS.items()}}
    targets = "、".join(names_of[p] for p in built["platforms"] if p in todo)
    fresh_line = ""
    overview = directory / group_images.PREVIEW
    has_overview = bool(groups) and group_images.fresh_count(data) > 0 and overview.is_file()
    if has_overview:
        legend = "、".join(f"G{i + 1}={publish.GROUPS[k]['short']}" for i, k in enumerate(publish.GROUPS))
        slots = max(len(v) for v in data["group_images"].values())
        fresh_line = (f"🎲 每個社團的前 {slots} 張換成同一個 prompt 重抽的新圖（沒經過 AI 審核），"
                      f"見最後一張附圖 `{overview.name}`（{legend}；紅框＝生成失敗、退回原圖；這張總覽不會發出）。\n")
    warn_line = f"⚠️ {data['group_warning']}\n" if data.get("group_warning") else ""
    warn_line += f"⚠️ {data['group_image_warning'][:300]}\n" if data.get("group_image_warning") else ""
    warn_line += f"💡 {data['repeat_warning'][:300]}\n" if data.get("repeat_warning") else ""
    override_line = "".join(
        f"⚠️ {r['name']}：AI 審核退回，由使用者指名放行（原因：{r['reason'][:120]}）\n"
        for r in (pack.overridden(data) if data.get("pack") else []))
    skip_line = f"（已發過、會略過：{'、'.join(names_of[p] for p in already)}）\n" if already else ""
    media_line = (f"FB 會發 1 支影片（{len(data['approved_clips'])} 段接成，請開聲音看過）；" if pack.is_video(data)
                  else f"FB 會發 {len(fb['media'])} 張圖（依附圖順序，最後一張是 Prompt Card）；")
    head = (
        f"**待審｜{data['title']}**　指紋 `{digest}`\n"
        f"{media_line}X 會發 {len(x['media'])} {unit}（{', '.join(x_names)}）。\n"
        f"{group_lines}{fresh_line}{override_line}{warn_line}{skip_line}"
        f"FB 全文與 X 全文見附檔 `facebook.txt`、`x.txt`（就是將要發出的原文）。\n\n")
    tail = f"按 ✅ 會立刻發到：{targets}；按 ❌ 退回並填原因。內容若在這之後被改過，按鈕會自動失效。"
    preview = f"**X 文案預覽**\n```\n{x['caption'][:700]}\n```\n"
    room = 1990 - len(head) - len(tail)
    content = head + (preview if len(preview) <= room else "") + tail  # 超長就丟預覽，絕不截掉按鈕說明
    texts = [directory / "out" / "facebook.txt", directory / "out" / "x.txt"]
    if groups:
        texts.append(directory / "out" / ("groups_review.txt" if own else "group.txt"))
    if has_overview:  # 社團新圖的總覽：一張圖看完全部社團，附件總數才不會超過 Discord 的 10 個
        order = order + [overview]
    return {"digest": digest, "content": content[:1990], "images": order, "texts": texts}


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


def serve(send: Path | None = None, listen: bool = True) -> None:  # pragma: no cover — 需要真的 Discord 連線
    import discord
    import json

    if listen and listener_running() and listener_running() != os.getpid():
        raise ReviewError(f"已有監聽程式在跑（pid {listener_running()}）；同時兩個會重複處理按鈕。")
    config = load_config()
    intents = discord.Intents.default()
    client = discord.Client(intents=intents)

    class ReviewView(discord.ui.View):
        def __init__(self, directory: Path, digest: str):
            super().__init__(timeout=None)  # 按鈕不過期；沒人按就不會發
            self.directory, self.digest = directory, digest
            accept = discord.ui.Button(label="通過並發布", emoji="✅", style=discord.ButtonStyle.green,
                                       custom_id=custom_id(directory, digest, ACCEPT))
            reject = discord.ui.Button(label="退回", emoji="❌", style=discord.ButtonStyle.red,
                                       custom_id=custom_id(directory, digest, REJECT))
            accept.callback, reject.callback = self.on_accept, self.on_reject
            self.add_item(accept)
            self.add_item(reject)

        async def on_accept(self, interaction: discord.Interaction) -> None:
            if str(interaction.user.id) not in config["allowed"]:
                await interaction.response.send_message("你不在允許的審核者名單內。", ephemeral=True)
                return
            await interaction.response.defer()
            try:
                await interaction.channel.send(
                    "⏳ 發布中：個人 FB → X → 各社團（社團之間會等幾分鐘，避免被當洗版），結果會回報在這裡。")
            except Exception:  # noqa: BLE001
                pass
            loop = asyncio.get_running_loop()
            result = await loop.run_in_executor(None, lambda: decide(
                self.directory, action=ACCEPT, user_id=str(interaction.user.id), allowed=config["allowed"],
                button_digest=self.digest))
            await self._finish(interaction, result)

        async def on_reject(self, interaction: discord.Interaction) -> None:
            if str(interaction.user.id) not in config["allowed"]:
                await interaction.response.send_message("你不在允許的審核者名單內。", ephemeral=True)
                return
            view = self

            class ReasonModal(discord.ui.Modal, title="退回原因（會用來改下一版）"):
                reason = discord.ui.TextInput(label="哪裡不夠好？想要什麼？", style=discord.TextStyle.paragraph,
                                              required=True, max_length=800)

                async def on_submit(self, modal_interaction: discord.Interaction) -> None:
                    await modal_interaction.response.defer()
                    result = decide(view.directory, action=REJECT, user_id=str(modal_interaction.user.id),
                                    allowed=config["allowed"], button_digest=view.digest, reason=str(self.reason))
                    await view._finish(modal_interaction, result)

            await interaction.response.send_modal(ReasonModal())

        async def _finish(self, interaction: discord.Interaction, result: dict[str, Any]) -> None:
            if result["status"] in {"published", "needs_attention", "failed", "rejected"}:
                try:
                    await interaction.message.edit(view=None)
                except Exception:  # noqa: BLE001
                    pass
            if result["status"] == "rejected":
                text = f"❌ 已退回，原因已記錄：{result['reason']}"
            elif result["status"] in {"published", "needs_attention"}:
                lines = [f"{'✅ 已發布' if result['ok'] else '⚠️ 需要人工確認'}：{self.directory.name}"]
                for r in result["receipts"]:
                    extra = r.get("url") or r.get("error") or r.get("reason") or ""
                    lines.append(f"• {r['platform']}：{r['status']} {extra}".strip())
                text = "\n".join(lines)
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
                    client.add_view(ReviewView(item["directory"], item["digest"]), message_id=mid)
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
            msg = review_message(send)
            files = [discord.File(str(p), filename=f"{i + 1}_{p.name.split('_', 1)[-1]}") for i, p in enumerate(msg["images"])]
            files += [discord.File(str(p)) for p in msg["texts"]]
            view = ReviewView(send, msg["digest"])
            sent = await channel.send(content=msg["content"], files=files, view=view,
                                      allowed_mentions=discord.AllowedMentions.none())
            mark_sent(send, digest=msg["digest"], message_id=sent.id, channel_id=channel.id)
            client.add_view(view, message_id=sent.id)
            print(f"[discord] 已送審：{send.name}（指紋 {msg['digest']}）", flush=True)
            if not listen:
                await client.close()

    client.run(config["token"], log_handler=None)
