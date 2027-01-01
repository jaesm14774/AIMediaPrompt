"""發布：透過 mediaoverload 已在跑的 Chrome CDP bridge，發到 FB 社團與 X（版規要求時才發個人 FB）。

個人頁（使用者 2027-01-01）：只有這一包要進的社團裡，有 requires_profile 的社團時才發；其餘只發社團與 X。
社團（GROUPS）：每個社團是獨立的平台鍵（fbgroup_<id>，檔名安全、收據互不影響），文案與圖序跟個人專頁相同（模板放內文），
copy.json 有 group_hooks 時各社團換成自己的開頭（out/<平台鍵>.txt）。
每一包只進 GROUPS_PER_PACK 個社團（輪替，compose 時決定）；圖片包的社團版最後一張是公式圖解卡，不是個人頁的 Prompt 卡。
提交時社團之間與個人頁之後都會間隔 GROUP_GAP_SECONDS，避免被當成洗版。
DAILY_GROUP_STAGGER_HOURS > 0 時改成「社團排程」：按 ✅ 當下只發 X（與需要發的個人頁），社團記成 scheduled，
每個社團比前一個晚 N 小時；到期由 `publish-due`（排程器每 15 分鐘跑一次）送出。這是同一次核准的一部分，不是補發。

三道防線（對外發文不可逆，所以刻意囉嗦）：
1. preview：只印出「將要發的完整文案與媒體」和內容指紋（digest），不連網。
2. check：bridge 預檢，填好編輯框但 submit=false，不會送出。
3. submit：必須帶 preview 印出的 --confirm <digest>，內容改一個字指紋就變，等於要重新核准。
   已有 verified 或 unconfirmed 收據的平台一律拒絕重發（unconfirmed 要先人工到帳號上確認）。
"""
from __future__ import annotations

import hashlib
import itertools
import json
import os
import shutil
import threading
import time
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

from . import manifest

BRIDGE_URL = os.getenv("BROWSER_CDP_BRIDGE_URL", "http://127.0.0.1:9225").rstrip("/")
MEDIAOVERLOAD_ROOT = Path(os.getenv("MEDIAOVERLOAD_ROOT", r"C:\Users\jaesm14774\Desktop\self_project\mediaoverload"))
PLATFORMS = ("facebook_profile", "twitter")
# 允許發文的社團（帳號必須已是成員）。清單放在不進 git 的 config/daily_groups.json（範例：daily_groups.example.json），
# 也可用環境變數 DAILY_GROUPS_FILE 指定路徑。檔案不存在就等於沒有社團，只發個人頁與 X。
# 版規要求也要發在個人頁的社團，在那一列加 "requires_profile": true。
GROUPS_FILE = Path(os.getenv("DAILY_GROUPS_FILE") or Path(__file__).resolve().parents[2] / "config" / "daily_groups.json")


def load_groups(path: Path | None = None) -> dict[str, dict[str, Any]]:
    """讀本機社團清單。key 即平台鍵 fbgroup_<id>；id 只能是數字，橋接程式也會再驗一次。"""
    path = path or GROUPS_FILE
    if not path.is_file():
        return {}
    rows = json.loads(path.read_text(encoding="utf-8")).get("groups", [])
    groups: dict[str, dict[str, Any]] = {}
    for row in rows:
        gid = str(row.get("id", "")).strip()
        if not gid.isdigit():
            raise ValueError(f"{path}: 社團 id 必須是數字：{gid!r}")
        requires_profile = row.get("requires_profile", False)
        if not isinstance(requires_profile, bool):  # "false" 這種字串會被當成真
            raise ValueError(f"{path}: 社團 {gid} 的 requires_profile 只能是 true 或 false")
        short = str(row.get("short") or row.get("name") or gid)
        groups[f"fbgroup_{gid}"] = {"id": gid, "name": str(row.get("name") or short), "short": short,
                                   "requires_profile": requires_profile}
    return groups


