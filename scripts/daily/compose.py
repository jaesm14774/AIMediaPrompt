"""由 copy.json 與已核准的 master_prompt 組出各平台貼文，並把完整 prompt 渲染成可收藏的 Prompt Card。

copy.json 由 Claude 依 daily-post skill 撰寫；這裡只負責「格式化 + 驗證」，不寫創意。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from . import manifest

NL = chr(10)
TWITTER_WEIGHTED_LIMIT = 280
# 與 mediaoverload 的 platform_limits 同一套算法：這些區段算 1，其餘（CJK、emoji）算 2。
_LIGHT_RANGES = ((0x0000, 0x10FF), (0x2000, 0x200D), (0x2010, 0x201F), (0x2032, 0x2037))

# 專案規則：所有中文必須是繁體。用 OpenCC s2t 逐字偵測「簡體專用字」；
# 繁簡共用的字（干、后、里…）排除掉以免誤判。沒裝 OpenCC 時退回一小組高頻簡體字。
_SHARED_FORMS = set("干后里台系只松表向周余征准采斗云面几范复岩")  # 岩：教育部標準字體即作「岩」，OpenCC 會誤判  # 復/复 例外：復、複 才是繁體，故下面把 复 移出
_SHARED_FORMS.discard("复")
_FALLBACK_SIMPLIFIED = set("这个为与说时们爱关国图网发开对动样点过还没吗见觉话让认头长门问间车东书风飞马鸟鱼鸡龙复制")
try:
    from opencc import OpenCC
    _S2T = OpenCC("s2t")
except Exception:  # pragma: no cover - 依環境而定
    _S2T = None

# 使用者規定：貼文 hashtag 必須包含實際用來生圖的模型（觀眾會搜模型名，也是誠實標示）。
MODEL_TAGS = {
    "krea2-turbo": "#Krea2", "nano2": "#NanoBanana2", "nano21": "#NanoBanana2", "nano2.1": "#NanoBanana2",
    "nano-2.1": "#NanoBanana2", "nano-pro": "#NanoBananaPro", "nano2-lite": "#NanoBanana2",
    "image4": "#Imagen4", "imagen4": "#Imagen4",
}


def required_model_tags(data: dict[str, Any]) -> list[str]:
    """由「真正產出發布圖片的 round」的 model 推出必須出現的 hashtag；未知模型直接報錯，不猜。"""
    approved = set(data["approved"])
    models = {r["model"] for r in data["rounds"] if any(s["file"] in approved for s in r["samples"])}
    tags = []
    for model in sorted(models):
        if model not in MODEL_TAGS:
            raise manifest.ManifestError(f"未知的生圖模型 {model!r}：請在 compose.MODEL_TAGS 補上對應的 hashtag。")
        if MODEL_TAGS[model] not in tags:
            tags.append(MODEL_TAGS[model])
    return tags


def check_model_tags(copy: dict[str, Any], required: list[str]) -> list[str]:
    have = [str(t).lower() for t in copy["hashtags"]]
    first3 = have[:3]
    errors = []
    for tag in required:
        if tag.lower() not in have:
            errors.append(f"hashtag 缺少實際使用的模型 {tag}")
        elif tag.lower() not in first3:
            errors.append(f"{tag} 必須排在前 3 個 hashtag（X 只放前 3 個）")
    return errors


REQUIRED_COPY_KEYS = ("hook", "intro", "why_it_works", "variations", "cta", "hashtags", "x_text")


def twitter_weight(text: str) -> int:
    return sum(1 if any(lo <= ord(c) <= hi for lo, hi in _LIGHT_RANGES) else 2 for c in text)


def find_simplified(text: str) -> list[str]:
    if _S2T is None:
        return sorted({c for c in text if c in _FALLBACK_SIMPLIFIED})
    return sorted({c for c in text if "一" <= c <= "鿿" and c not in _SHARED_FORMS and _S2T.convert(c) != c})


def validate_copy(copy: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for key in REQUIRED_COPY_KEYS:
        if not copy.get(key):
            errors.append(f"copy.json 缺少欄位：{key}")
    if errors:
        return errors
    if len(copy["why_it_works"]) < 3:
        errors.append("why_it_works 至少 3 點（設計巧思是收藏率的來源）")
    tags = copy["hashtags"]
    if not 3 <= len(tags) <= 6 or any(not str(t).startswith("#") for t in tags):
        errors.append("hashtags 需 3-6 個且以 # 開頭")
    flat = "\n".join(str(v) for v in copy.values() if isinstance(v, (str, int, float)))
    flat += "\n".join(str(x) for x in copy["why_it_works"]) + "\n".join(str(x) for x in copy["variations"])
    bad = find_simplified(flat)
    if bad:
        errors.append(f"出現簡體字（專案規定只能繁體）：{''.join(bad)}")
    return errors


def render_x(copy: dict[str, Any]) -> str:
    text = f"{copy['x_text'].strip()}\n\n{' '.join(copy['hashtags'][:3])}"
    if twitter_weight(text) > TWITTER_WEIGHTED_LIMIT:
        raise manifest.ManifestError(f"X 文案加權 {twitter_weight(text)} > {TWITTER_WEIGHTED_LIMIT}；請縮短 x_text。")
    return text


_LINK_RE = re.compile(r"https?://|www\.|\b[\w-]+\.(?:com|net|org|io|tw|co)\b", re.I)
_LAST_IMAGE_RE = re.compile(r"最後(?:一)?(張|頁)")


def render_group(copy: dict[str, Any]) -> str:
    """社團貼文：X 風格短文，Prompt 卡改放第一張，所以文案裡「最後一張」要改成「第一張」。

    社團規則：禁止連結與宣傳（Group A、Group B都是）、hashtag 要含 AI 工具。這裡只做機械檢查，
    不替創意把關；copy.json 可用 group_text 完全覆寫（例如文案提到的順序不是單純的「最後一張」）。
    """
    body = str(copy.get("group_text") or copy["x_text"]).strip()
    body = _LAST_IMAGE_RE.sub(lambda m: f"第一{m.group(1)}", body)
    if _LAST_IMAGE_RE.search(body) or ("最後" in body and "圖" in body):
        raise manifest.ManifestError("社團文案提到圖片順序：Prompt 卡在第一張，請在 copy.json 用 group_text 改寫。")
    text = f"{body}\n\n{' '.join(copy['hashtags'][:3])}"
    if _LINK_RE.search(text):
        raise manifest.ManifestError("社團禁止連結／網址（Group A規則）：請移除文案中的連結。")
    return text


def render_facebook(copy: dict[str, Any], master_prompt: str) -> str:
    rule = "━━━━━━━━━━━━━━"
    parts = [copy["hook"].strip(), "", copy["intro"].strip(), "", "👇 完整 Prompt｜Full Prompt（直接複製）", rule,
             master_prompt.strip(), rule, "", "🎯 設計巧思｜Why it works"]
    for i, item in enumerate(copy["why_it_works"], 1):
        parts.append(f"{i}. {item['clause']} — {item['why']}")
    parts += ["", "🔁 變化玩法｜Variations"]
    parts += [f"• {v}" for v in copy["variations"]]
    if copy.get("english"):
        parts += ["", "🇬🇧 English", copy["english"].strip()]
    parts += ["", copy["cta"].strip(), "", " ".join(copy["hashtags"])]
    return "\n".join(parts) + "\n"


def _font(name: str, size: int):
    from PIL import ImageFont
    candidates = {
        "mono": ["C:/Windows/Fonts/consola.ttf", "C:/Windows/Fonts/msjh.ttc"],
        "cjk": ["C:/Windows/Fonts/msjhbd.ttc", "C:/Windows/Fonts/msjh.ttc"],
    }[name]
    for path in candidates:
        if Path(path).is_file():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def _wrap_px(text: str, font, max_width: int) -> list[str]:
    """依實際像素寬度折行（CJK 全形字不會被低估）；保留段落空行。"""
    lines: list[str] = []
    for para in text.split(NL):
        words = para.split(" ")
        current = ""
        for word in words:
            trial = f"{current} {word}".strip()
            if font.getlength(trial) <= max_width:
                current = trial
                continue
            if current:
                lines.append(current)
            current = ""
            while font.getlength(word) > max_width:  # 超長單字硬切
                cut = len(word)
                while cut > 1 and font.getlength(word[:cut]) > max_width:
                    cut -= 1
                lines.append(word[:cut])
                word = word[cut:]
            current = word
        lines.append(current)
    return lines


def validate_pack_copy(copy: dict[str, Any], slots: list[str]) -> list[str]:
    hints = copy.get("slot_hints") or {}
    missing = [x for x in slots if not str(hints.get(x, "")).strip()]
    return [f"copy.json 的 slot_hints 缺少空格說明：{missing}"] if missing else []


def render_facebook_pack(copy: dict[str, Any], pack: dict[str, Any]) -> str:
    rule = "━━━━━━━━━━━━━━"
    template = pack["versions"][-1]["template"]
    parts = [copy["hook"].strip(), "", copy["intro"].strip(), "",
             "👇 Prompt 模板｜Template（把 <空格> 換成你的題材）", rule, template, rule, "", "🧩 空格說明｜Slots"]
    parts += [f"• <{k}>：{copy['slot_hints'][k]}" for k in pack["slots"]]
    parts += ["", "📝 填空範例｜Example fills（每組都是上面同一個模板）"]
    for fill in pack["fills"]:
        parts += ["", f"【{fill['label']}】"] + [f"<{k}> = {fill['values'][k]}" for k in pack["slots"]]
    parts += ["", "🎯 設計巧思｜Why it works"]
    for i, item in enumerate(copy["why_it_works"], 1):
        parts.append(f"{i}. {item['clause']} — {item['why']}")
    parts += ["", "🔁 變化玩法｜Variations"] + [f"• {v}" for v in copy["variations"]]
    if copy.get("english"):
        parts += ["", "🇬🇧 English", copy["english"].strip()]
    parts += ["", copy["cta"].strip(), "", " ".join(copy["hashtags"])]
    return NL.join(parts) + NL


def pack_card_text(copy: dict[str, Any], pack: dict[str, Any], cover: str) -> str:
    fill = next(f for f in pack["fills"] if f["name"] == cover)
    lines = [pack["versions"][-1]["template"], "", f"Example fill: {fill['name']}"]  # 卡片用等寬字型，不含中文字形
    lines += [f"<{k}> = {fill['values'][k]}" for k in pack["slots"]]
    return NL.join(lines)


def render_prompt_card(master_prompt: str, out_path: Path, *, title: str = "COPY THIS PROMPT｜複製這段 Prompt",
                       brand: str = "AI Art Lab") -> Path:
    """1080x1350 的 Prompt Card：完整 prompt 一字不漏；塞不下就報錯，而不是縮到看不見。"""
    from PIL import Image, ImageDraw

    width, height, margin = 1080, 1350, 72
    img = Image.new("RGB", (width, height), (14, 16, 24))
    draw = ImageDraw.Draw(img)
    for y in range(height):  # 簡單垂直漸層
        shade = int(14 + 22 * y / height)
        draw.line([(0, y), (width, y)], fill=(shade, shade + 2, shade + 14))
    draw.rectangle([margin, 96, margin + 8, 168], fill=(255, 196, 61))
    draw.text((margin + 28, 98), title, font=_font("cjk", 44), fill=(255, 255, 255))
    draw.line([(margin, 200), (width - margin, 200)], fill=(70, 76, 98), width=2)

    body_top, body_bottom = 232, height - 150
    usable = width - 2 * margin
    for size in range(40, 17, -1):
        font = _font("mono", size)
        lines = _wrap_px(master_prompt, font, usable)
        line_height = int(size * 1.45)
        if len(lines) * line_height <= body_bottom - body_top:
            break
    else:
        raise manifest.ManifestError("prompt 太長，Prompt Card 放不下；請精簡 master_prompt。")
    y = body_top
    for line in lines:
        draw.text((margin, y), line, font=font, fill=(226, 232, 255))
        y += line_height
    draw.text((margin, height - 108), f"{brand}  ·  收藏起來，下次直接貼上 / Save it, paste it", font=_font("cjk", 30),
              fill=(255, 196, 61))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)
    return out_path


def group_media(data: dict[str, Any]) -> list[str]:
    """社團圖序：Prompt 卡第一張，其後是與 X 相同的最強 3 張（模板包）或主圖（單圖）。"""
    approved = data["approved"]
    return ["card/prompt_card.png"] + (list(approved[:3]) if data.get("pack") else [approved[0]])


def _apply_groups(directory: Path, data: dict[str, Any], copy: dict[str, Any]) -> str:
    from . import publish
    if not (directory / "card" / "prompt_card.png").is_file():
        raise manifest.ManifestError("缺少 Prompt 卡：請先 compose。")
    text = render_group(copy)
    (directory / "out").mkdir(exist_ok=True)
    (directory / "out" / "group.txt").write_text(text, encoding="utf-8")
    composed = data.setdefault("composed", {})
    for key in publish.GROUPS:
        composed[key] = {"media": group_media(data), "weight": None}
    return text


def compose_groups(directory: Path) -> dict[str, Any]:
    """只加／更新社團版，不碰個人頁與 X 的檔案；已發布過個人頁的貼文也能補發社團。"""
    data = manifest.load(directory)
    manifest.assert_publishable(data)
    copy = data.get("copy")
    if not copy:
        raise manifest.ManifestError("這則貼文還沒有 compose 過（沒有 copy）；請先執行 compose。")
    prior = [r for r in data.get("publish", []) if str(r.get("platform", "")).startswith("fbgroup_")
             and r.get("status") in {"published", "unconfirmed"}]
    if prior:
        raise manifest.ManifestError("社團已有發布（或待確認）收據：不能再改社團文案。")
    text = _apply_groups(directory, data, copy)
    manifest.save(directory, data)
    return {"caption": text, "media": group_media(data)}


def compose(directory: Path) -> dict[str, Any]:
    data = manifest.load(directory)
    manifest.assert_publishable(data)
    if any(r.get("status") in {"published", "unconfirmed"} for r in data.get("publish", [])):
        raise manifest.ManifestError("這則貼文已經發布（或待確認）：不能再 compose／改文案，否則公開內容與紀錄對不上。")
    copy_path = directory / "copy.json"
    if not copy_path.is_file():
        raise manifest.ManifestError(f"缺少 {copy_path}；請先依 skill 撰寫文案。")
    import json
    copy = json.loads(copy_path.read_text(encoding="utf-8"))
    errors = validate_copy(copy)
    if not errors:
        errors = check_model_tags(copy, required_model_tags(data))
    if errors:
        raise manifest.ManifestError("；".join(errors))
    if data.get("pack"):
        pk = data["pack"]
        errors = validate_pack_copy(copy, pk["slots"])
        if errors:
            raise manifest.ManifestError("；".join(errors))
        card = render_prompt_card(pack_card_text(copy, pk, data["approved_variants"][0]),
                                  directory / "card" / "prompt_card.png")
        media = list(data["approved"])
        out = {  # FB：4 張 + 卡片；X 最多 4 張：最強 3 張 + 卡片（模板在卡片上）
            "facebook_profile": {"caption": render_facebook_pack(copy, pk), "media": media + ["card/prompt_card.png"]},
            "twitter": {"caption": render_x(copy), "media": media[:3] + ["card/prompt_card.png"]},
        }
    else:
        card = render_prompt_card(data["master_prompt"], directory / "card" / "prompt_card.png")
        hero = data["approved"][0]
        out = {
            "facebook_profile": {"caption": render_facebook(copy, data["master_prompt"]),
                                 "media": [hero, "card/prompt_card.png"]},
            "twitter": {"caption": render_x(copy), "media": [hero, "card/prompt_card.png"]},
        }
    (directory / "out").mkdir(exist_ok=True)
    (directory / "out" / "facebook.txt").write_text(out["facebook_profile"]["caption"], encoding="utf-8")
    (directory / "out" / "x.txt").write_text(out["twitter"]["caption"], encoding="utf-8")
    data["composed"] = {k: {"media": v["media"], "weight": twitter_weight(v["caption"]) if k == "twitter" else None}
                        for k, v in out.items()}
    data["copy"] = copy
    warning = ""
    try:
        _apply_groups(directory, data, copy)
    except manifest.ManifestError as exc:  # 社團規則不合只影響社團版：個人頁與 X 照常，並清掉過期的社團版
        warning = f"社團版沒有產生：{exc}"
        for key in list(data.get("composed", {})):
            if key.startswith("fbgroup_"):
                del data["composed"][key]
        (directory / "out" / "group.txt").unlink(missing_ok=True)
    manifest.save(directory, data)
    return {"card": str(card), **out, **({"group_warning": warning} if warning else {})}
