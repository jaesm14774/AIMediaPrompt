"""模板包（template pack）：一個模板 + 至少 4 個填空，產出 4 張「同一公式、不同題材」的圖。

這是 AI Media Prompt 的核心商品形式：讀者拿走的是「公式」，不是單張圖。所以：

* 每個變體的 prompt 一律由 `render(template, fill)` 機械產生，不手寫。貼文宣稱
  「複製模板、換掉 <空格>」就必須是真的；每張圖用的就是你貼出來的那個模板。
* 優化有兩條路：改模板（全部變體重生）或改單一填空（只重生該變體，每個填空最多 MAX_FILL_EDITS 次）。
  審核者的建議必須指明 target（template / fill:<名稱>）與原句→新句，才能直接落地。
* 模板最多 MAX_TEMPLATE_VERSIONS 版；用完就停下回報使用者。
* 包通過 = 目前模板版本下，每個變體至少有一張樣本全過（沒有硬傷、四維都達標）。
* 每個變體生 1 張、AI 最多審一次；沒過才依建議多生 1 張，這一張不再經 AI，用 human_pick 選出、
  標明「還差在哪」送 Discord 由使用者決定。審核不會因為精緻度一直退件、一直重抽。
  「換 4 次填空公式仍成立」本身就是穩定性證明，所以每個變體只需 1 張，不必像單 prompt 要求 2 張。
* 影片包（選配，pack-init --video）= 剛好 2 組填空：2 張首幀先經使用者在 Discord 接受，再加一個
  「影片動作模板」，用首幀當起始畫面（image-to-video）生 2 支片；全程不做 AI 審核。
  prompt 一樣由模板 + 填空機械產生、公開在貼文裡，不偷加任何字。影片模板可以多帶「影片專屬空格」
  （例如 <action>），每個變體各填一組；**每一組填空各生一支**，都有片段才能接成發布用的 mp4，再送 Discord 終審。
  做不出來就 drop_motion 退回圖片包。
"""
from __future__ import annotations

import re
from pathlib import Path
from datetime import datetime, timezone
from typing import Any

from . import manifest

SLOT_RE = re.compile(r"<([a-z][a-z0-9_]{0,30})>")
MIN_VARIANTS = 4  # 圖片包：4 組不同範例填空，每組 1 張圖
VIDEO_VARIANTS = 2  # 影片包（使用者 2026-12-20）：2 組填空 = 2 張首幀 → Discord 驗證 → 2 支片 → Discord 終審
MAX_TEMPLATE_VERSIONS = 3
MAX_FILL_EDITS = 2
# 生圖上限（使用者 2026-12-20：人看得一定比 AI 準；AI 頂多審一次、多生一次，不允許第二次，否則就是無限跳針）。
# 每個變體：
#   第 1 批：PACK_CANDIDATES 張（圖片包 = 4 組各 1 張；影片包 = 2 組各 1 張首幀）。圖片包由 AI 審核一次（影片包不做 AI 審核）。
#   第 2 批（最多一次）：AI 審核沒過、依它的 fix 改了再生 REFINE_CANDIDATES 張；這一批不再經 AI，直接交給人（pack-pick）。
#   批數跨模板版本一起算（pack-version 不會重置，否則 v1→v2→v3 會繞過上限）。
#   人在 Discord 退回首幀並附原因，才多給一批（見 batch_allowance）：那是人的決定，不是 AI 迴圈。
PACK_CANDIDATES = 1
REFINE_CANDIDATES = 1
MAX_BATCHES_PER_VARIANT = 2
PACK_IMAGE_BUDGET = 12  # 生圖免費（Flow 與 Krea），但 Flow 同一個 project 約 7–9 張就會 403，上限要小
VIDEO_PACK_IMAGE_BUDGET = 8
MAX_MOTION_ONLY_SLOTS = 2  # 影片專屬空格上限（影片模板總空格仍受 MAX_SLOTS 限制）
MAX_MOTION_VERSIONS = 3
MAX_TRIES_PER_CLIP = 2  # 影片花 Flow 點數：同一起始圖 + 同一 prompt 最多抽兩次
VIDEO_RETRIES = 2  # 一包預算 = 每組填空各一支 + 這個重抽緩衝（veo-lite 一支約 10 點）
VIDEO_ASPECTS = ("9:16", "16:9")


def slots_of(template: str) -> list[str]:
    seen: list[str] = []
    for name in SLOT_RE.findall(template):
        if name not in seen:
            seen.append(name)
    return seen


def render(template: str, values: dict[str, str]) -> str:
    """把填空代進模板；缺填、多填、填空裡又出現 <slot> 都直接報錯。"""
    slots = slots_of(template)
    missing = [s for s in slots if s not in values]
    extra = [k for k in values if k not in slots]
    if missing or extra:
        raise manifest.ManifestError(f"填空與模板不符：缺少 {missing}、多出 {extra}")
    for key, value in values.items():
        if not str(value).strip():
            raise manifest.ManifestError(f"填空 {key} 是空的")
        if SLOT_RE.search(str(value)):
            raise manifest.ManifestError(f"填空 {key} 裡不能再有 <空格>")
    return SLOT_RE.sub(lambda m: str(values[m.group(1)]).strip(), template).strip()


def _pack(data: dict[str, Any]) -> dict[str, Any]:
    if not data.get("pack"):
        raise manifest.ManifestError("這個工作區沒有模板包：請先 pack-init。")
    return data["pack"]


def current_version(data: dict[str, Any]) -> dict[str, Any]:
    return _pack(data)["versions"][-1]


def fill_of(data: dict[str, Any], name: str) -> dict[str, Any]:
    fill = next((f for f in _pack(data)["fills"] if f["name"] == name), None)
    if fill is None:
        raise manifest.ManifestError(f"沒有這個變體：{name}；可用 {[f['name'] for f in _pack(data)['fills']]}")
    return fill


def variant_prompt(data: dict[str, Any], name: str) -> str:
    return render(current_version(data)["template"], fill_of(data, name)["values"])


MAX_SLOTS = 3          # 使用者要「簡單快速復用」：空格越少越好
MAX_FILL_CHARS = 32    # 每格填空只能是一個詞或一小句（約 1–5 個英文字），創意要寫在模板裡


