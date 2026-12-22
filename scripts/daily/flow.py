"""gflow-cli 包裝：只做「守門 + 呼叫 + 登記」，不替人重試（重試要花點數，由審核決定）。
圖片例外（使用者 2026-12-13）：gflow 一張都沒生出來（額度用完、逾時等）就改用本機 Krea（免費），
並記在貼文上，之後同一篇的圖直接走 Krea。影片沒有備援。

規則承襲 Antigravity / mediaoverload 的實戰：
* 圖片預設 nano3（Nano Banana 3）；nano-pro 已於 2026-12-22 退場，直接拒絕。
* 影片帶 --max-credits（veo-lite 每支約 10 點；omni 360p 每秒 1 點、720p 每秒 3 點）；2026-12-05 已退場的模型直接拒絕。
* 模板包影片的 prompt 逐字等於公開的動作模板 + 填空，不附加任何隱藏文字。
* 每個 round 的輸出先放暫存資料夾，再改名為穩定檔名，避免 gflow 自己的命名不可預期。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import manifest

IMAGE_MODELS = {"nano2", "nano21", "nano2.1", "nano-2.1", "nano2-lite", "nano3", "nano-3",
                "image4", "imagen4"}  # nano3 需 gflow-cli >= 0.116.0
RETIRED_IMAGE_MODELS = {"nano-pro"}  # 2026-12-22 退場（Google Flow 說明頁）
VIDEO_MODELS = {"omni-1.2", "omni-1.2-flash", "veo-lite", "veo-lite-lp"}
RETIRED_VIDEO_MODELS = {"omni-flash", "veo-fast", "veo-quality"}  # 2026-12-05 退場
IMAGE_ASPECTS = {"9:16", "16:9", "1:1", "4:3", "3:4"}
VIDEO_ASPECTS = {"9:16", "16:9"}
DEFAULT_ASPECT = "3:4"  # 最接近 FB/X 動態牆最吃版面的直式構圖
PACK_VIDEO_MODEL = "veo-lite"
GFLOW_SETUP_EXIT = 11  # gflow 的 profile 被佔用／設定錯誤：本機問題，不是 Flow 生不出圖，不切 Krea
VEO_CREDITS = 10  # gflow 文件：veo-lite 一支報價 10 點
MIN_SHORT_SIDE = 500  # 低於這個多半是 512 px 預覽檔（gflow 0.118 曾存成 288×512）；Krea 9:16 是 576，不會誤報

GUARD_SUFFIX = (
    " Keep every subject identical to the start frame; no new characters, no text, no watermark; "
    "normal anatomy; ambient sound only, no background music."
)


def gflow_env() -> dict[str, str]:
    env = dict(os.environ)
    env.update({
        "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "GFLOW_CLI_TELEMETRY": "0",
        "DO_NOT_TRACK": "1", "GFLOW_CLI_UPDATE_CHECK": "0",
    })
    return env


def credits_for(seconds: int, resolution: str = "360p") -> int:
    """omni 的點數上限（Google Flow 說明頁 2026-12-22）：360p 每秒 1 點、720p 每秒 3 點；超過 10 秒的部分加倍。"""
    base = seconds if seconds <= 10 else 10 + 2 * (seconds - 10)
    return base if resolution == "360p" else base * 3


def small_images(directory: Path, files: list[str]) -> list[str]:
    """短邊小於 MIN_SHORT_SIDE 的圖（檔名與尺寸）：多半是存到預覽檔。讀不出尺寸的略過，不影響登記。"""
    rows = []
    for rel in files:
        try:
            from PIL import Image
            with Image.open(directory / rel) as img:
                width, height = img.size
        except Exception:  # noqa: BLE001 — 只是提醒，任何讀圖錯誤都不能擋住已生好的圖
            continue
        if min(width, height) < MIN_SHORT_SIDE:
            rows.append(f"{rel}（{width}×{height}）")
    return rows


def build_image_argv(prompt: str, *, model: str, aspect: str, count: int, out_dir: Path,
                     reference: Path | None, project: str) -> list[str]:
    if model in RETIRED_IMAGE_MODELS:
        raise manifest.ManifestError(f"{model} 已於 2026-12-22 退場，請用 nano3 或 --backend krea")
    if model not in IMAGE_MODELS:
        raise manifest.ManifestError(f"不支援的圖片模型：{model}")
    if aspect not in IMAGE_ASPECTS:
        raise manifest.ManifestError(f"不支援的比例：{aspect}（可用 {sorted(IMAGE_ASPECTS)}）")
    if not 1 <= count <= 4:
        raise manifest.ManifestError("count 需在 1-4")
    argv = ["gflow", "image", "i2i" if reference else "t2i", " ".join(prompt.split())]
    if reference:
        argv += ["--ref", str(reference)]
    argv += ["--model", model, "--aspect", aspect, "--count", str(count), "--out", str(out_dir)]
    if project:
        argv += ["--project", project]
    return argv


def build_video_argv(prompt: str, *, start_frame: Path, model: str, seconds: int, aspect: str,
                     resolution: str, target: Path, project: str, guard: bool = True) -> list[str]:
    if model in RETIRED_VIDEO_MODELS:
        raise manifest.ManifestError(f"{model} 已於 2026-12-05 退場，請改用 omni-1.2")
    if model not in VIDEO_MODELS:
        raise manifest.ManifestError(f"不支援的影片模型：{model}")
    if aspect not in VIDEO_ASPECTS:
        raise manifest.ManifestError(f"影片比例只支援 {sorted(VIDEO_ASPECTS)}")
    veo = model.startswith("veo")
    argv = ["gflow", "video", "i2v", "--initial-frame", str(start_frame),
            " ".join(prompt.split()) + (GUARD_SUFFIX if guard else ""), "--model", model,
            "--aspect", aspect, "--count", "1",
            "--max-credits", str(VEO_CREDITS if veo else credits_for(seconds, resolution)), "--out-file", str(target)]
    if not veo:  # 秒數與解析度只有 omni 有；veo 帶了會在送出前被 gflow 擋下（2026-12-10 實測）
        argv += ["--duration", str(seconds), "--resolution", resolution]
    if project:
        argv += ["--project", project]
    return argv


def _run(argv: list[str]) -> int:
    print("$ " + " ".join(f'"{a}"' if " " in a else a for a in argv), flush=True)
    return subprocess.run(argv, env=gflow_env()).returncode


def _images_in(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"})


def generate_image(directory: Path, prompt: str, *, model: str = "nano3", aspect: str = DEFAULT_ASPECT,
                   count: int = manifest.SAMPLES_PER_ROUND, reference: str | None = None,
                   project: str = "", backend: str = "gflow", variant: str | None = None,
                   import_dir: str | None = None) -> dict[str, Any]:
    data = manifest.load(directory)
    extra: dict[str, Any] = {}
    if variant:  # 模板包：prompt 一律由「模板 + 填空」機械產生，不接受手寫
        from . import pack
        prompt = pack.check_can_generate(data, variant, count)
        extra = {"variant": variant, "template_version": pack.current_version(data)["id"]}
    else:
        manifest.check_can_generate(data, "image", prompt, count)
    ref_path = (directory / reference) if reference else None
    if ref_path and not ref_path.is_file():
        raise manifest.ManifestError(f"reference 不存在：{ref_path}")
    if backend not in {"gflow", "krea"}:
        raise manifest.ManifestError(f"未知後端：{backend}")
    if backend == "gflow" and data.get("image_backend") == "krea" and not ref_path:
        print("[WARN] 這篇先前 gflow 生圖失敗，已改用 Krea；本次直接走 Krea。", file=sys.stderr)
        backend = "krea"
    round_id = f"r{len(data['rounds']) + 1:02d}"
    tmp = directory / "media" / f"_{round_id}"
    tmp.mkdir(parents=True, exist_ok=True)
    fallback = ""
    if import_dir:
        # 使用者在 Flow 網頁用同一段 prompt 生好的圖（gflow 被擋時的路徑）：只換「圖從哪來」，登記與關卡不變。
        src_dir = Path(import_dir)
        if not src_dir.is_dir() or ref_path:
            shutil.rmtree(tmp, ignore_errors=True)
            raise manifest.ManifestError("--import-dir 需要是存在的資料夾，且不能和 --ref 併用。")
        if model != "nano3":
            shutil.rmtree(tmp, ignore_errors=True)
            raise manifest.ManifestError("匯入的圖只登記為 nano3（Flow 網頁預設模型）。")
        for i, src in enumerate(_images_in(src_dir), 1):
            shutil.copy2(src, tmp / f"w{i}_{src.name}")
        print(f"[import] 從 {src_dir} 匯入 {len(_images_in(tmp))} 張（Flow 網頁，nano3）", file=sys.stderr)
    elif backend == "gflow":
        # 一張一張生（使用者 2026-12-14）：count > 1 時也是分次各要 1 張，不一次要多張；
        # 某一次沒產出就停在這裡，只登記已收到的（一張都沒有才走下面的 Krea 備援）。
        code = 0
        for i in range(1, count + 1):
            part = tmp / f"_g{i}"
            part.mkdir(parents=True, exist_ok=True)
            code = _run(build_image_argv(prompt, model=model, aspect=aspect, count=1, out_dir=part,
                                         reference=ref_path, project=project or os.getenv("GFLOW_PROJECT", "")))
            got = _images_in(part)
            for src in got:
                src.replace(tmp / f"g{i}_{src.name}")
            shutil.rmtree(part, ignore_errors=True)
            if not got:
                break
        if not _images_in(tmp):
            if code == GFLOW_SETUP_EXIT:
                shutil.rmtree(tmp, ignore_errors=True)
                raise manifest.ManifestError(
                    f"gflow 被佔用或設定錯誤（exit {code}），未改用 Krea、未登記；等另一個 gflow 跑完再重跑。")
            fallback = f"gflow 沒有產出圖片（exit {code}）"
            if ref_path:
                shutil.rmtree(tmp, ignore_errors=True)
                raise manifest.ManifestError(f"{fallback}；Krea 不支援 --ref，沒有備援。未登記。")
            print(f"[WARN] {fallback}，改用 Krea。", file=sys.stderr)
            data["image_backend"] = "krea"  # 跟著本次 round 一起存檔；Krea 也失敗就不會記
            backend = "krea"
    if backend == "krea" and not import_dir:
        if ref_path:
            raise manifest.ManifestError("Krea 後端目前只支援文字生圖（不支援 --ref）。")
        from . import krea
        model = "krea2-turbo"
        try:
            krea.generate(prompt, aspect=aspect, count=count, out_dir=tmp)
        except Exception as exc:  # noqa: BLE001 - 連線中斷等 requests 例外也要清掉暫存、講清楚兩邊都失敗
            shutil.rmtree(tmp, ignore_errors=True)
            raise manifest.ManifestError(f"{fallback}；Krea 也失敗：{exc}" if fallback else str(exc)) from exc
    produced = _images_in(tmp)
    if not produced:
        shutil.rmtree(tmp, ignore_errors=True)
        who = "gflow 與 Krea 都" if fallback else "Krea "
        raise manifest.ManifestError(f"{who}沒有產出圖片；未扣預算、未登記。原因見上方 [krea2]／gflow 訊息。")
    files: list[str] = []
    for i, src in enumerate(produced, 1):
        dest = directory / "media" / f"{round_id}_{i}{src.suffix.lower()}"
        src.replace(dest)
        files.append(f"media/{dest.name}")
    shutil.rmtree(tmp, ignore_errors=True)
    if len(files) < count:
        hint = "" if variant else "單一 prompt 貼文要同一段 prompt 至少 2 個樣本才能核准。"  # 模板包每個變體只要 1 張，不補抽
        print(f"[WARN] {backend} 只回傳 {len(files)}/{count} 張；只登記實際收到的。{hint}", file=sys.stderr)
    rnd = manifest.add_round(data, kind="image", prompt=prompt, model=model, aspect=aspect, files=files,
                             reference=reference, extra=extra)
    manifest.save(directory, data)
    if small := small_images(directory, files):
        print(f"[WARN] 圖太小：{'、'.join(small)}，多半是預覽檔。不要重生；先放大（gflow image upscale <media_id> --scale 2k）"
              "再送審或當影片首幀。", file=sys.stderr)
    if variant and data.get("image_backend") == "krea":
        latest = {r["variant"]: r["model"] for r in data["rounds"]
                  if r["kind"] == "image" and r.get("template_version") == extra["template_version"]}
        others = sorted(name for name, used in latest.items() if used != "krea2-turbo")
        if others:
            print(f"[WARN] 整包要用同一個後端：變體 {', '.join(others)} 還是其他模型的圖，"
                  "請用 --backend krea 重生。", file=sys.stderr)
    return rnd


def generate_video(directory: Path, prompt: str, *, start_frame: str, model: str = "omni-1.2", seconds: int = 8,
                   aspect: str = "9:16", resolution: str = "360p", project: str = "") -> dict[str, Any]:
    data = manifest.load(directory)
    if data.get("pack"):  # 手寫 prompt 不等於公開模板，還會吃掉影片包的點數上限
        raise manifest.ManifestError("模板包的影片只能用 video --variant（prompt 由影片模板 + 填空產生）。")
    manifest.check_can_generate(data, "video", prompt, 1)
    start = directory / start_frame
    if not start.is_file():
        raise manifest.ManifestError(f"start frame 不存在：{start}")
    round_id = f"r{len(data['rounds']) + 1:02d}"
    target = directory / "media" / f"{round_id}_1.mp4"
    code = _run(build_video_argv(prompt, start_frame=start, model=model, seconds=seconds, aspect=aspect,
                                 resolution=resolution, target=target,
                                 project=project or os.getenv("GFLOW_PROJECT", "")))
    if code != 0 or not target.is_file():
        raise manifest.ManifestError(f"gflow 影片失敗（exit {code}）；未登記，不自動重試。")
    rnd = manifest.add_round(data, kind="video", prompt=prompt, model=model, aspect=aspect,
                             files=[f"media/{target.name}"], reference=start_frame)
    manifest.save(directory, data)
    return rnd


def generate_clip(directory: Path, variant: str, *, model: str = PACK_VIDEO_MODEL, seconds: int = 8,
                  resolution: str = "720p", project: str = "", import_file: str | None = None) -> dict[str, Any]:
    """模板包影片：過關的圖當起始畫面，prompt = 動作模板 + 填空（逐字，不加料）。

    import_file：使用者在 Flow 網頁用同一段 prompt 生好的 mp4（gflow 被擋時的路徑）；預算照算。"""
    from . import pack
    data = manifest.load(directory)
    plan = pack.check_can_generate_clip(data, variant, directory)
    start = directory / plan["start_frame"]
    if not start.is_file():
        raise manifest.ManifestError(f"起始圖不存在：{start}")
    round_id = f"r{len(data['rounds']) + 1:02d}"
    target = directory / "media" / f"{round_id}_1.mp4"
    argv = build_video_argv(plan["prompt"], start_frame=start, model=model, seconds=seconds, aspect=plan["aspect"],
                            resolution=resolution, target=target,
                            project=project or os.getenv("GFLOW_PROJECT", ""), guard=False)
    # 送出前就把這次嘗試記進預算：gflow 可能扣了點才失敗或逾時，上限不能只數成功的
    data["spent"]["videos"] += 1
    data["pack"].setdefault("clip_attempts", []).append(
        {"variant": variant, "prompt": plan["prompt"], "start_frame": plan["start_frame"]})
    manifest.save(directory, data)
    if import_file:
        src = Path(import_file)
        if not src.is_file() or src.suffix.lower() != ".mp4":
            raise manifest.ManifestError(f"--import-file 需要是存在的 mp4：{src}（已算一次嘗試）")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
        code = 0
    else:
        code = _run(argv)
    if code != 0 or not target.is_file():
        raise manifest.ManifestError(
            f"gflow 影片失敗（exit {code}）；沒有片段可登記，但已算一次嘗試。請用 gflow credits 確認有沒有扣點。")
    data["spent"]["videos"] -= 1  # add_round 會把這一支算回去
    rnd = manifest.add_round(
        data, kind="video", prompt=plan["prompt"], model=model, aspect=plan["aspect"],
        files=[f"media/{target.name}"], reference=plan["start_frame"],
        extra={"variant": variant, "template_version": pack.current_version(data)["id"],
               "motion_version": pack.current_motion(data)["id"]})
    manifest.save(directory, data)
    return rnd


if __name__ == "__main__":  # pragma: no cover
    print("請透過 scripts/daily_post.py 使用", file=sys.stderr)
