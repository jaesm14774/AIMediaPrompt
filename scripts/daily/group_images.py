"""每個社團各自一張新生成的範例圖（DAILY_GROUP_FRESH_IMAGES，預設 0 = 關閉）。

同一篇貼到四個社團，圖片一模一樣容易被 FB 當成重複內容。打開後，compose（或 compose-groups）會替每個社團
用**同一個 prompt**（目前模板 + 該變體的填空，逐字）再抽一張，換掉發布順序裡的前 N 張；個人頁與 X 的圖不變。

* 只在 compose 時生成，送審前就落盤：新圖算進內容指紋，Discord 審核附一張總覽圖，按 ✅ 之後絕不重生。
* prompt 不變，所以「公開的模板 + 填空就是生圖用的 prompt」這條鐵則照樣成立（pack.verify 也會檢查這些新圖）。
* 新圖不登記成 round、不扣模板包的審核預算、不經 AI 審核；真正把關的是 Discord 上的人工審核（總覽圖）。
* 生成失敗、沒有產出、或抽到跟別張一模一樣的圖：那一格退回原圖，記成 fallback，審核訊息會列出來。
* 只支援圖片模板包；影片包與舊的單一 prompt 貼文不受影響。
* 重跑 compose 時，prompt 沒變、檔案還在的新圖直接沿用，不重抽；失敗過的格子會再試一次。
"""
from __future__ import annotations

import hashlib
import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import manifest

# 每個社團換掉幾張（從發布順序第一張、也就是封面開始）。0 = 關閉（舊行為：社團與個人頁同一組圖）。
FRESH_IMAGES = int(os.getenv("DAILY_GROUP_FRESH_IMAGES", "0"))
PREVIEW = "card/group-images.jpg"  # Discord 審核用的總覽圖（card/ 不進版控）
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}

Generator = Callable[..., Path]


def enabled(data: dict[str, Any]) -> bool:
    from . import pack
    return FRESH_IMAGES > 0 and bool(data.get("pack")) and not pack.is_video(data)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _round_of(data: dict[str, Any], file: str) -> dict[str, Any]:
    return next(r for r in data["rounds"] if any(s["file"] == file for s in r["samples"]))


def default_generator(prompt: str, *, model: str, aspect: str, out_dir: Path, reference: Path | None) -> Path:
    from . import flow
    return flow.generate_extra(prompt, model=model, aspect=aspect, out_dir=out_dir, reference=reference)


def _reusable(entry: dict[str, Any] | None, directory: Path, variant: str, prompt: str, model: str) -> bool:
    return bool(entry) and entry.get("status") == "fresh" and entry.get("variant") == variant \
        and entry.get("prompt") == prompt and entry.get("model") == model \
        and (directory / entry["file"]).is_file() and _sha(directory / entry["file"]) == entry.get("sha256")


def refresh(directory: Path, data: dict[str, Any], *, generator: Generator | None = None) -> list[str]:
    """替每個社團準備新圖，結果寫進 data["group_images"]；回傳要讓審核者看到的警告。不會丟例外。"""
    from . import pack, publish
    if not enabled(data):
        data.pop("group_images", None)
        (directory / PREVIEW).unlink(missing_ok=True)
        return []
    generator = generator or default_generator
    count = min(FRESH_IMAGES, len(data["approved"]))
    previous = data.get("group_images") or {}
    seen = {_sha(directory / f) for f in data["approved"] if (directory / f).is_file()}
    result: dict[str, list[dict[str, Any]]] = {}
    warnings: list[str] = []
    for key, group in publish.GROUPS.items():
        entries = []
        for slot in range(count):
            original, variant = data["approved"][slot], data["approved_variants"][slot]
            prompt = pack.variant_prompt(data, variant)
            rnd = _round_of(data, original)
            base = {"slot": slot, "variant": variant, "replaces": original, "prompt": prompt, "model": rnd["model"]}
            old = next((e for e in previous.get(key, []) if e.get("slot") == slot), None)
            if _reusable(old, directory, variant, prompt, rnd["model"]):
                entries.append({**old, "replaces": original})
                seen.add(old["sha256"])
                continue
            tmp = directory / "media" / f"_group_{key}_{slot + 1}"
            shutil.rmtree(tmp, ignore_errors=True)
            try:
                reference = directory / rnd["reference"] if rnd.get("reference") else None
                produced = generator(prompt, model=rnd["model"], aspect=rnd["aspect"], out_dir=tmp,
                                     reference=reference)
                if not produced or not Path(produced).is_file() or Path(produced).suffix.lower() not in IMAGE_SUFFIXES:
                    raise manifest.ManifestError("沒有產出圖片")
                digest = _sha(Path(produced))
                if digest in seen:
                    raise manifest.ManifestError("抽到的圖跟別張一模一樣")
                dest = directory / "media" / f"group_{key}_{slot + 1}{Path(produced).suffix.lower()}"
                for stale in dest.parent.glob(f"group_{key}_{slot + 1}.*"):
                    stale.unlink()
                shutil.move(str(produced), dest)
                seen.add(digest)
                entries.append({**base, "file": f"media/{dest.name}", "sha256": digest, "status": "fresh"})
            except Exception as exc:  # noqa: BLE001 — 任何失敗都退回原圖，不讓社團版整個掛掉
                entries.append({**base, "file": original, "status": "fallback", "error": str(exc)[:200]})
                warnings.append(f"{group['short']} 第 {slot + 1} 張：{str(exc)[:80]}")
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        result[key] = entries
    data["group_images"] = result
    render_preview(directory, data)
    if warnings:
        return [f"社團新圖有 {len(warnings)} 張沒生成，那幾格退回原圖（{'；'.join(warnings)}）"]
    return []


