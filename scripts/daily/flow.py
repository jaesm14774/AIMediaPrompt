"""gflow-cli 包裝：只做「守門 + 呼叫 + 登記」，不替人重試（重試要花點數，由審核決定）。

規則承襲 Antigravity / mediaoverload 的實戰：
* 圖片預設 nano3（Nano Banana 3）；nano-pro 只在明確指定時使用。
* 影片帶 --max-credits（veo-lite 每支約 10 點；omni 約每秒 1 點）；2026-12-05 已退場的模型直接拒絕。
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

IMAGE_MODELS = {"nano2", "nano21", "nano2.1", "nano-2.1", "nano-pro", "nano2-lite", "nano3", "nano-3",
                "image4", "imagen4"}  # nano3 需 gflow-cli >= 0.116.0
VIDEO_MODELS = {"omni-1.2", "omni-1.2-flash", "veo-lite", "veo-lite-lp"}
RETIRED_VIDEO_MODELS = {"omni-flash", "veo-fast", "veo-quality"}  # 2026-12-05 退場
IMAGE_ASPECTS = {"9:16", "16:9", "1:1", "4:3", "3:4"}
VIDEO_ASPECTS = {"9:16", "16:9"}
DEFAULT_ASPECT = "3:4"  # 最接近 FB/X 動態牆最吃版面的直式構圖
PACK_VIDEO_MODEL = "veo-lite"
VEO_CREDITS = 10  # gflow 文件：veo-lite 一支報價 10 點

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


def credits_for(seconds: int) -> int:
    return seconds if seconds <= 10 else 10 + 2 * (seconds - 10)


def build_image_argv(prompt: str, *, model: str, aspect: str, count: int, out_dir: Path,
                     reference: Path | None, project: str) -> list[str]:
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
            "--max-credits", str(VEO_CREDITS if veo else credits_for(seconds)), "--out-file", str(target)]
    if not veo:  # 秒數與解析度只有 omni 有；veo 帶了會在送出前被 gflow 擋下（2026-12-10 實測）
        argv += ["--duration", str(seconds), "--resolution", resolution]
    if project:
        argv += ["--project", project]
    return argv


def _run(argv: list[str]) -> int:
    print("$ " + " ".join(f'"{a}"' if " " in a else a for a in argv), flush=True)
    return subprocess.run(argv, env=gflow_env()).returncode


def generate_image(directory: Path, prompt: str, *, model: str = "nano3", aspect: str = DEFAULT_ASPECT,
                   count: int = manifest.SAMPLES_PER_ROUND, reference: str | None = None,
                   project: str = "", backend: str = "gflow", variant: str | None = None) -> dict[str, Any]:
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
    round_id = f"r{len(data['rounds']) + 1:02d}"
    tmp = directory / "media" / f"_{round_id}"
    tmp.mkdir(parents=True, exist_ok=True)
    if backend == "krea":
        if ref_path:
            raise manifest.ManifestError("Krea 後端目前只支援文字生圖（不支援 --ref）。")
        from . import krea
        model = "krea2-turbo"
        krea.generate(prompt, aspect=aspect, count=count, out_dir=tmp)
        code = 0
    elif backend == "gflow":
        code = _run(build_image_argv(prompt, model=model, aspect=aspect, count=count, out_dir=tmp,
                                     reference=ref_path, project=project or os.getenv("GFLOW_PROJECT", "")))
    else:
        raise manifest.ManifestError(f"未知後端：{backend}")
    produced = sorted(p for p in tmp.iterdir() if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"})
    if code != 0 and not produced:
        shutil.rmtree(tmp, ignore_errors=True)
        raise manifest.ManifestError(f"gflow 失敗（exit {code}），未扣預算、未登記；是否重試由你決定。")
    files: list[str] = []
    for i, src in enumerate(produced, 1):
        dest = directory / "media" / f"{round_id}_{i}{src.suffix.lower()}"
        src.replace(dest)
        files.append(f"media/{dest.name}")
    shutil.rmtree(tmp, ignore_errors=True)
    if len(files) < count:
        print(f"[WARN] gflow 只回傳 {len(files)}/{count} 張；只登記實際收到的。"
              "穩定性要求同一 prompt 至少 2 個樣本，請用同一個 prompt 補抽。", file=sys.stderr)
    rnd = manifest.add_round(data, kind="image", prompt=prompt, model=model, aspect=aspect, files=files,
                             reference=reference, extra=extra)
    manifest.save(directory, data)
    return rnd


def generate_extra(prompt: str, *, model: str, aspect: str, out_dir: Path, reference: Path | None = None) -> Path:
    """同一個 prompt 再抽一張（社團新圖用）：不登記 round、不扣預算、不審核。seed 由後端隨機，所以每次都不同。

    後端跟原圖同一個：krea2-turbo 走本機 Krea，其餘走 gflow 同一個模型。失敗就丟錯，由呼叫端退回原圖。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    if model == "krea2-turbo":
        if reference:
            raise manifest.ManifestError("Krea 後端不支援參考圖。")
        from . import krea
        krea.generate(prompt, aspect=aspect, count=1, out_dir=out_dir)
        code = 0
    else:
        code = _run(build_image_argv(prompt, model=model, aspect=aspect, count=1, out_dir=out_dir,
                                     reference=reference, project=os.getenv("GFLOW_PROJECT", "")))
    produced = sorted(p for p in out_dir.iterdir() if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"})
    if not produced:
        raise manifest.ManifestError(f"{model} 沒有產出圖片（exit {code}）")
    return produced[0]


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
                  resolution: str = "720p", project: str = "") -> dict[str, Any]:
    """模板包影片：過關的圖當起始畫面，prompt = 動作模板 + 填空（逐字，不加料）。"""
    from . import pack
    data = manifest.load(directory)
    plan = pack.check_can_generate_clip(data, variant)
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