GROUPS: dict[str, dict[str, Any]] = load_groups()
ALL_PLATFORMS = PLATFORMS + tuple(GROUPS)
# 社團只發這幾個（使用者 2026-12-10：再多會被降觸及）。社團禁止洗版；兩個社團之間至少隔這麼久才送下一個。
GROUP_GAP_SECONDS = int(os.getenv("DAILY_GROUP_GAP_SECONDS", "300"))
GROUP_DAILY_LIMIT = 2  # 有社團規定一天至多 3 則；保守留 1 則餘裕
# 0 = 舊行為（按 ✅ 當下全部發完）。設成 3 就是個人頁先發，社團每隔 3 小時一個。要先把 publish-due 排進排程器再打開。
GROUP_STAGGER_HOURS = float(os.getenv("DAILY_GROUP_STAGGER_HOURS", "0"))
GROUP_SCHEDULE_GRACE_HOURS = 24  # 排程過期太久（電腦關機、排程器沒跑）就不發：跟「不補發」同一個精神
# 輪替（原創性）：每一包只進這麼多個社團，同一組素材一天不會在所有社團重複出現。0 = 舊行為（全部社團）。
# 在 compose 階段就決定並存進 post.json（group_rotation）：核准指紋涵蓋的社團名單從此固定，沒被選到的社團這一包就是不發（不補發）。
GROUPS_PER_PACK = int(os.getenv("DAILY_GROUPS_PER_PACK", "2"))
LEDGER = manifest.DAILY_ROOT / "ledger.jsonl"
_SUBMIT_LOCK = threading.Lock()  # 只有一個 Discord 監聽程序會 submit，程序內的鎖就夠


def default_platforms(data: dict[str, Any]) -> tuple[str, ...]:
    """X 一律；社團只在這則貼文 compose 過社團版時才算（舊貼文不會被悄悄加社團）。

    個人頁只在這次要進的社團有人要求（requires_profile）時才加；沒設定任何社團時照舊發個人頁。
    已經送過個人頁的貼文保留它，核准當下的指紋與失敗重試才對得上。

    不補發（使用者 2026-12-10）：只要已有任何平台發出（或待確認），就只留下當時送過的社團
    （有收據，失敗的仍可重試）；沒送過的社團一律不加，包含因每日上限延後的。
    """
    composed = composed_view(data)
    groups = tuple(k for k in GROUPS if k in composed)
    tried: set[str] = set()
    if any(_prior_blocks(data, p) for p in ALL_PLATFORMS):
        tried = {receipt.get("platform") for receipt in data.get("publish", [])}
        tried |= {item.get("platform") for item in data.get("group_schedule", [])}  # 核准當下排進去的也算送過
        groups = tuple(k for k in groups if k in tried)
    profile = not GROUPS or "facebook_profile" in tried or any(GROUPS[k].get("requires_profile") for k in groups)
    return tuple(p for p in PLATFORMS if profile or p != "facebook_profile") + groups


def _rotation_cycle(keys: tuple[str, ...], count: int) -> list[tuple[str, ...]]:
    """所有組合的固定順序；剛好能分兩半時，互補的兩組排在一起（4 選 2：12/34、13/24、14/23）。"""
    cycle: list[tuple[str, ...]] = []
    for combo in itertools.combinations(keys, count):
        for pick in (combo, tuple(k for k in keys if k not in combo)):
            if len(pick) == count and pick not in cycle:
                cycle.append(pick)
    return cycle


def select_groups(directory: Path, data: dict[str, Any], *, count: int | None = None) -> tuple[str, ...]:
    """這一包要進哪幾個社團（設定順序）。決定一次就存進 data["group_rotation"]，重新 compose 不會換人。

    照固定循環走：第幾組 = 其他貼文已經挑過幾次社團（被退回或放棄的包不算）。每兩包四個社團各一次，搭檔三種輪流；
    沒有亂數，所以結果可重現。
    """
    count = GROUPS_PER_PACK if count is None else count
    keys = tuple(GROUPS)
    if count <= 0 or count >= len(keys):
        return keys
    saved = [k for k in data.get("group_rotation") or [] if k in GROUPS]
    if len(saved) == count and len(set(saved)) == count:
        return tuple(k for k in keys if k in saved)
    turns = 0
    for path in directory.parent.glob("*/post.json"):
        if path.parent == directory:
            continue
        try:
            other = manifest.load(path.parent)
        except Exception:  # noqa: BLE001 — 壞掉的舊貼文不影響這次挑選
            continue
        dead = other.get("abandoned") or (other.get("review") or {}).get("status") == "rejected"
        turns += bool(other.get("group_rotation")) and not dead
    cycle = _rotation_cycle(keys, count)
    return cycle[turns % len(cycle)]


