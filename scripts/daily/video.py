"""影片包的本機後製：把過審片段接成一支發布用 mp4、抽影格給審核者看。只用 ffmpeg，不花點數。

接片刻意只做硬切：不加字幕、片尾卡或轉場文字（畫面要不靠語言就看得懂）。
輸出壓到 Discord 附得上的大小，這樣「送審看到的檔案」就是「發布出去的檔案」。
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

from . import manifest, pack

MAX_VIDEO_BYTES = 9_500_000  # Discord 一般機器人附件上限約 10MB
MAX_LONG_SIDE = 1280
AUDIO_BITRATE = 96_000
FRAMES_PER_CLIP = 6
FINAL = "media/final.mp4"


def _run(argv: list[str]) -> str:
    try:
        done = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except FileNotFoundError as exc:
        raise manifest.ManifestError(f"找不到 {argv[0]}：影片包需要 ffmpeg 與 ffprobe 在 PATH 上。") from exc
    if done.returncode != 0:
        raise manifest.ManifestError(f"{argv[0]} 失敗：{done.stderr.strip()[-600:]}")
    return done.stdout


def probe(path: Path) -> dict[str, Any]:
    info = json.loads(_run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams",
                            str(path)]))
    video = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    if video is None:
        raise manifest.ManifestError(f"{path.name} 沒有影像軌")
    return {"width": int(video["width"]), "height": int(video["height"]),
            "duration": float(info["format"]["duration"]),
            "audio": any(s["codec_type"] == "audio" for s in info["streams"])}


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def concat(sources: list[Path], target: Path, *, max_bytes: int = MAX_VIDEO_BYTES) -> None:
    """硬切接片。尺寸以第一支為準（長邊 ≤ MAX_LONG_SIDE）；全部都有聲音才保留聲音。"""
    infos = [probe(p) for p in sources]
    width, height = infos[0]["width"], infos[0]["height"]
    scale = min(1.0, MAX_LONG_SIDE / max(width, height))
    width, height = int(width * scale) // 2 * 2, int(height * scale) // 2 * 2
    audio = all(i["audio"] for i in infos)
    duration = sum(i["duration"] for i in infos)
    video_bitrate = min(5_000_000, int(max_bytes * 8 * 0.92 / duration) - (AUDIO_BITRATE if audio else 0))

    argv = ["ffmpeg", "-y", "-v", "error"]
    for source in sources:
        argv += ["-i", str(source)]
    chains, labels = [], ""
    for i in range(len(sources)):
        chains.append(f"[{i}:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
                      f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=24[v{i}]")
        labels += f"[v{i}]"
        if audio:
            chains.append(f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo[a{i}]")
            labels += f"[a{i}]"
    chains.append(f"{labels}concat=n={len(sources)}:v=1:a={1 if audio else 0}[v]" + ("[a]" if audio else ""))
    argv += ["-filter_complex", ";".join(chains), "-map", "[v]", "-c:v", "libx264", "-pix_fmt", "yuv420p",
             "-b:v", str(video_bitrate), "-maxrate", str(video_bitrate), "-bufsize", str(video_bitrate * 2),
             "-movflags", "+faststart"]
    if audio:
        argv += ["-map", "[a]", "-c:a", "aac", "-b:a", str(AUDIO_BITRATE)]
    target.parent.mkdir(parents=True, exist_ok=True)
    _run(argv + [str(target)])
    if target.stat().st_size > max_bytes:
        raise manifest.ManifestError(f"接出來的 mp4 有 {target.stat().st_size} bytes，超過 {max_bytes}：請用較短的片段。")


def compile_post(directory: Path) -> dict[str, Any]:
    """用目前核准的片段接出 media/final.mp4，並把指紋記進 post.json。"""
    data = manifest.load(directory)
    clips = data.get("approved_clips") or []
    if not clips or [c["variant"] for c in clips] != data.get("approved_variants"):
        raise manifest.ManifestError("尚未核准影片（approve --video）。")
    if (data.get("review") or {}).get("status") in {"pending", "publishing"} or data.get("publish"):
        raise manifest.ManifestError("這則貼文已送審或已發布：不能覆蓋 final.mp4。")
    for clip in clips:
        current = pack.clip_status(data, clip["variant"])
        if not current["passed"] or current["best"]["file"] != clip["file"]:
            raise manifest.ManifestError(f"{clip['variant']} 的核准影片已不是目前模板下的過關樣本：請重新 approve --video。")
    files = [c["file"] for c in clips]
    staging = directory / "media" / "final.tmp.mp4"
    try:
        concat([directory / f for f in files], staging)  # 超過大小上限就不動舊檔
        staging.replace(directory / FINAL)
    finally:
        staging.unlink(missing_ok=True)
    data["video"] = {"file": FINAL, "clips": files, "sha256": sha256_of(directory / FINAL)}
    manifest.save(directory, data)
    return data["video"]


def extract_frames(source: Path, out_dir: Path, *, count: int = FRAMES_PER_CLIP) -> list[str]:
    """均勻抽影格（含第一格與最後一格，審核者才看得出是不是原地循環）；檔名不透露題材。"""
    duration = probe(source)["duration"]
    out_dir.mkdir(parents=True, exist_ok=True)
    last = max(0.0, duration - 0.15)
    frames = []
    for i in range(count):
        target = out_dir / f"{i + 1}.jpg"
        _run(["ffmpeg", "-y", "-v", "error", "-ss", f"{last * i / (count - 1):.3f}", "-i", str(source),
              "-frames:v", "1", "-vf", "scale='min(480,iw)':-2", "-q:v", "3", str(target)])  # 手機大小：審核不放大找碴
        frames.append(str(target))
    return frames


def round_frames(directory: Path, round_id: str, out_dir: Path) -> list[str]:
    data = manifest.load(directory)
    rnd = next((r for r in data["rounds"] if r["id"] == round_id and r["kind"] == "video"), None)
    if rnd is None:
        raise manifest.ManifestError(f"沒有這個影片 round：{round_id}")
    return extract_frames(directory / rnd["samples"][0]["file"], out_dir)