def check_simple_fills(template: str, fills: list[dict[str, Any]]) -> None:
    """新建模板包時強制「輕鬆填」：空格 ≤ MAX_SLOTS，每格填空 ≤ MAX_FILL_CHARS。
    第 6 次被退回的原因就是 6 格 × 40–60 字長句，新手無法無痛填。既有舊包不受影響（只在 init 檢查）。"""
    slots = slots_of(template)
    if len(slots) > MAX_SLOTS:
        raise manifest.ManifestError(
            f"空格太多（{len(slots)} 個 > {MAX_SLOTS}）：使用者要的是只填 1–2 個短詞就能復用。"
            "把創意與畫面機關寫死在模板裡，只留『主體』與『地點／材質』這類可換的詞。")
    for fill in fills:
        check_fill_length(fill["name"], fill["values"])


def check_fill_length(name: str, values: dict[str, str]) -> None:
    """init、改填空、換題材都要過同一道長度限制；只檢查這次帶進來的值，舊包原有的長句不受影響。"""
    for key, value in values.items():
        if len(str(value).strip()) > MAX_FILL_CHARS:
            raise manifest.ManifestError(
                f"填空 {name}.{key} 太長（{len(str(value).strip())} 字 > {MAX_FILL_CHARS}）："
                "每格只能是一個詞或一小句；長句裡的設定請搬進模板。")


# 模板特色卡（使用者 2026-12-13）：好模板不是「產生某某場景」，而是一套換題材也認得出來的畫面設計。
# 每一項都要寫死在模板裡（逐字出現），讀者照模板換填空，成品仍帶著同一套畫風、配色、光線與構圖。
SIGNATURE_KEYS = ("series", "medium", "palette", "light", "framing", "anchor")
SIGNATURE_IN_TEMPLATE = ("medium", "palette", "light", "framing", "anchor")  # series 是系列名，不必進 prompt
MAX_SIGNATURE_CHARS = 120
GENERIC_MEDIUMS = {
    "photo", "a photo", "funny photo", "funny bright photo", "bright photo", "realistic photo",
    "photorealistic", "photorealistic photo", "illustration", "an illustration", "image", "picture",
    "art", "digital art", "3d render", "render", "cartoon", "anime",
}
# 畫材要寫出「看得見的表面」：筆觸、紙紋、顆粒、材質、線條或邊緣處理（2026-12-14）。
# 只寫風格標籤（"3D animated comedy movie still"、"flash snapshot"）模型會給平均值的成品，
# 所以至少要有一個下列字根；這是寫模板時的檢查，不是審圖，不會造成重抽。
SURFACE_CUES = (
    "stroke", "brush", "grain", "paper", "textur", "ink", "pencil", "crayon", "pastel", "charcoal",
    "watercolor", "watercolour", "gouache", "oil", "impasto", "craquelure", "halftone", "riso", "screen-print",
    "screenprint", "linocut", "woodcut", "etching", "engraving", "clay", "plasticine", "felt", "wool", "knit",
    "fabric", "porcelain", "ceramic", "glaz", "lacquer", "enamel", "resin", "vinyl", "plush", "fur",
    "subsurface", "matte", "gloss", "satin", "metallic", "chrome", "wood", "paint", "wash", "line",
    "outline", "cel", "edge", "dots", "speckl", "fiber", "fibre", "canvas", "stipple", "hatch",
)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def check_signature(template: str, signature: Any) -> dict[str, str]:
    """新模板必須附特色卡：系列名 + 畫材 + 配色 + 光線 + 構圖 + 錨點，後五項逐字寫在模板裡。
    只檢查「有沒有寫、寫得夠不夠具體」，好不好看仍由審核與使用者決定。"""
    if not isinstance(signature, dict):
        raise manifest.ManifestError("特色卡必須是 JSON 物件：" + "、".join(SIGNATURE_KEYS))
    missing = [k for k in SIGNATURE_KEYS if not str(signature.get(k) or "").strip()]
    if missing:
        raise manifest.ManifestError(
            f"特色卡缺 {missing}：每個模板都要決定系列名、畫材、配色、光線、構圖與錨點，"
            "不然換填後就只剩「某某場景」，沒有特色。")
    clean = {k: re.sub(r"\s+", " ", str(signature[k])).strip() for k in SIGNATURE_KEYS}
    for key, value in clean.items():
        if len(value) > MAX_SIGNATURE_CHARS:
            raise manifest.ManifestError(f"特色卡 {key} 太長（{len(value)} 字 > {MAX_SIGNATURE_CHARS}）：寫一句關鍵描述就好。")
        if SLOT_RE.search(value):
            raise manifest.ManifestError(f"特色卡 {key} 不可含空格 <…>：特色要寫死，不給讀者換。")
    medium = _norm(clean["medium"])
    if medium in GENERIC_MEDIUMS or len(clean["medium"].split()) < 3 or not any(c in medium for c in SURFACE_CUES):
        raise manifest.ManifestError(
            f"畫材「{clean['medium']}」太空泛：要寫出具體媒材與 1–2 個看得見的表面特徵（筆觸、紙紋、顆粒、材質、線條），"
            "例如 'glazed cobalt-blue porcelain with hairline cracks'、'layered torn cream paper with soft shadows'、"
            "'3D animated movie still with soft subsurface clay-like skin and plush fur'。")
    body = _norm(template)
    absent = [k for k in SIGNATURE_IN_TEMPLATE if _norm(clean[k]) not in body]
    if absent:
        raise manifest.ManifestError(
            f"特色卡的 {absent} 沒有逐字出現在模板裡：特色要寫進 prompt，讀者照抄才會得到同樣的畫面。")
    return clean


def signature_of(data: dict[str, Any]) -> dict[str, str] | None:
    return (data.get("pack") or {}).get("signature")


def kind_of(data: dict[str, Any]) -> str:
    """"image"（圖片包，≥4 組、每組 1 張）或 "video"（影片包，剛好 2 組：2 張首幀 → 2 支片）。舊紀錄沒有這欄就是圖片包。"""
    return (data.get("pack") or {}).get("kind", "image")


