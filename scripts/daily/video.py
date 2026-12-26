"""影片包的本機後製：把過審片段接成一支發布用 mp4、抽影格給審核者看。只用 ffmpeg，不花點數。

接片刻意只做硬切：不加字幕、片尾卡或轉場文字（畫面要不靠語言就看得懂）。可以加配樂（--music），混在原音效下面。
輸出壓到 Discord 附得上的大小，這樣「送審看到的檔案」就是「發布出去的檔案」。
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from . import manifest, pack

MAX_VIDEO_BYTES = 9_500_000  # Discord 一般機器人附件上限約 10MB
MAX_LONG_SIDE = 1280
AUDIO_BITRATE = 96_000
FRAMES_PER_CLIP = 6
FINAL = "media/final.mp4"
CLIP_VOLUME = 1.4   # 有配樂時：原音效拉高、配樂壓低，動作聲才不會被蓋掉（2026-12-26 使用者收下的混音比例）
MUSIC_VOLUME = 0.55
_PCM = "aresample=48000,aformat=channel_layouts=stereo"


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


def _fit(source: str, seconds: float, volume: float = 1.0) -> str:
    """音訊補滿或截到剛好 seconds 秒，接片後聲音才不會愈接愈偏。"""
    return f"{source}{_PCM},volume={volume},apad,atrim=duration={seconds:.3f},asetpts=PTS-STARTPTS"


def _mix(a: str, b: str, out: str) -> str:
    return f"[{a}][{b}]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.9[{out}]"


def concat(sources: list[Path], target: Path, *, max_bytes: int = MAX_VIDEO_BYTES,
           music: list[Path] | None = None) -> None:
    """硬切接片。尺寸以第一支為準（長邊 ≤ MAX_LONG_SIDE）。
    沒配樂：全部片段都有聲音才保留聲音。有配樂：1 個檔鋪滿整支，或每段各 1 個；沒聲音的片段就只有配樂。"""
    music = list(music or [])
    if music and len(music) not in {1, len(sources)}:
        raise manifest.ManifestError(f"配樂要給 1 個（鋪滿整支）或 {len(sources)} 個（每段各 1 個），現在是 {len(music)} 個。")
    missing = [str(m) for m in music if not m.is_file()]
    if missing:
        raise manifest.ManifestError(f"找不到配樂檔：{missing}")
    infos = [probe(p) for p in sources]
    width, height = infos[0]["width"], infos[0]["height"]
    scale = min(1.0, MAX_LONG_SIDE / max(width, height))
    width, height = int(width * scale) // 2 * 2, int(height * scale) // 2 * 2
    audio = bool(music) or all(i["audio"] for i in infos)
    duration = sum(i["duration"] for i in infos)
    video_bitrate = min(5_000_000, int(max_bytes * 8 * 0.92 / duration) - (AUDIO_BITRATE if audio else 0))
    per_clip = len(music) == len(sources)  # 1 支片 + 1 個配樂時兩種算法結果相同

    argv = ["ffmpeg", "-y", "-v", "error"]
    for source in [*sources, *music]:
        argv += ["-i", str(source)]
    chains, labels = [], ""
    for i, info in enumerate(infos):
        chains.append(f"[{i}:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
                      f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=24[v{i}]")
        labels += f"[v{i}]"
        if not audio:
            continue
        if not music:
            chains.append(f"[{i}:a]{_PCM}[a{i}]")
        else:
            seconds = info["duration"]
            clip = _fit(f"[{i}:a]", seconds, CLIP_VOLUME) if info["audio"] else _fit("anullsrc,", seconds)
            if per_clip:
                chains += [f"{clip}[c{i}]", f"{_fit(f'[{len(sources) + i}:a]', seconds, MUSIC_VOLUME)}[m{i}]",
                           _mix(f"c{i}", f"m{i}", f"a{i}")]
            else:
                chains.append(f"{clip}[a{i}]")
        labels += f"[a{i}]"
    whole = bool(music) and not per_clip
    out_audio = "[clips]" if whole else "[a]"
    chains.append(f"{labels}concat=n={len(sources)}:v=1:a={1 if audio else 0}[v]" + (out_audio if audio else ""))
    if whole:
        chains += [f"{_fit(f'[{len(sources)}:a]', duration, MUSIC_VOLUME)}[music]", _mix("clips", "music", "a")]
    argv += ["-filter_complex", ";".join(chains), "-map", "[v]", "-c:v", "libx264", "-pix_fmt", "yuv420p",
             "-b:v", str(video_bitrate), "-maxrate", str(video_bitrate), "-bufsize", str(video_bitrate * 2),
             "-movflags", "+faststart"]
    if audio:
        argv += ["-map", "[a]", "-c:a", "aac", "-b:a", str(AUDIO_BITRATE)]
    target.parent.mkdir(parents=True, exist_ok=True)
    _run(argv + [str(target)])
    if target.stat().st_size > max_bytes:
        raise manifest.ManifestError(f"接出來的 mp4 有 {target.stat().st_size} bytes，超過 {max_bytes}：請用較短的片段。")


def compile_post(directory: Path, *, music: list[Path] | None = None) -> dict[str, Any]:
    """用目前核准的片段接出 media/final.mp4，並把指紋記進 post.json。配樂會複製進 media/，工作區自己就能重接。"""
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
        concat([directory / f for f in files], staging, music=music)  # 超過大小上限就不動舊檔
        staging.replace(directory / FINAL)
    finally:
        staging.unlink(missing_ok=True)
    data["video"] = {"file": FINAL, "clips": files, "sha256": sha256_of(directory / FINAL)}
    kept = []
    for i, source in enumerate(music or [], 1):
        target = directory / "media" / f"music_{i}{source.suffix.lower()}"
        if source.resolve() != target.resolve():
            shutil.copyfile(source, target)
        kept.append(f"media/{target.name}")
    if kept:
        data["video"]["music"] = kept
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