def _caption_path(directory: Path, platform: str) -> Path:
    if platform in GROUPS:
        from .compose import group_caption_path
        return group_caption_path(directory, platform)
    return directory / "out" / {"facebook_profile": "facebook.txt", "twitter": "x.txt"}[platform]


def _headers() -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    token = os.getenv("BROWSER_CDP_BRIDGE_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def all_groups_offer(data: dict[str, Any]) -> bool:
    """審核者能不能按「全發」：有輪替以外、已 compose 好的社團，且這一包還沒有任何平台發出（不補發）。"""
    return bool(data.get("composed_extra")) and not any(_prior_blocks(data, p) for p in ALL_PLATFORMS)


def composed_view(data: dict[str, Any]) -> dict[str, Any]:
    """這一包實際要發的內容：按過「全發」（group_scope=all）才把 composed_extra 併進來；post.json 裡兩者分開存。"""
    composed = data.get("composed") or {}
    if data.get("group_scope") != "all":
        return composed
    return {**composed, **(data.get("composed_extra") or {})}


def reset_group_scope(directory: Path) -> None:
    """重新送審回到預設：上次核准什麼都沒發出去，它留下的全發範圍與社團排程一起作廢。"""
    data = manifest.load(directory)
    if drop_unsent_approval(data):
        manifest.save(directory, data)


def drop_unsent_approval(data: dict[str, Any]) -> bool:
    """沒有任何平台發出時，移除 group_scope 與 group_schedule；有移除回傳 True。"""
    if any(_prior_blocks(data, p) for p in ALL_PLATFORMS):
        return False
    dropped = [data.pop(key, None) for key in ("group_scope", "group_schedule")]
    return any(dropped)


def plan(directory: Path, platforms: tuple[str, ...] | None = None, *, all_groups: bool = False) -> dict[str, Any]:
    """組出每個平台要發的內容與指紋；媒體會先複製到 bridge 允許的 output/ 之下。"""
    data = manifest.load(directory)
    manifest.assert_publishable(data)
    if all_groups:
        data = {**data, "group_scope": "all"}
    entries = composed_view(data)
    platforms = platforms or default_platforms(data)
    unknown = [p for p in platforms if p not in ALL_PLATFORMS]
    if unknown:
        raise manifest.ManifestError(f"未知的發布平台：{unknown}")
    composed = {p: _caption_path(directory, p) for p in platforms}
    for platform, path in composed.items():
        if not path.is_file() or platform not in entries:
            raise manifest.ManifestError(
                f"尚未 compose {platform}：請先執行 compose（社團版用 compose-groups）。")
    if data.get("pack"):  # 模板包：圖片、公開模板、公開填空必須逐字一致，才允許送審或發布
        from . import pack, video
        if pack.is_video(data):
            final = directory / data["video"]["file"]
            if not final.is_file() or video.sha256_of(final) != data["video"]["sha256"]:
                raise manifest.ManifestError("final.mp4 不存在或內容和 compile 當時不同：請重新 compile。")
        captions = {path.read_text(encoding="utf-8") for p, path in composed.items() if p != "twitter"}
        for text in captions or {None}:  # 個人頁不發時，社團全文也要逐字含模板與填空
            pack.verify(data, text)
    stage = MEDIAOVERLOAD_ROOT / "output" / "ai_art_lab" / directory.name
    stage.mkdir(parents=True, exist_ok=True)
    result: dict[str, Any] = {}
    digest = hashlib.sha256()
    for platform in platforms:
        caption = composed[platform].read_text(encoding="utf-8")
        staged: list[str] = []
        for rel in entries[platform]["media"]:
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
    if GROUP_STAGGER_HOURS > 0:  # 社團只記排程，按 ✅ 這一刻不發（排程失敗過的社團這次直接重試）
        pending = {i["platform"] for i in data.get("group_schedule", []) if not i.get("done")}
        listed = {i["platform"] for i in data.get("group_schedule", [])}
        new = [p for p in platforms if p in GROUPS and p not in listed and not _prior_blocks(data, p)]
        receipts += [{"platform": p, "status": "scheduled", "verified": False, "reason": "已排程，等 publish-due"}
                     for p in platforms if p in pending]
        receipts += _schedule_groups(directory, data, built["digest"], new)
        platforms = tuple(p for p in platforms if p not in pending and p not in new)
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
        receipts.append(_send(directory, data, platform, built["platforms"][platform]))
    return {"digest": built["digest"], "receipts": receipts}


def _send(directory: Path, data: dict[str, Any], platform: str, item: dict[str, Any]) -> dict[str, Any]:
    receipt = _post(platform, item, submit=True)
    receipt["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if receipt["status"] not in {"skipped", "deferred"}:
        data.setdefault("publish", []).append(receipt)
        manifest.save(directory, data)  # 每發一個平台就落盤，中途失敗也不會遺失收據
        LEDGER.parent.mkdir(parents=True, exist_ok=True)
        with LEDGER.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"post": directory.name, **receipt}, ensure_ascii=False) + "\n")
    return receipt