def is_video_kind(data: dict[str, Any]) -> bool:
    return kind_of(data) == "video"


def min_variants(data: dict[str, Any]) -> int:
    return VIDEO_VARIANTS if is_video_kind(data) else MIN_VARIANTS


def init(data: dict[str, Any], template: str, fills: list[dict[str, Any]],
         signature: dict[str, Any] | None = None, *, kind: str = "image") -> None:
    if data.get("pack"):
        raise manifest.ManifestError("模板包已存在；要改模板請用 new-version。")
    if kind not in {"image", "video"}:
        raise manifest.ManifestError(f"未知的模板包種類：{kind}")
    check_simple_fills(template, fills)
    clean_signature = check_signature(template, signature) if signature is not None else None
    if kind == "video" and len(fills) != VIDEO_VARIANTS:
        raise manifest.ManifestError(
            f"影片包剛好 {VIDEO_VARIANTS} 組填空（2 張首幀 → 2 支片），現在是 {len(fills)} 組。")
    if kind == "image" and len(fills) < MIN_VARIANTS:
        raise manifest.ManifestError(f"至少 {MIN_VARIANTS} 個填空變體（讀者要看到同一公式換題材仍成立）。")
    names = [f["name"] for f in fills]
    if len(set(names)) != len(names):
        raise manifest.ManifestError("變體名稱不可重複")
    clean = []
    for fill in fills:
        render(template, fill["values"])  # 驗證；失敗會丟錯
        clean.append({"name": fill["name"], "label": fill.get("label", fill["name"]),
                      "values": dict(fill["values"]), "edits": []})
    data["pack"] = {"slots": slots_of(template), "kind": kind,
                    "versions": [{"id": "v1", "template": template.strip()}], "fills": clean}
    if clean_signature:
        data["pack"]["signature"] = clean_signature
    budget = VIDEO_PACK_IMAGE_BUDGET if kind == "video" else PACK_IMAGE_BUDGET
    data["budget"]["max_images"] = max(data["budget"]["max_images"], budget)


def new_version(data: dict[str, Any], template: str, signature: dict[str, Any] | None = None) -> str:
    pack = _pack(data)
    # 改版不能把特色改掉：有特色卡的包，新模板仍要逐字帶著它（或一併換一張新的特色卡）
    wanted = signature if signature is not None else pack.get("signature")
    clean_signature = check_signature(template, wanted) if wanted is not None else None
    if len(pack["versions"]) >= MAX_TEMPLATE_VERSIONS:
        raise manifest.ManifestError(f"模板已改過 {MAX_TEMPLATE_VERSIONS} 版仍未通過：停在這裡，把現有圖和原因回報使用者。")
    if slots_of(template) != pack["slots"]:
        raise manifest.ManifestError(f"新模板的空格必須和舊的一致（{pack['slots']}），這樣既有填空才還能用。")
    for fill in pack["fills"]:
        render(template, fill["values"])
    version = f"v{len(pack['versions']) + 1}"
    pack["versions"].append({"id": version, "template": template.strip()})
    if clean_signature:
        pack["signature"] = clean_signature
    return version


def edit_fill(data: dict[str, Any], name: str, values: dict[str, str]) -> None:
    fill = fill_of(data, name)
    check_fill_length(name, values)
    video_slots = motion_only_slots(data)
    video_part = {k: v for k, v in values.items() if k in video_slots}
    image_part = {k: v for k, v in values.items() if k not in video_slots}
    merged = {**fill["values"], **image_part}
    motion_merged = {**fill.get("motion_values", {}), **video_part}
    if image_part:  # 只改影片填空不動起始圖，也不佔圖片的修改次數
        if len(fill["edits"]) >= MAX_FILL_EDITS:
            raise manifest.ManifestError(f"{name} 的填空已改過 {MAX_FILL_EDITS} 次：停在這裡，把現有圖和原因回報使用者。")
        render(current_version(data)["template"], merged)
    if video_part:
        _render_motion(current_motion(data)["template"], merged, motion_merged)
        fill["motion_values"] = motion_merged
    if image_part:
        fill["edits"].append(dict(fill["values"]))
        fill["values"] = merged


def swap_variant(data: dict[str, Any], old: str, new_fill: dict[str, Any]) -> None:
    """換掉一個沒過關、且已用完填空修改次數（或公式在該題材上不成立）的變體題材；舊紀錄保留在 swapped。"""
    pk = _pack(data)
    fill = fill_of(data, old)
    if variant_status(data, old)["passed"]:
        raise manifest.ManifestError(f"{old} 已過關，不需要換。")
    if any(f["name"] == new_fill["name"] for f in pk["fills"]):
        raise manifest.ManifestError(f"變體名稱已存在：{new_fill['name']}")
    check_fill_length(new_fill["name"], new_fill["values"])
    render(current_version(data)["template"], new_fill["values"])
    entry = {"name": new_fill["name"], "label": new_fill.get("label", new_fill["name"]),
             "values": dict(new_fill["values"]), "edits": []}
    video_slots = motion_only_slots(data)
    if video_slots:
        given = new_fill.get("motion_values") or {}
        if set(given) != set(video_slots):
            raise manifest.ManifestError(f"新變體缺少影片填空：motion_values 要剛好是 {video_slots}")
        check_fill_length(new_fill["name"], given)
        prompt = _render_motion(current_motion(data)["template"], entry["values"], given)
        if prompt in [motion_prompt(data, f["name"]) for f in pk["fills"] if f["name"] != old]:
            raise manifest.ManifestError("新變體的影片 prompt 和其他組一模一樣：換一個影片填空。")
        entry["motion_values"] = dict(given)
    index = pk["fills"].index(fill)
    pk["fills"][index] = entry
    pk.setdefault("swapped", []).append({"name": old, "label": fill["label"], "values": fill["values"],
                                         "replaced_by": new_fill["name"]})


def variant_rounds(data: dict[str, Any], name: str) -> list[dict[str, Any]]:
    version = current_version(data)["id"]
    krea_only = data.get("image_backend") == "krea"  # gflow 失敗後整包改用 Krea：舊的其他模型圖與抽次都不再算
    return [r for r in data["rounds"] if r["kind"] == "image" and r.get("variant") == name
            and r.get("template_version") == version and (not krea_only or r["model"] == "krea2-turbo")]


