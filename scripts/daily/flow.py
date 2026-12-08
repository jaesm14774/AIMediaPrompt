"""gflow-cli 包裝：只做「守門 + 呼叫 + 登記」，不替人重試（重試要花點數，由審核決定）。

規則承襲 Antigravity / mediaoverload 的實戰：
* 圖片預設 nano2（Nano Banana 2.1）；nano-pro 只在明確指定時使用。
* 影片用 omni-1.2 並帶 --max-credits；2026-12-05 已退場的模型直接拒絕。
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

IMAGE_MODELS = {"nano2", "nano21", "nano2.1", "nano-2.1", "nano-pro", "nano2-lite", "image4", "imagen4"}
VIDEO_MODELS = {"omni-1.2", "omni-1.2-flash", "veo-lite", "veo-lite-lp"}
RETIRED_VIDEO_MODELS = {"omni-flash", "veo-fast", "veo-quality"}  # 2026-12-05 退場
IMAGE_ASPECTS = {"9:16", "16:9", "1:1", "4:3", "3:4"}
VIDEO_ASPECTS = {"9:16", "16:9"}
DEFAULT_ASPECT = "3:4"  # 最接近 FB/X 動態牆最吃版面的直式構圖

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
                     resolution: str, target: Path, project: str) -> list[str]:
    if model in RETIRED_VIDEO_MODELS:
        raise manifest.ManifestError(f"{model} 已於 2026-12-05 退場，請改用 omni-1.2")
    if model not in VIDEO_MODELS:
        raise manifest.ManifestError(f"不支援的影片模型：{model}")
    if aspect not in VIDEO_ASPECTS:
        raise manifest.ManifestError(f"影片比例只支援 {sorted(VIDEO_ASPECTS)}")
    argv = ["gflow", "video", "i2v", "--initial-frame", str(start_frame),
            " ".join(prompt.split()) + GUARD_SUFFIX, "--model", model, "--duration", str(seconds),
            "--resolution", resolution, "--aspect", aspect, "--count", "1",
            "--max-credits", str(credits_for(seconds)), "--out-file", str(target)]
    if project:
        argv += ["--project", project]
    return argv


def _run(argv: list[str]) -> int:
    print("$ " + " ".join(f'"{a}"' if " " in a else a for a in argv), flush=True)
    return subprocess.run(argv, env=gflow_env()).returncode


def generate_image(directory: Path, prompt: str, *, model: str = "nano2", aspect: str = DEFAULT_ASPECT,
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


def generate_video(directory: Path, prompt: str, *, start_frame: str, model: str = "omni-1.2", seconds: int = 8,
                   aspect: str = "9:16", resolution: str = "360p", project: str = "") -> dict[str, Any]:
    data = manifest.load(directory)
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


if __name__ == "__main__":  # pragma: no cover
    print("請透過 scripts/daily_post.py 使用", file=sys.stderr)
