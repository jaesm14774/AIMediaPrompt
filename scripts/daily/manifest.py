"""每日貼文工作區的 manifest：prompt → 檔案 → 審核 → 發布收據的唯一事實來源。

一個貼文 = `Daily/<YYYY-MM-DD>-<slug>/post.json`。規則寫在這裡，腳本與 skill 共用：

* round：同一個 prompt 一次 gflow 呼叫出 N 張樣本（預設 2）。
* 一個 round 通過 = 每張樣本都沒有硬傷，且每個維度都達到 MINIMUMS（創意驚奇優先，
  工藝只要求「沒有破壞驚奇的瑕疵」）。同一 prompt 連出兩張都過關代表它穩定、可被讀者複製。
* 同一個 concept 最多 MAX_REVISIONS 個不同 prompt，用完就放棄 concept（不是繼續燒點數）。
* 發布的 prompt 必須逐字等於產生發布媒體的那個 round 的 prompt。
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DAILY_ROOT = PROJECT_ROOT / "Daily"

MAX_REVISIONS = 3
SAMPLES_PER_ROUND = 2
DEFAULT_BUDGET = {"max_images": 12, "max_videos": 1}

# 審核維度（0-10），rubric v4：AI 審核只是「篩掉明顯不行的」，真正的最後一關是使用者在 Discord 按下通過。
# 校準錨點：蛋黃日出 r02_1 被盲審打 wow 7.4，使用者看過後說「其實還不錯」，所以及格線設在這個水準之下一點，
# 而不是用 8.5 這種盲審永遠給不到的線把每日產出卡死。每一維都有各自的及格線，不看平均（平均會用工藝掩蓋沒有驚奇）。
#   wow          看到的人會不會說 oh my god（概念驚奇 + 第一眼衝擊）
#   want_to_try  看完會不會想拿同一個句型畫自己的題材（可套用、有餘味）
#   craft        結構、物理、構圖、光線有沒有破壞驚奇的瑕疵
#   prompt_fidelity 核心視覺承諾與 LOCK 有沒有兌現
MINIMUMS = {"wow": 7.0, "want_to_try": 7.5, "craft": 7.0, "prompt_fidelity": 7.0}
DIMENSIONS = tuple(MINIMUMS)
# 精緻度（rubric v11，使用者 2026-12-14：要像手繪同人圖那樣精緻，但「審核不能寫太難、一直狂退件」）。
#   finish  全尺寸看：構圖留白、配色收斂（主色 + 一個重點色）、筆觸/質感一致、邊緣乾淨、光有方向
# 這是「目標」不是「門檻」：低於 FINISH_TARGET 只會附上一句改進說明，照樣算過關、照樣送 Discord，
# 由使用者決定。它不進平均、不觸發退件，所以審核者不會為了精緻度一直退。
FINISH_TARGET = 8.0
SOFT_TARGETS = {"finish": FINISH_TARGET}
# 硬傷：出現任何一項直接 reject，不看分數。
HARD_FAILS = ("anatomy_or_count", "garbled_text", "watermark_or_logo", "off_prompt", "ip_or_real_person")


class ManifestError(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def slugify(text: str) -> str:
    slug = re.sub(r"[^\w一-鿿-]+", "-", text.strip(), flags=re.UNICODE).strip("-")
    return slug or "post"


def post_dir(slug_or_dir: str | Path) -> Path:
    path = Path(slug_or_dir)
    if path.is_dir():
        return path.resolve()
    candidate = DAILY_ROOT / str(slug_or_dir)
    if candidate.is_dir():
        return candidate.resolve()
    raise ManifestError(f"找不到貼文工作區：{slug_or_dir}")


def load(directory: Path) -> dict[str, Any]:
    return json.loads((directory / "post.json").read_text(encoding="utf-8"))


def save(directory: Path, data: dict[str, Any]) -> None:
    tmp = directory / "post.json.tmp"
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(directory / "post.json")
    from . import db
    db.record(directory)  # 同一份內容寫進 MySQL；失敗只警告，不影響已存好的檔案


def create(slug: str, title: str, *, date: str | None = None, root: Path | None = None) -> Path:
    day = date or datetime.now().strftime("%Y-%m-%d")
    directory = (root or DAILY_ROOT) / f"{day}-{slugify(slug)}"
    if (directory / "post.json").exists():
        raise ManifestError(f"已存在：{directory}")
    (directory / "media").mkdir(parents=True, exist_ok=True)
    save(directory, {
        "version": 1,
        "title": title,
        "created": _now(),
        "budget": dict(DEFAULT_BUDGET),
        "spent": {"images": 0, "videos": 0},
        "rounds": [],
        "master_prompt": "",
        "approved": [],
        "copy": {},
        "publish": [],
    })
    return directory


def distinct_prompts(data: dict[str, Any], kind: str = "image") -> list[str]:
    seen: list[str] = []
    for rnd in data["rounds"]:
        if rnd["kind"] == kind and rnd["prompt"] not in seen:
            seen.append(rnd["prompt"])
    return seen


def check_can_generate(data: dict[str, Any], kind: str, prompt: str, samples: int) -> None:
    """生成前的點數與修訂次數守門；違規就直接拒絕，不自動重試。"""
    spent_key, limit_key = ("images", "max_images") if kind == "image" else ("videos", "max_videos")
    if data["spent"][spent_key] + samples > data["budget"][limit_key]:
        raise ManifestError(
            f"{kind} 預算用盡：已用 {data['spent'][spent_key]} + 本次 {samples} > 上限 {data['budget'][limit_key]}"
        )
    prompts = distinct_prompts(data, kind)
    if prompt not in prompts and len(prompts) >= MAX_REVISIONS:
        raise ManifestError(f"同一 concept 已用掉 {MAX_REVISIONS} 個 prompt 版本且都未過關：請放棄這個 concept，換新題材。")
    if prompt in prompts and prompt_status(data, prompt, kind)["passed"]:
        raise ManifestError("這個 prompt 已經通過（樣本足夠且全數過關），不需要再生成。")


def prompt_samples(data: dict[str, Any], prompt: str, kind: str = "image") -> list[dict[str, Any]]:
    return [s for r in data["rounds"] if r["kind"] == kind and r["prompt"] == prompt for s in r["samples"]]


def prompt_status(data: dict[str, Any], prompt: str, kind: str = "image") -> dict[str, Any]:
    """穩定性以「同一個 prompt 的全部樣本」判定，跨 round 的補抽也算；樣本不足 SAMPLES_PER_ROUND 就不算過。"""
    samples = prompt_samples(data, prompt, kind)
    reviewed = [s for s in samples if s["review"]]
    need = SAMPLES_PER_ROUND if kind == "image" else 1
    passed = (len(samples) >= need and len(reviewed) == len(samples)
              and all(s["review"]["verdict"] == "pass" for s in samples))
    return {"samples": len(samples), "reviewed": len(reviewed), "need": need, "passed": passed}


def add_round(data: dict[str, Any], *, kind: str, prompt: str, model: str, aspect: str, files: list[str],
              reference: str | None = None, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    rnd = {
        "id": f"r{len(data['rounds']) + 1:02d}",
        "kind": kind,
        "prompt": prompt,
        "model": model,
        "aspect": aspect,
        "reference": reference,
        "created": _now(),
        "samples": [{"file": f, "review": None} for f in files],
        "passed": None,
    }
    rnd.update(extra or {})
    data["rounds"].append(rnd)
    data["spent"]["images" if kind == "image" else "videos"] += len(files)
    return rnd


def score_review(scores: dict[str, float], hard_fails: list[str]) -> dict[str, Any]:
    """純函式：由分數與硬傷算出 verdict。"""
    unknown = set(hard_fails) - set(HARD_FAILS)
    if unknown:
        raise ManifestError(f"未知的硬傷代碼：{sorted(unknown)}；可用：{HARD_FAILS}")
    missing = [d for d in DIMENSIONS if d not in scores]
    if missing:
        raise ManifestError(f"缺少評分維度：{missing}")
    for name, value in scores.items():
        if not 0 <= float(value) <= 10:
            raise ManifestError(f"分數需在 0-10：{name}={value}")
    mean = round(sum(float(scores[d]) for d in DIMENSIONS) / len(DIMENSIONS), 2)
    reasons = list(hard_fails)
    for d, minimum in MINIMUMS.items():
        if float(scores[d]) < minimum:
            reasons.append(f"{d} {scores[d]} < {minimum}")
    # 軟目標（finish）只產生提醒，不影響 verdict；舊紀錄沒有 finish 也照常運作
    below_target = [f"{d} {scores[d]} < {target}" for d, target in SOFT_TARGETS.items()
                    if d in scores and float(scores[d]) < target]
    return {"scores": scores, "hard_fails": hard_fails, "mean": mean, "verdict": "reject" if reasons else "pass",
            "reasons": reasons, "below_target": below_target}


def validate_fixes(fixes: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """審核建議必須能直接落地：每條都要有 target（template 或 fill:<名稱>）、要改的原句 replace、改成什麼 with。"""
    clean = []
    for fix in fixes or []:
        target = str(fix.get("target", ""))
        if not (target == "template" or target.startswith("fill:")):
            raise ManifestError(f"fix.target 需為 template 或 fill:<名稱>：{target!r}")
        if not str(fix.get("with", "")).strip():
            raise ManifestError("fix 缺少 with（要改成什麼）；沒有可執行的改法就不算建議。")
        clean.append({"target": target, "replace": str(fix.get("replace", "")), "with": str(fix["with"])})
    return clean


def record_review(data: dict[str, Any], round_id: str, sample_index: int, scores: dict[str, float],
                  hard_fails: list[str], notes: str = "", reviewer: str = "",
                  fixes: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    rnd = next((r for r in data["rounds"] if r["id"] == round_id), None)
    if rnd is None:
        raise ManifestError(f"沒有這個 round：{round_id}")
    if not 1 <= sample_index <= len(rnd["samples"]):
        raise ManifestError(f"sample 需在 1-{len(rnd['samples'])}")
    review = score_review(scores, hard_fails)
    review.update({"notes": notes, "reviewer": reviewer, "at": _now(), "fixes": validate_fixes(fixes)})
    if review["below_target"]:  # 過關但沒到精緻度目標：留一句「還差在哪」給 Discord，不退件
        review["quality_note"] = notes.strip()[:160] or "；".join(review["below_target"])
    if review["verdict"] == "reject" and not review["fixes"]:
        raise ManifestError("退回的樣本必須附至少一條可執行的 fix（原句→新句）；否則優化沒有方向。")
    rnd["samples"][sample_index - 1]["review"] = review
    reviews = [s["review"] for s in rnd["samples"]]
    if all(reviews):
        rnd["passed"] = all(r["verdict"] == "pass" for r in reviews)
    return review


def approve_round(data: dict[str, Any], round_id: str) -> list[str]:
    """核准該 round 的 prompt：同一 prompt 的全部樣本（含補抽）都要過關，且至少 2 個樣本。
    回傳可發布的檔案（依平均分由高到低）。"""
    rnd = next((r for r in data["rounds"] if r["id"] == round_id), None)
    if rnd is None:
        raise ManifestError(f"沒有這個 round：{round_id}")
    status = prompt_status(data, rnd["prompt"], rnd["kind"])
    if not status["passed"]:
        raise ManifestError(
            f"{round_id} 的 prompt 尚未通過：樣本 {status['samples']}/{status['need']}、已審 {status['reviewed']}、"
            "且每個樣本都要過關。樣本不足請用同一個 prompt 補抽，不要換 prompt 挑最好看的。")
    ranked = sorted(prompt_samples(data, rnd["prompt"], rnd["kind"]), key=lambda s: s["review"]["mean"], reverse=True)
    data["master_prompt"] = rnd["prompt"]
    data["approved"] = [s["file"] for s in ranked]
    data["approved_round"] = round_id
    return data["approved"]


def assert_publishable(data: dict[str, Any]) -> None:
    """發布前的不變量：媒體、prompt、審核三者一致。"""
    if data.get("pack"):
        from . import pack
        pack.assert_publishable(data)
        return
    if not data.get("approved") or not data.get("approved_round"):
        raise ManifestError("尚未核准任何 round。")
    rnd = next((r for r in data["rounds"] if r["id"] == data["approved_round"]), None)
    if rnd is None:
        raise ManifestError("核准的 round 不存在。")
    if rnd["prompt"] != data["master_prompt"]:
        raise ManifestError("master_prompt 與產生媒體的 prompt 不一致：禁止發布。")
    if not prompt_status(data, data["master_prompt"], rnd["kind"])["passed"]:
        raise ManifestError("master_prompt 的樣本未全數通過或不足 2 個：禁止發布。")
    produced = {s["file"] for s in prompt_samples(data, data["master_prompt"], rnd["kind"])}
    for f in data["approved"]:
        if f not in produced:
            raise ManifestError(f"{f} 不是 master_prompt 的產物。")
