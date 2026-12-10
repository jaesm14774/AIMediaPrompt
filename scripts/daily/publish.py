"""發布：透過 mediaoverload 已在跑的 Chrome CDP bridge，發到個人 FB 與 X。

社團（GROUPS）：每個社團是獨立的平台鍵（fbgroup_<id>，檔名安全、收據互不影響），文案與圖序跟個人專頁相同（模板放內文）；
提交時社團之間與個人頁之後都會間隔 GROUP_GAP_SECONDS，避免被當成洗版。

三道防線（對外發文不可逆，所以刻意囉嗦）：
1. preview：只印出「將要發的完整文案與媒體」和內容指紋（digest），不連網。
2. check：bridge 預檢，填好編輯框但 submit=false，不會送出。
3. submit：必須帶 preview 印出的 --confirm <digest>，內容改一個字指紋就變，等於要重新核准。
   已有 verified 或 unconfirmed 收據的平台一律拒絕重發（unconfirmed 要先人工到帳號上確認）。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
import time
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from . import manifest

BRIDGE_URL = os.getenv("BROWSER_CDP_BRIDGE_URL", "http://127.0.0.1:9225").rstrip("/")
MEDIAOVERLOAD_ROOT = Path(os.getenv("MEDIAOVERLOAD_ROOT", r"C:\Users\jaesm14774\Desktop\self_project\mediaoverload"))
PLATFORMS = ("facebook_profile", "twitter")
# 允許發文的社團（帳號必須已是成員）。key 即平台鍵；id 只能是數字，橋接程式也會再驗一次。
GROUPS: dict[str, dict[str, str]] = {
    "fbgroup_3208727879422567": {"id": "3208727879422567", "name": "AI咒語公社", "short": "AI咒語公社"},
    "fbgroup_592850912909945": {"id": "592850912909945", "short": "小小詠唱師",
                                "name": "ChatGPT Image 2 + Seedance 2.0 and ALL AI生成式藝術小小詠唱師"},
    "fbgroup_795524902323495": {"id": "795524902323495", "name": "AI Prompt Party", "short": "AI Prompt Party"},
    "fbgroup_792222238781874": {"id": "792222238781874", "name": "AI Art Image Hub", "short": "AI Art Image Hub"},
}
ALL_PLATFORMS = PLATFORMS + tuple(GROUPS)
# 社團只發這幾個（使用者 2026-12-10：再多會被降觸及）。社團禁止洗版；兩個社團之間至少隔這麼久才送下一個。
GROUP_GAP_SECONDS = int(os.getenv("DAILY_GROUP_GAP_SECONDS", "300"))
GROUP_DAILY_LIMIT = 2  # 小小詠唱師規定一天至多 3 則；保守留 1 則餘裕
LEDGER = manifest.DAILY_ROOT / "ledger.jsonl"
_SUBMIT_LOCK = threading.Lock()  # 只有一個 Discord 監聽程序會 submit，程序內的鎖就夠


def default_platforms(data: dict[str, Any]) -> tuple[str, ...]:
    """個人頁 + X 一律；社團只在這則貼文 compose 過社團版時才算（舊貼文不會被悄悄加社團）。

    不補發（使用者 2026-12-10）：只要已有任何平台發出（或待確認），就只留下當時送過的社團
    （有收據，失敗的仍可重試）；沒送過的社團一律不加，包含因每日上限延後的。
    """
    composed = data.get("composed") or {}
    groups = tuple(k for k in GROUPS if k in composed)
    if any(_prior_blocks(data, p) for p in ALL_PLATFORMS):
        tried = {receipt.get("platform") for receipt in data.get("publish", [])}
        groups = tuple(k for k in groups if k in tried)
    return PLATFORMS + groups


def _caption_file(platform: str) -> str:
    return {"facebook_profile": "facebook.txt", "twitter": "x.txt"}.get(platform, "group.txt")


def _headers() -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    token = os.getenv("BROWSER_CDP_BRIDGE_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def plan(directory: Path, platforms: tuple[str, ...] | None = None) -> dict[str, Any]:
    """組出每個平台要發的內容與指紋；媒體會先複製到 bridge 允許的 output/ 之下。"""
    data = manifest.load(directory)
    manifest.assert_publishable(data)
    platforms = platforms or default_platforms(data)
    unknown = [p for p in platforms if p not in ALL_PLATFORMS]
    if unknown:
        raise manifest.ManifestError(f"未知的發布平台：{unknown}")
    composed = {p: directory / "out" / _caption_file(p) for p in platforms}
    for platform, path in composed.items():
        if not path.is_file() or platform not in (data.get("composed") or {}):
            raise manifest.ManifestError(
                f"尚未 compose {platform}：請先執行 compose（社團版用 compose-groups）。")
    if data.get("pack"):  # 模板包：圖片、公開模板、公開填空必須逐字一致，才允許送審或發布
        from . import pack, video
        if pack.is_video(data):
            final = directory / data["video"]["file"]
            if not final.is_file() or video.sha256_of(final) != data["video"]["sha256"]:
                raise manifest.ManifestError("final.mp4 不存在或內容和 compile 當時不同：請重新 compile。")
        facebook = composed.get("facebook_profile")
        pack.verify(data, facebook.read_text(encoding="utf-8") if facebook else None)
    stage = MEDIAOVERLOAD_ROOT / "output" / "ai_art_lab" / directory.name
    stage.mkdir(parents=True, exist_ok=True)
    result: dict[str, Any] = {}
    digest = hashlib.sha256()
    for platform in platforms:
        caption = composed[platform].read_text(encoding="utf-8")
        staged: list[str] = []
        for rel in data["composed"][platform]["media"]:
            src = directory / rel
            dest = stage / f"{platform}_{Path(rel).name}"
            shutil.copyfile(src, dest)
            staged.append(str(dest))
            digest.update(dest.read_bytes())
        digest.update(platform.encode())
        digest.update(caption.encode("utf-8"))
        result[platform] = {"caption": caption, "media": staged}
        if platform in GROUPS:
            result[platform]["group_id"] = GROUPS[platform]["id"]
    return {"platforms": result, "digest": digest.hexdigest()[:12]}


def _prior_blocks(data: dict[str, Any], platform: str) -> str | None:
    for receipt in data.get("publish", []):
        if receipt.get("platform") == platform and receipt.get("status") in {"published", "unconfirmed"}:
            return receipt["status"]
    return None


def _ledger_group_rows() -> list[tuple[str, datetime]]:
    """ledger 裡社團的發布紀錄（published／unconfirmed），回傳 (平台鍵, 時間)。"""
    if not LEDGER.is_file():
        return []
    rows = []
    for line in LEDGER.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
            when = datetime.fromisoformat(row["at"])
        except (ValueError, KeyError):
            continue
        if row.get("platform") in GROUPS and row.get("status") in {"published", "unconfirmed"}:
            rows.append((row["platform"], when if when.tzinfo else when.replace(tzinfo=timezone.utc)))
    return rows


def _group_posts_today(platform: str) -> int:
    """今天（本機日期）這個社團已經有幾筆非失敗的發布紀錄；用來守每日上限。"""
    today = datetime.now().astimezone().date()
    return sum(1 for key, when in _ledger_group_rows() if key == platform and when.astimezone().date() == today)


def _group_wait_seconds() -> float:
    """距離任何社團上一次發文還要等多久才滿 GROUP_GAP_SECONDS（跨貼文、跨執行都算）。"""
    rows = _ledger_group_rows()
    if not rows:
        return 0.0
    elapsed = (datetime.now(timezone.utc) - max(when for _, when in rows)).total_seconds()
    return max(0.0, GROUP_GAP_SECONDS - max(elapsed, 0.0))


def remaining_platforms(data: dict[str, Any]) -> tuple[str, ...]:
    """這則貼文還沒有發布／待確認收據的平台（送審與發布都以此為準）。"""
    return tuple(p for p in default_platforms(data) if not _prior_blocks(data, p))


def _post(platform: str, item: dict[str, Any], submit: bool) -> dict[str, Any]:
    health = requests.get(f"{BRIDGE_URL}/health", headers=_headers(), timeout=5)
    if health.status_code != 200 or not health.json().get("ok"):
        raise manifest.ManifestError(f"bridge 不健康：{health.text[:200]}")
    try:
        response = requests.post(
            f"{BRIDGE_URL}/publish", headers=_headers(), timeout=900,
            json={"platform": "facebook_group" if platform in GROUPS else platform,
                  "caption": item["caption"], "hashtags": "", "media_paths": item["media"], "submit": submit,
                  **({"group_id": item["group_id"]} if platform in GROUPS else {})},
        )
    except requests.RequestException as exc:
        if submit:  # bridge 可能仍在發：絕不能當成失敗重發
            return {"platform": platform, "status": "unconfirmed", "verified": False, "error": str(exc)}
        raise manifest.ManifestError(f"bridge 預檢失敗：{exc}") from exc
    try:
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError("bridge 回應不是 JSON 物件")
        if response.status_code == 200 and payload.get("ok"):
            receipt = dict(payload["receipt"])
            receipt["platform"] = platform  # 橋接回的是 facebook_group；收據用我們的平台鍵，社團之間才不會互相擋
            return receipt
    except (ValueError, KeyError, TypeError) as exc:
        if submit:  # 看不懂回應不代表沒發出去：當成待確認，絕不重發
            return {"platform": platform, "status": "unconfirmed", "verified": False,
                    "error": f"bridge 回應無法解析：{exc}；HTTP {response.status_code} {response.text[:200]}"}
        raise manifest.ManifestError(f"bridge 預檢回應無法解析：{exc}") from exc
    if submit and response.status_code >= 500:  # 500 可能發生在按下發佈之後：同樣不能當成失敗重發
        return {"platform": platform, "status": "unconfirmed", "verified": False,
                "error": f"bridge HTTP {response.status_code}：{payload.get('error', response.text[:200])}"}
    status = "unconfirmed" if payload.get("error_type") == "BrowserCdpUnconfirmedError" else "failed"
    return {"platform": platform, "status": status, "verified": False, "error": payload.get("error", response.text[:300])}


def run(directory: Path, *, mode: str, confirm: str = "", platforms: tuple[str, ...] | None = None,
        sleep=time.sleep) -> dict[str, Any]:
    """submit 一次只跑一則：兩則貼文連續按通過時，後者排隊，社團間隔與每日上限才算得準。"""
    with _SUBMIT_LOCK if mode == "submit" else nullcontext():
        return _run(directory, mode=mode, confirm=confirm, platforms=platforms, sleep=sleep)


def _run(directory: Path, *, mode: str, confirm: str, platforms: tuple[str, ...] | None, sleep) -> dict[str, Any]:
    data = manifest.load(directory)
    built = plan(directory, platforms)
    platforms = tuple(built["platforms"])
    if mode == "preview":
        return built
    if mode == "check":
        return {"digest": built["digest"],
                "checks": {p: _post(p, built["platforms"][p], submit=False) for p in platforms}}
    if mode != "submit":
        raise manifest.ManifestError(f"未知模式：{mode}")
    if confirm != built["digest"]:
        raise manifest.ManifestError(f"--confirm 與目前內容指紋 {built['digest']} 不符：請重新 preview 並讓使用者核准。")
    review = data.get("review") or {}
    if review.get("status") != "publishing" or review.get("digest") != confirm:
        # 對外發布只走 Discord：按鈕回呼會先把狀態搶占成 publishing，且指紋必須是送審當下那一份。
        raise manifest.ManifestError("這則貼文沒有對應這份內容的 Discord 核准（review 不是 publishing）：不會發出。")
    receipts = []
    for platform in platforms:
        blocked = _prior_blocks(data, platform)
        if blocked:
            receipts.append({"platform": platform, "status": "skipped", "reason": f"已有 {blocked} 收據，拒絕重發"})
            continue
        if platform in GROUPS:
            if _group_posts_today(platform) >= GROUP_DAILY_LIMIT:
                receipts.append({"platform": platform, "status": "deferred",
                                 "reason": f"今天已發 {GROUP_DAILY_LIMIT} 則，守社團每日上限；沒有發出"})
                continue
            wait = _group_wait_seconds()
            if wait > 0:
                sleep(wait)  # 任何社團剛發完：隔開時間，不連發（跨貼文也算）
        receipt = _post(platform, built["platforms"][platform], submit=True)
        receipt["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        receipts.append(receipt)
        if receipt["status"] not in {"skipped", "deferred"}:
            data.setdefault("publish", []).append(receipt)
            manifest.save(directory, data)  # 每發一個平台就落盤，中途失敗也不會遺失收據
            LEDGER.parent.mkdir(parents=True, exist_ok=True)
            with LEDGER.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"post": directory.name, **receipt}, ensure_ascii=False) + "\n")
    return {"digest": built["digest"], "receipts": receipts}