def all_variant_rounds(data: dict[str, Any], name: str, *, any_backend: bool = False) -> list[dict[str, Any]]:
    """這個變體所有生過的圖片批次，不分模板版本：生圖上限看這個，pack-version 不能把它歸零。
    gflow 失敗、整包被迫改用 Krea 時，之前其他模型的批次不算生圖上限（搬家重生）；
    但 AI 審核次數一律看 any_backend=True：不管換了哪個後端，同一個變體 AI 只審一次。"""
    krea_only = data.get("image_backend") == "krea" and not any_backend
    return [r for r in data["rounds"] if r["kind"] == "image" and r.get("variant") == name
            and (not krea_only or r["model"] == "krea2-turbo")]


def ai_reviewed(data: dict[str, Any], name: str) -> bool:
    """這個變體（任何後端、任何模板版本）是否已經被 AI 審過。"""
    return any(s["review"] for r in all_variant_rounds(data, name, any_backend=True) for s in r["samples"])


def batch_allowance(data: dict[str, Any]) -> int:
    """每個變體最多幾批：AI 審一次 + 多生一次（MAX_BATCHES_PER_VARIANT）；使用者在 Discord 退回首幀並附原因才多給一批。"""
    return MAX_BATCHES_PER_VARIANT + len(_pack(data).get("rejections", []))


def next_batch_size(data: dict[str, Any], name: str) -> int:
    """這個變體下一批該生幾張：第 1 批 PACK_CANDIDATES，之後 REFINE_CANDIDATES（目前都是 1）。"""
    return PACK_CANDIDATES if not all_variant_rounds(data, name) else REFINE_CANDIDATES


def check_can_generate(data: dict[str, Any], name: str, count: int) -> str:
    prompt = variant_prompt(data, name)
    if data["spent"]["images"] + count > data["budget"]["max_images"]:
        raise manifest.ManifestError(
            f"圖片預算用盡：已用 {data['spent']['images']} + {count} > {data['budget']['max_images']}")
    batches = all_variant_rounds(data, name)
    if len(batches) >= batch_allowance(data):
        raise manifest.ManifestError(
            f"{name} 已生成 {len(batches)} 批（不分模板版本一起算）：AI 頂多審一次、多生一次，不要原樣重抽。"
            "用 pack-pick 選一張交給使用者在 Discord 決定；人退回並附原因才會多給一批。")
    limit = next_batch_size(data, name)
    if count > limit:
        raise manifest.ManifestError(f"{name} 這一批最多生 {limit} 張。")
    if not is_video_kind(data) and variant_status(data, name)["passed"]:
        raise manifest.ManifestError(f"{name} 在目前模板版本已有 AI 過關的樣本，不需要再生成。")
    return prompt


def _rank(review: dict[str, Any]) -> tuple[float, float]:
    """挑最好的一張：驚奇 + 精緻度（舊紀錄沒有 finish 就用 craft），同分再看驚奇。"""
    scores = review["scores"]
    return (float(scores["wow"]) + float(scores.get("finish", scores["craft"])), float(scores["wow"]))


def _human_review(note: str) -> dict[str, Any]:
    """人看的樣本沒有 AI 分數：給下游（approve、Discord）一個形狀相同、分數為 0 的紀錄，verdict 明講是 human。"""
    return {"verdict": "human", "scores": {"wow": 0.0, "craft": 0.0}, "hard_fails": [], "reasons": [],
            "notes": note, "quality_note": note, "human_pick": True}


def human_pick_entry(data: dict[str, Any], name: str) -> dict[str, Any] | None:
    """作者（我）選來交給使用者看的那一張；只認「目前模板版本與目前填空」逐字產生的。"""
    mine = (_pack(data).get("human_picks") or {}).get(name)
    if not mine:
        return None
    prompt = variant_prompt(data, name)
    for rnd in variant_rounds(data, name):
        if rnd["id"] == mine["round"] and rnd["prompt"] == prompt and 1 <= mine["sample"] <= len(rnd["samples"]):
            return {"file": rnd["samples"][mine["sample"] - 1]["file"], "round": rnd["id"],
                    "review": _human_review(mine.get("note", ""))}
    return None


def variant_status(data: dict[str, Any], name: str) -> dict[str, Any]:
    """這個變體現在有沒有要交出去的那一張。

    * 圖片包：第 1 批 AI 審核過關的最佳張（pick = best）；沒過就等人選（pack-pick），交給使用者決定（needs_your_call）。
    * 影片包：不做 AI 審核，只認 pack-pick 選出的首幀。
    AI 不再有第二次審核；舊版「兩輪用完自動挑 fallback」已移除，一律要明確 pack-pick。"""
    prompt = variant_prompt(data, name)
    best = None
    reviewed = 0
    rounds = variant_rounds(data, name)
    if not is_video_kind(data):
        for rnd in rounds:
            if rnd["prompt"] != prompt:
                continue
            for sample in rnd["samples"]:
                review = sample["review"]
                if not review:
                    continue
                reviewed += 1
                entry = {"file": sample["file"], "review": review, "round": rnd["id"]}
                passed = review["verdict"] == "pass" or bool(review.get("user_override"))  # 使用者指名放行（見 override）
                if passed and (best is None or _rank(review) > _rank(best["review"])):
                    best = entry
    human = human_pick_entry(data, name)
    total = len(all_variant_rounds(data, name))
    allowance = batch_allowance(data)
    out_of_room = data["spent"]["images"] + REFINE_CANDIDATES > data["budget"]["max_images"]
    result = {"name": name, "passed": best is not None, "best": best, "reviewed": reviewed,
              "batches": total, "exhausted": best is None and human is None and (total >= allowance or out_of_room)}
    if best:
        result["pick"] = best
        result["note"] = best["review"].get("quality_note", "")
    elif human:
        result["pick"] = human
        result["needs_your_call"] = True
        result["note"] = human["review"]["quality_note"]
    else:
        result["pick"] = None
    return result


