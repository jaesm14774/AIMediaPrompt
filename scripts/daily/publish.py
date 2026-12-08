"""發布：透過 mediaoverload 已在跑的 Chrome CDP bridge，發到個人 FB 與 X。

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
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from . import manifest

BRIDGE_URL = os.getenv("BROWSER_CDP_BRIDGE_URL", "http://127.0.0.1:9225").rstrip("/")
MEDIAOVERLOAD_ROOT = Path(os.getenv("MEDIAOVERLOAD_ROOT", r"C:\Users\jaesm14774\Desktop\self_project\mediaoverload"))
PLATFORMS = ("facebook_profile", "twitter")
LEDGER = manifest.DAILY_ROOT / "ledger.jsonl"


def _headers() -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    token = os.getenv("BROWSER_CDP_BRIDGE_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def plan(directory: Path, platforms: tuple[str, ...] = PLATFORMS) -> dict[str, Any]:
    """組出每個平台要發的內容與指紋；媒體會先複製到 bridge 允許的 output/ 之下。"""
    data = manifest.load(directory)
    manifest.assert_publishable(data)
    composed = {p: (directory / "out" / ("facebook.txt" if p == "facebook_profile" else "x.txt")) for p in platforms}
    for path in composed.values():
        if not path.is_file():
            raise manifest.ManifestError("尚未 compose：請先執行 compose。")
    if data.get("pack"):  # 模板包：圖片、公開模板、公開填空必須逐字一致，才允許送審或發布
        from . import pack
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
    return {"platforms": result, "digest": digest.hexdigest()[:12]}


def _prior_blocks(data: dict[str, Any], platform: str) -> str | None:
    for receipt in data.get("publish", []):
        if receipt.get("platform") == platform and receipt.get("status") in {"published", "unconfirmed"}:
            return receipt["status"]
    return None


def _post(platform: str, item: dict[str, Any], submit: bool) -> dict[str, Any]:
    health = requests.get(f"{BRIDGE_URL}/health", headers=_headers(), timeout=5)
    if health.status_code != 200 or not health.json().get("ok"):
        raise manifest.ManifestError(f"bridge 不健康：{health.text[:200]}")
    try:
        response = requests.post(
            f"{BRIDGE_URL}/publish", headers=_headers(), timeout=900,
            json={"platform": platform, "caption": item["caption"], "hashtags": "",
                  "media_paths": item["media"], "submit": submit},
        )
    except requests.RequestException as exc:
        if submit:  # bridge 可能仍在發：絕不能當成失敗重發
            return {"platform": platform, "status": "unconfirmed", "verified": False, "error": str(exc)}
        raise manifest.ManifestError(f"bridge 預檢失敗：{exc}") from exc
    payload = response.json()
    if response.status_code == 200 and payload.get("ok"):
        return payload["receipt"]
    status = "unconfirmed" if payload.get("error_type") == "BrowserCdpUnconfirmedError" else "failed"
    return {"platform": platform, "status": status, "verified": False, "error": payload.get("error", response.text[:300])}


def run(directory: Path, *, mode: str, confirm: str = "", platforms: tuple[str, ...] = PLATFORMS) -> dict[str, Any]:
    data = manifest.load(directory)
    built = plan(directory, platforms)
    if mode == "preview":
        return built
    if mode == "check":
        return {"digest": built["digest"],
                "checks": {p: _post(p, built["platforms"][p], submit=False) for p in platforms}}
    if mode != "submit":
        raise manifest.ManifestError(f"未知模式：{mode}")
    if confirm != built["digest"]:
        raise manifest.ManifestError(f"--confirm 與目前內容指紋 {built['digest']} 不符：請重新 preview 並讓使用者核准。")
    receipts = []
    for platform in platforms:
        blocked = _prior_blocks(data, platform)
        if blocked:
            receipts.append({"platform": platform, "status": "skipped", "reason": f"已有 {blocked} 收據，拒絕重發"})
            continue
        receipt = _post(platform, built["platforms"][platform], submit=True)
        receipt["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        receipts.append(receipt)
        if receipt["status"] != "skipped":
            data.setdefault("publish", []).append(receipt)
            manifest.save(directory, data)  # 每發一個平台就落盤，中途失敗也不會遺失收據
            LEDGER.parent.mkdir(parents=True, exist_ok=True)
            with LEDGER.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"post": directory.name, **receipt}, ensure_ascii=False) + "\n")
    return {"digest": built["digest"], "receipts": receipts}