def apply(media: list[str], data: dict[str, Any], key: str) -> list[str]:
    """把這個社團的新圖換進圖序（同一格、同一個變體）；fallback 的格子保持原圖。"""
    media = list(media)
    for entry in (data.get("group_images") or {}).get(key, []):
        if entry.get("status") == "fresh" and media[entry["slot"]] == entry["replaces"]:
            media[entry["slot"]] = entry["file"]
    return media


def fresh_count(data: dict[str, Any]) -> int:
    return sum(e.get("status") == "fresh" for entries in (data.get("group_images") or {}).values() for e in entries)


def render_preview(directory: Path, data: dict[str, Any]) -> Path | None:
    """總覽圖：一列一個社團（G1..G4，順序同 publish.GROUPS），一欄一格；給 Discord 審核者一眼看完全部新圖。"""
    from PIL import Image, ImageDraw

    from . import publish
    out = directory / PREVIEW
    rows = [(data.get("group_images") or {}).get(k, []) for k in publish.GROUPS]
    if not any(e.get("status") == "fresh" for row in rows for e in row):
        out.unlink(missing_ok=True)
        return None
    cols = max(len(r) for r in rows)
    cell, label = 300, 56
    sheet = Image.new("RGB", (label + cols * cell, len(rows) * cell), (20, 22, 30))
    draw = ImageDraw.Draw(sheet)
    for r, row in enumerate(rows):
        draw.text((12, r * cell + cell // 2 - 8), f"G{r + 1}", fill=(255, 196, 61))
        for entry in row:
            try:
                with Image.open(directory / entry["file"]) as img:
                    thumb = img.convert("RGB")
                    thumb.thumbnail((cell - 8, cell - 8))
            except Exception:  # noqa: BLE001, S112 — 讀不到就留白，審核者看得到缺格
                continue
            x, y = label + entry["slot"] * cell + 4, r * cell + 4
            sheet.paste(thumb, (x, y))
            if entry.get("status") != "fresh":  # 退回原圖的格子標出來
                draw.rectangle([x, y, x + thumb.width - 1, y + thumb.height - 1], outline=(255, 80, 80), width=6)
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, quality=85)
    return out


def verify(data: dict[str, Any], directory: Path | None = None) -> None:
    """發布前檢查：新圖的 prompt 必須逐字等於目前『模板 + 填空』，社團圖序裡不能出現來路不明的圖。"""
    from . import pack, publish
    composed = data.get("composed") or {}
    profile = composed.get("facebook_profile", {}).get("media", [])
    for key in publish.GROUPS:
        entries = (data.get("group_images") or {}).get(key, [])
        allowed = set(profile)
        for entry in entries:
            if entry.get("status") != "fresh":
                continue
            if entry["prompt"] != pack.variant_prompt(data, entry["variant"]):
                raise manifest.ManifestError(
                    f"{key} 的新圖 {entry['file']} 不是用目前『模板 + 填空』生成的：請重新 compose。")
            path = directory / entry["file"] if directory is not None else None
            if path is not None and (not path.is_file() or _sha(path) != entry["sha256"]):
                raise manifest.ManifestError(f"{key} 的新圖 {entry['file']} 在 compose 之後被換過：請重新 compose。")
            allowed.add(entry["file"])
        stray = [m for m in composed.get(key, {}).get("media", []) if m not in allowed]
        if stray:
            raise manifest.ManifestError(f"{key} 的圖序裡有不是核准圖也不是社團新圖的檔案：{stray}")