def human_pick(data: dict[str, Any], name: str, round_id: str, sample_index: int, note: str = "") -> dict[str, Any]:
    """選一張交給使用者（人）看，不經 AI 評分。圖片包：AI 沒過的變體才需要；影片包：每個首幀都要。"""
    pk = _pack(data)
    if name not in [f["name"] for f in pk["fills"]]:
        raise manifest.ManifestError(f"沒有這個變體：{name}")
    prompt = variant_prompt(data, name)
    rnd = next((r for r in variant_rounds(data, name) if r["id"] == round_id), None)
    if rnd is None or rnd["prompt"] != prompt:
        raise manifest.ManifestError("這個 round 不是目前模板與填空逐字產生的：不能選。")
    if not 1 <= sample_index <= len(rnd["samples"]):
        raise manifest.ManifestError("樣本編號不存在。")
    if not is_video_kind(data):
        if variant_status(data, name)["best"]:
            raise manifest.ManifestError(f"{name} 已有 AI 過關的樣本，不需要另外選。")
        if not ai_reviewed(data, name):
            raise manifest.ManifestError(
                f"{name} 還沒有經過 AI 審核：圖片包每個變體要先讓 AI 審第 1 批（review），沒過才多生一張、再交人（pack-pick）。")
    own = rnd["samples"][sample_index - 1]["review"]
    if own and own.get("hard_fails"):  # 硬傷的圖不送人；使用者要破例，走有紀錄的 pack-override
        raise manifest.ManifestError(
            f"這張有硬傷 {own['hard_fails']}：不能選來送審。改好再生 1 張；使用者指名要放行才用 pack-override。")
    note = note.strip()
    if not note:
        reviewed = [s["review"] for r in all_variant_rounds(data, name, any_backend=True)
                    for s in r["samples"] if s["review"]]
        if is_video_kind(data):
            note = "首幀未經 AI 審核，請你驗證"
        else:
            reasons = "；".join(r for rv in reviewed for r in rv.get("reasons", []))[:140]
            tail = "沒有重生，直接交你決定" if own else "依它的建議重生一次後交你決定"
            note = f"AI 審核一次沒過（{reasons}），{tail}"
    pk.setdefault("human_picks", {})[name] = {"round": round_id, "sample": sample_index, "note": note,
                                              "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    return human_pick_entry(data, name)


def check_can_review(data: dict[str, Any], round_id: str) -> None:
    """AI 審核只准一次（使用者 2026-12-20）：影片包完全不做 AI 審核；圖片包只審每個變體的第 1 批。"""
    if not data.get("pack"):
        return
    rnd = next((r for r in data["rounds"] if r["id"] == round_id), None)
    if rnd is None:
        return
    if is_video_kind(data):
        raise manifest.ManifestError("影片包不做 AI 審核：首幀與影片都由使用者在 Discord 決定。")
    if rnd["kind"] != "image" or not rnd.get("variant"):
        return
    if any(s["review"] for s in rnd["samples"]):
        raise manifest.ManifestError(f"{rnd['variant']} 這一批已經 AI 審過：AI 只審一次，不能重審或改分。")
    order = [r["id"] for r in all_variant_rounds(data, rnd["variant"], any_backend=True)]
    if round_id in order and order.index(round_id) >= 1:
        raise manifest.ManifestError(
            f"{rnd['variant']} 的第 {order.index(round_id) + 1} 批不再經 AI 審核：AI 頂多審一次，"
            "用 pack-pick 選一張交給使用者在 Discord 決定。")


def override(data: dict[str, Any], name: str, round_id: str, sample_index: int, reason: str, *, by: str = "user") -> dict[str, Any]:
    """使用者（不是 AI）指名放行一張被 AI 審核退回的樣本。

    只能放行「目前模板版本與目前填空」逐字產生的樣本；AI 的 verdict、分數與硬傷原樣保留，
    另記 user_override（誰、為什麼、何時），送審訊息會公開列出。沒有原因不給放行。"""
    if not reason.strip():
        raise manifest.ManifestError("使用者放行必須附原因。")
    if name not in [f["name"] for f in _pack(data)["fills"]]:
        raise manifest.ManifestError(f"沒有這個變體：{name}")
    prompt = variant_prompt(data, name)
    rnd = next((r for r in variant_rounds(data, name) if r["id"] == round_id), None)
    if rnd is None or rnd["prompt"] != prompt:
        raise manifest.ManifestError("這個 round 不是目前模板與填空逐字產生的：不能放行。")
    if not 1 <= sample_index <= len(rnd["samples"]):
        raise manifest.ManifestError("樣本編號不存在。")
    review = rnd["samples"][sample_index - 1]["review"]
    if not review:
        raise manifest.ManifestError("這張樣本還沒有 AI 審核紀錄：請先登記審核再放行。")
    review["user_override"] = {"by": by, "reason": reason.strip(), "ai_verdict": review["verdict"],
                               "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    return review["user_override"]


def overridden(data: dict[str, Any]) -> list[dict[str, Any]]:
    """目前核准的變體中，哪些是使用者放行的（送審訊息要揭露）。"""
    rows = []
    for v in status(data)["variants"]:
        ov = (v["best"] or {}).get("review", {}).get("user_override")
        if ov:
            rows.append({"name": v["name"], "reason": ov["reason"]})
    return rows


# ---------------------------------------------------------------- 影片包

def current_motion(data: dict[str, Any]) -> dict[str, Any]:
    versions = _pack(data).get("motion")
    if not versions:
        raise manifest.ManifestError("這個模板包沒有影片動作模板：請先 pack-motion。")
    return versions[-1]


def motion_only_slots(data: dict[str, Any]) -> list[str]:
    """影片模板裡、圖片模板沒有的空格。"""
    if not is_video(data):
        return []
    return [s for s in slots_of(current_motion(data)["template"]) if s not in _pack(data)["slots"]]


def _render_motion(template: str, values: dict[str, str], motion_values: dict[str, str]) -> str:
    merged = {**values, **motion_values}
    return render(template, {s: merged[s] for s in slots_of(template) if s in merged})


def set_motion(data: dict[str, Any], template: str,
               motion_values: dict[str, dict[str, str]] | None = None) -> str:
    """登記（或改版）影片動作模板與每個變體的影片專屬填空。

    motion_values = {變體名: {影片專屬空格: 值}}；改版時沒帶就沿用舊值（空格不變才行）。"""
    pk = _pack(data)
    if pk.get("motion_dropped"):
        raise manifest.ManifestError("這包已放棄影片（pack-motion --drop）：照圖片包發。")
    names = [f["name"] for f in pk["fills"]]
    slots = slots_of(template)
    extra = [s for s in slots if s not in pk["slots"]]
    if not template.strip():
        raise manifest.ManifestError("動作模板是空的")
    if not is_video_kind(data):
        raise manifest.ManifestError("影片動作模板只能加在影片包：請用 pack-init --video 建立（2 組填空、2 張首幀、2 支片）。")
    if len(names) != VIDEO_VARIANTS:  # 一組一支，組數固定點數上限才固定
        raise manifest.ManifestError(f"影片包固定 {VIDEO_VARIANTS} 組填空（一組一支），這包有 {len(names)} 組。")
    if len(slots) > MAX_SLOTS or not 1 <= len(extra) <= MAX_MOTION_ONLY_SLOTS:
        raise manifest.ManifestError(
            f"影片模板最多 {MAX_SLOTS} 個空格，其中要有 1–{MAX_MOTION_ONLY_SLOTS} 個影片專屬空格"
            f"（例如 <action>），現在是 {slots}。")
    if "no speech" not in template.lower():  # 影片模型會自己配音；觀眾不靠語言，這句要寫在公開模板裡
        raise manifest.ManifestError('動作模板必須寫 "No speech"（不要語音、旁白），讀者也才拿得到同樣結果。')
    unknown = [n for n in (motion_values or {}) if n not in names]
    if unknown:
        raise manifest.ManifestError(f"影片填空裡有不存在的變體 {unknown}；可用 {names}")
    filled, prompts = {}, []
    for fill in pk["fills"]:
        if motion_values is None:
            given = {k: v for k, v in fill.get("motion_values", {}).items() if k in extra}
        else:
            given = motion_values.get(fill["name"]) or {}
        if set(given) != set(extra):
            raise manifest.ManifestError(f"{fill['name']} 的影片填空要剛好是 {extra}（--fills-file）")
        check_fill_length(fill["name"], given)
        prompts.append(_render_motion(template.strip(), fill["values"], given))
        filled[fill["name"]] = dict(given)
    if len(set(prompts)) != len(prompts):
        raise manifest.ManifestError("每組填空的影片 prompt 必須不同：否則讀者看不到換填空的效果。")
    versions = pk.setdefault("motion", [])
    if len(versions) >= MAX_MOTION_VERSIONS:
        raise manifest.ManifestError(
            f"動作模板已改過 {MAX_MOTION_VERSIONS} 版仍未通過：pack-motion --drop 改發圖片包。")
    version = f"m{len(versions) + 1}"
    versions.append({"id": version, "template": template.strip()})
    for fill in pk["fills"]:
        fill["motion_values"] = filled[fill["name"]]
    data["budget"]["max_videos"] = max(data["budget"]["max_videos"], len(names) + VIDEO_RETRIES)
    return version


def drop_motion(data: dict[str, Any]) -> None:
    """影片做不出來（版本、預算或點數用完）：拿掉影片部分，照圖片包發。已花的次數與 round 紀錄保留。"""
    pk = _pack(data)
    if not pk.get("motion"):
        raise manifest.ManifestError("這包沒有影片模板可放棄。")
    if (data.get("review") or {}).get("status") in {"pending", "publishing"} or data.get("publish"):
        raise manifest.ManifestError("這則貼文已送審或已發布：不能改成圖片包。")
    pk["motion_dropped"] = pk.pop("motion")
    for fill in pk["fills"]:
        fill.pop("motion_values", None)
    for key in ("approved_clips", "video", "composed", "composed_extra"):  # 舊的影片版文案作廢，要重新 compose
        data.pop(key, None)


def motion_prompt(data: dict[str, Any], name: str) -> str:
    fill = fill_of(data, name)
    return _render_motion(current_motion(data)["template"], fill["values"], fill.get("motion_values", {}))


def _clip_rounds(data: dict[str, Any], name: str, start_frame: str) -> list[dict[str, Any]]:
    """目前動作模板、目前起始圖逐字產生的影片 round。"""
    prompt, version = motion_prompt(data, name), current_motion(data)["id"]
    return [r for r in data["rounds"] if r["kind"] == "video" and r.get("variant") == name
            and r.get("motion_version") == version and r["prompt"] == prompt and r["reference"] == start_frame]


def frames_plan(data: dict[str, Any]) -> list[dict[str, str]]:
    """要送 Discord 驗證的首幀：每組填空一張（作者用 pack-pick 選的那張）、它的圖片 prompt 與影片 prompt。"""
    rows = []
    for fill in _pack(data)["fills"]:
        pick = variant_status(data, fill["name"])["pick"]
        if not pick:
            raise manifest.ManifestError(f"{fill['name']} 還沒有選好的首幀：先生圖，再用 pack-pick 選一張。")
        rows.append({"variant": fill["name"], "file": pick["file"], "round": pick["round"],
                     "prompt": variant_prompt(data, fill["name"]),
                     "motion_prompt": motion_prompt(data, fill["name"]) if _pack(data).get("motion") else ""})
    return rows


def file_sha256(directory: Path, rel: str) -> str:
    import hashlib
    return hashlib.sha256((Path(directory) / rel).read_bytes()).hexdigest()


def frames_accepted(data: dict[str, Any], *, motion: bool = True, directory: Path | None = None) -> bool:
    """使用者是否已在 Discord 接受「目前」這組首幀。

    motion=True（生影片前）：首幀檔案、圖片 prompt、影片 prompt 都要和使用者看到的一樣，才准花點數。
    motion=False（核准、發布）：只比首幀圖本身；影片 prompt 後來有沒有改，由每支片段自己的檢查負責（會作廢那支）。"""
    review = data.get("frames_review") or {}
    if review.get("status") != "accepted":
        return False
    keys = ("variant", "file", "round", "prompt") + (("motion_prompt",) if motion else ())
    try:
        accepted = [{k: row[k] for k in keys} for row in review.get("frames", [])]
        if accepted != [{k: row[k] for k in keys} for row in frames_plan(data)]:
            return False
        if directory is not None:  # 首幀檔案內容被換掉（同檔名）也要作廢
            return all(row.get("sha256") == file_sha256(directory, row["file"]) for row in review.get("frames", []))
        return True
    except (KeyError, TypeError, OSError, manifest.ManifestError):
        return False


def record_frames_rejection(data: dict[str, Any], reason: str, by: str, at: str) -> None:
    """使用者退回首幀：原因必填；這是人的決定，所以每個變體多給一批生圖額度（batch_allowance）。"""
    if not reason.strip():
        raise manifest.ManifestError("退回首幀必須附原因。")
    _pack(data).setdefault("rejections", []).append({"stage": "frames", "reason": reason.strip(), "by": by, "at": at})


def clip_status(data: dict[str, Any], name: str) -> dict[str, Any]:
    image = variant_status(data, name)
    best = None
    if is_video_kind(data):  # 影片包不做 AI 審核：最新那支就是要交給使用者看的
        pick = image["pick"]
        if pick:
            rounds = _clip_rounds(data, name, pick["file"])
            if rounds:
                last = rounds[-1]
                best = {"file": last["samples"][0]["file"], "review": None, "round": last["id"]}
        return {"name": name, "passed": best is not None, "best": best}
    if image["passed"]:
        for rnd in _clip_rounds(data, name, image["best"]["file"]):
            for sample in rnd["samples"]:
                review = sample["review"]
                if review and review["verdict"] == "pass" and (
                        best is None or review["scores"]["wow"] > best["review"]["scores"]["wow"]):
                    best = {"file": sample["file"], "review": review, "round": rnd["id"]}
    return {"name": name, "passed": best is not None, "best": best}


def check_can_generate_clip(data: dict[str, Any], name: str, directory: Path | None = None) -> dict[str, Any]:
    """生影片前的守門（影片花點數）。影片包：首幀要先經使用者在 Discord 接受；預算與重抽次數有上限。
    directory 給了就連首幀檔案內容也比對（接受後被換檔就要重新驗證）。"""
    if not is_video_kind(data):
        raise manifest.ManifestError(
            "這包不是影片包（舊版 4 組影片包已停用，沒有首幀驗證）：用 pack-init --video 重建 2 組的影片包。")
    prompt = motion_prompt(data, name)
    image = variant_status(data, name)
    if is_video_kind(data):
        if not image["pick"]:
            raise manifest.ManifestError(f"{name} 還沒有選好的首幀（pack-pick）。")
        if not frames_accepted(data, directory=directory):
            raise manifest.ManifestError(
                "首幀還沒經你在 Discord 接受（或接受後首幀／prompt 又改過）：先 discord send --stage frames，"
                "等使用者按通過，才花影片點數。")
        start = image["pick"]["file"]
        aspect = next(r["aspect"] for r in data["rounds"] if r["id"] == image["pick"]["round"])
    else:
        if not image["passed"]:
            raise manifest.ManifestError(f"{name} 的起始圖還沒過關：先把圖片審到過，再花點數做影片。")
        start = image["best"]["file"]
        aspect = next(r["aspect"] for r in data["rounds"] if r["id"] == image["best"]["round"])
    if aspect not in VIDEO_ASPECTS:
        raise manifest.ManifestError(f"起始圖比例是 {aspect}：影片只支援 {VIDEO_ASPECTS}，影片包的圖要用 --aspect 9:16 生成。")
    if not is_video_kind(data) and clip_status(data, name)["passed"]:
        raise manifest.ManifestError(f"{name} 已有過關的影片，不需要再生成。")
    if data["spent"]["videos"] + 1 > data["budget"]["max_videos"]:
        raise manifest.ManifestError(
            f"影片預算用盡：已生 {data['spent']['videos']} 支，上限 {data['budget']['max_videos']}")
    attempts = [a for a in _pack(data).get("clip_attempts", [])
                if a["variant"] == name and a["prompt"] == prompt and a["start_frame"] == start]
    if max(len(_clip_rounds(data, name, start)), len(attempts)) >= MAX_TRIES_PER_CLIP:
        raise manifest.ManifestError(f"{name} 同一起始圖 + 同一動作 prompt 已抽 {MAX_TRIES_PER_CLIP} 次：改動作模板，不要原樣重抽。")
    return {"prompt": prompt, "start_frame": start, "aspect": aspect}


def approve_video(data: dict[str, Any]) -> list[dict[str, str]]:
    if not str(data.get("approved_round", "")).startswith("pack:"):
        raise manifest.ManifestError("先核准圖片包（approve --pack），再核准影片。")
    clips = [clip_status(data, n) for n in data["approved_variants"]]  # 順序跟圖片一致
    todo = [c["name"] for c in clips if not c["passed"]]
    if todo:
        raise manifest.ManifestError(f"每一組填空都要有過關影片，還缺 {todo}。")
    data["approved_clips"] = [{"variant": c["name"], "file": c["best"]["file"], "round": c["best"]["round"]}
                              for c in clips]
    data.pop("video", None)  # 舊的合併檔作廢，要重新 compile
    return data["approved_clips"]


def is_video(data: dict[str, Any]) -> bool:
    return bool((data.get("pack") or {}).get("motion"))


def status(data: dict[str, Any]) -> dict[str, Any]:
    names = [f["name"] for f in _pack(data)["fills"]]
    variants = [variant_status(data, n) for n in names]
    result = {"kind": kind_of(data), "template_version": current_version(data)["id"], "variants": variants,
              "passed": all(v["passed"] for v in variants),
              # ready：每個變體都有要送的那張（AI 過關的，或 pack-pick 選出的）→ 可以送 Discord 給使用者決定
              "ready": all(v["pick"] for v in variants),
              "notes": [{"name": v["name"], "note": v["note"], "needs_your_call": bool(v.get("needs_your_call"))}
                        for v in variants if v.get("note")]}
    if signature_of(data):
        result["signature"] = signature_of(data)
    if is_video_kind(data):
        result["frames_review"] = (data.get("frames_review") or {}).get("status", "not_sent")
        result["frames_accepted"] = frames_accepted(data)
    if is_video(data):
        result["motion_version"] = current_motion(data)["id"]
        result["clips"] = [clip_status(data, n) for n in names]
    return result


def approve(data: dict[str, Any], directory: Path | None = None) -> list[str]:
    state = status(data)
    if is_video(data) and is_video_kind(data) and not frames_accepted(data, motion=False, directory=directory):
        raise manifest.ManifestError("影片包的首幀還沒經使用者在 Discord 接受：不能核准。")
    if not state["ready"]:
        todo = [v["name"] for v in state["variants"] if not v["pick"]]
        note = "（這篇已改用 Krea，只算 --backend krea 的圖）" if data.get("image_backend") == "krea" else ""
        raise manifest.ManifestError(
            f"模板包還不能送審：這些變體沒有 AI 過關的圖，也還沒用 pack-pick 選一張交給使用者 {todo}{note}")
    ranked = sorted(state["variants"], key=lambda v: (not v.get("needs_your_call"), v["pick"]["review"]["scores"]["wow"]),
                    reverse=True)
    data["master_prompt"] = current_version(data)["template"]
    data["approved"] = [v["pick"]["file"] for v in ranked]
    # 送審訊息會逐條列出（精緻度沒到 8／AI 沒過、交給使用者決定）；影片包的首幀使用者已在首幀階段看過，不重複列
    data["quality_notes"] = [] if is_video_kind(data) else state["notes"]
    data["approved_round"] = f"pack:{state['template_version']}"
    data["approved_variants"] = [v["name"] for v in ranked]
    data.pop("approved_clips", None)  # 圖換了，影片要重新核准
    data.pop("video", None)
    return data["approved"]


def assert_publishable(data: dict[str, Any]) -> None:
    """發布前不變量（包版）：模板、填空、檔案、審核全部對得上。"""
    if not data.get("approved") or not str(data.get("approved_round", "")).startswith("pack:"):
        raise manifest.ManifestError("模板包尚未核准。")
    version = current_version(data)
    if data["approved_round"] != f"pack:{version['id']}" or data["master_prompt"] != version["template"]:
        raise manifest.ManifestError("核准後模板又被改過：禁止發布，請重新核准。")
    state = status(data)
    if not state["ready"]:
        raise manifest.ManifestError("模板包目前有變體沒有可送的樣本：禁止發布。")
    by_file = {v["pick"]["file"]: v["name"] for v in state["variants"]}
    for f in data["approved"]:
        if f not in by_file:
            raise manifest.ManifestError(f"{f} 不是目前模板與填空下的過關樣本。")
    if len(data["approved"]) < min_variants(data):
        raise manifest.ManifestError(f"發布媒體少於 {min_variants(data)} 張。")
    if is_video(data) and is_video_kind(data) and not frames_accepted(data, motion=False):
        raise manifest.ManifestError("影片包的首幀沒有使用者在 Discord 接受的紀錄：禁止發布。")
    if is_video(data):
        clips = data.get("approved_clips") or []
        if [c["variant"] for c in clips] != data["approved_variants"]:
            raise manifest.ManifestError("影片包尚未核准每組填空的影片（approve --video）。")
        for clip in clips:
            current = clip_status(data, clip["variant"])
            if not current["passed"] or current["best"]["file"] != clip["file"]:
                raise manifest.ManifestError(f"{clip['variant']} 的核准影片已不是目前模板下的過關樣本：請重新核准。")
        video = data.get("video") or {}
        if video.get("clips") != [c["file"] for c in clips]:
            raise manifest.ManifestError("發布用的 mp4 還沒有用目前核准的片段接成：請執行 compile。")


def verify(data: dict[str, Any], facebook_caption: str | None = None) -> list[dict[str, str]]:
    """使用者鐵則：所有發布的圖片都必須是「貼文公開的模板 + 公開的填空」逐字產生的，不能私下改 prompt。

    逐張檢查：該圖所屬 round 的 prompt == render(目前模板, 目前填空)；若給了 FB 全文，
    再檢查全文裡逐字包含模板與每個填空值（讀者照貼就能重現同一個 prompt）。任何不符直接報錯。"""
    assert_publishable(data)
    template = current_version(data)["template"]
    rows = []
    for name, file in zip(data["approved_variants"], data["approved"]):
        expected = variant_prompt(data, name)
        rnd = next(r for r in data["rounds"] if any(s["file"] == file for s in r["samples"]))
        if rnd["prompt"] != expected:
            raise manifest.ManifestError(f"{file}（{name}）的生成 prompt 不等於『模板 + 填空』的結果：禁止發布。")
        if rnd.get("template_version") != current_version(data)["id"]:
            raise manifest.ManifestError(f"{file}（{name}）不是用目前模板版本生成的：禁止發布。")
        rows.append({"variant": name, "file": file, "round": rnd["id"], "model": rnd["model"], "template": rnd["template_version"]})
    for clip in data.get("approved_clips", []) if is_video(data) else []:
        rnd = next(r for r in data["rounds"] if r["id"] == clip["round"])
        if rnd["prompt"] != motion_prompt(data, clip["variant"]):
            raise manifest.ManifestError(f"{clip['file']} 的影片 prompt 不等於『動作模板 + 填空』：禁止發布。")
        rows.append({"variant": clip["variant"], "file": clip["file"], "round": rnd["id"], "model": rnd["model"],
                     "template": rnd["motion_version"]})
    if facebook_caption is not None:
        if template not in facebook_caption:
            raise manifest.ManifestError("FB 全文沒有逐字包含目前的模板：禁止發布。")
        if is_video(data) and current_motion(data)["template"] not in facebook_caption:
            raise manifest.ManifestError("FB 全文沒有逐字包含影片動作模板：禁止發布。")
        for fill in _pack(data)["fills"]:
            for slot, value in {**fill["values"], **fill.get("motion_values", {})}.items():
                if f"<{slot}> = {value}" not in facebook_caption:
                    raise manifest.ManifestError(f"FB 全文缺少 {fill['name']} 的填空 <{slot}>：禁止發布。")
    return rows