def _schedule_groups(directory: Path, data: dict[str, Any], digest: str, groups: list[str]) -> list[dict[str, Any]]:
    if not groups:
        return []
    now = datetime.now(timezone.utc)
    schedule = []
    for i, platform in enumerate(groups):
        due = now + timedelta(hours=GROUP_STAGGER_HOURS * (i + 1))
        schedule.append({"platform": platform, "due": due.isoformat(timespec="seconds"), "digest": digest})
    data["group_schedule"] = data.get("group_schedule", []) + schedule
    manifest.save(directory, data)
    return [{"platform": item["platform"], "status": "scheduled", "verified": False, "due": item["due"],
             "reason": f"{item['due']} 後由 publish-due 送出"} for item in schedule]


def run_due(directory: Path, *, now: datetime | None = None, sleep=time.sleep) -> list[dict[str, Any]]:
    """送出這則貼文已到期的排程社團。只發核准當下排進去的、內容指紋沒變的；過期太久就放棄（不補發）。"""
    with _SUBMIT_LOCK:
        data = manifest.load(directory)
        schedule = data.get("group_schedule") or []
        if not schedule:
            return []
        review = data.get("review") or {}
        digest = review.get("digest")
        if review.get("status") not in {"published", "needs_attention", "publishing"} or not digest:
            raise manifest.ManifestError("排程社團沒有 Discord 核准紀錄：不會發出。")
        built = plan(directory)  # 和按 ✅ 時同一組平台（X、需要時的個人頁、核准當下排進去的社團），指紋必須一樣
        if built["digest"] != digest:
            raise manifest.ManifestError(f"內容在核准後被改過（{digest} → {built['digest']}）：排程社團不會發出。")
        now = now or datetime.now(timezone.utc)
        receipts = []
        for item in schedule:
            platform = item["platform"]
            if item.get("done") or _prior_blocks(data, platform):
                continue
            due = datetime.fromisoformat(item["due"])
            if due > now:
                continue
            if (now - due).total_seconds() > GROUP_SCHEDULE_GRACE_HOURS * 3600:
                item["done"] = "expired"
                receipts.append({"platform": platform, "status": "expired", "reason": "排程過期超過 24 小時，不補發"})
                continue
            if _group_posts_today(platform) >= GROUP_DAILY_LIMIT:
                receipts.append({"platform": platform, "status": "deferred",
                                 "reason": f"今天已發 {GROUP_DAILY_LIMIT} 則，守社團每日上限；之後再試"})
                continue
            wait = _group_wait_seconds()
            if wait > 0:
                sleep(wait)
            receipt = _send(directory, data, platform, built["platforms"][platform])
            item["done"] = receipt["status"]
            receipts.append(receipt)
        manifest.save(directory, data)
        return receipts


def run_all_due(root: Path | None = None, **kwargs) -> dict[str, list[dict[str, Any]]]:
    """排程器呼叫：掃全部貼文，送出到期的排程社團。單一貼文出錯不影響其他貼文。"""
    results: dict[str, list[dict[str, Any]]] = {}
    for path in sorted((root or manifest.DAILY_ROOT).glob("*/post.json")):
        try:
            if not (manifest.load(path.parent).get("group_schedule")):
                continue
            got = run_due(path.parent, **kwargs)
        except manifest.ManifestError as exc:
            got = [{"status": "blocked", "error": str(exc)}]
        if got:
            results[path.parent.name] = got
    return results
