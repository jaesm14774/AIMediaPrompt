"""由 copy.json 與已核准的 master_prompt 組出各平台貼文，並把完整 prompt 渲染成可收藏的 Prompt Card。

copy.json 由 Claude 依 daily-post skill 撰寫；這裡只負責「格式化 + 驗證」，不寫創意。
"""
from __future__ import annotations

import re
import tempfile
import unicodedata
from pathlib import Path
from typing import Any

from . import manifest

NL = chr(10)
TWITTER_WEIGHTED_LIMIT = 280
# 與 mediaoverload 的 platform_limits 同一套算法：這些區段算 1，其餘（CJK、emoji）算 2。
_LIGHT_RANGES = ((0x0000, 0x10FF), (0x2000, 0x200D), (0x2010, 0x201F), (0x2032, 0x2037))

# 專案規則：所有中文必須是繁體。用 OpenCC 逐字偵測「簡體專用字」：s2t 與 s2tw 都會改的字才算。
# 只看 s2t 會把臺灣正體的「吃、秘、床、峰、唇、灶、痴、皂、粽」當簡體擋下（2026-12-26 文案的「吃」被擋）。
# 繁簡共用的字（干、后、里…）排除掉以免誤判。沒裝 OpenCC 時退回一小組高頻簡體字。
_SHARED_FORMS = set("干后里台系只松表向周余征准采斗云面几范复岩群")  # 岩：教育部標準字體即作「岩」，OpenCC 會誤判  # 復/复 例外：復、複 才是繁體，故下面把 复 移出
_SHARED_FORMS.discard("复")
# 臺灣照用、但 OpenCC 1.1.1 逐字轉換連 s2tw 都會改的字（秘→祕、唇→脣、皂→皁、占→佔、游→遊…）。
# 各版本的 s2tw 行為不同，所以直接列出來，不靠轉換器判斷。
_SHARED_FORMS |= set("秘唇皂占托伙划游仆")
# 上面放行的單字在這些詞裡其實是簡體（旅遊、策劃、女僕、拜託…），整詞擋下。
_SIMPLIFIED_WORDS = ("旅游", "游玩", "策划", "企划", "划分", "女仆", "仆人", "拜托", "委托",
                     "郊游", "游客", "漫游")
_FALLBACK_SIMPLIFIED = set("这个为与说时们爱关国图网发开对动样点过还没吗见觉话让认头长门问间车东书风飞马鸟鱼鸡龙复")
try:
    from opencc import OpenCC
    _S2T, _S2TW = OpenCC("s2t"), OpenCC("s2tw")
except Exception:  # pragma: no cover - 依環境而定
    _S2T = _S2TW = None

# 使用者規定：貼文 hashtag 必須包含實際用來生圖的模型（觀眾會搜模型名，也是誠實標示）。
MODEL_TAGS = {
    "krea2-turbo": "#Krea2", "nano2": "#NanoBanana2", "nano21": "#NanoBanana2", "nano2.1": "#NanoBanana2",
    "nano-2.1": "#NanoBanana2", "nano-pro": "#NanoBananaPro", "nano2-lite": "#NanoBanana2",
    "nano3": "#NanoBanana3", "nano-3": "#NanoBanana3",
    "image4": "#Imagen4", "imagen4": "#Imagen4",
    "veo-lite": "#Veo3", "veo-lite-lp": "#Veo3", "omni-1.2": "#GeminiOmni", "omni-1.2-flash": "#GeminiOmni",
}


def required_model_tags(data: dict[str, Any]) -> list[str]:
    """由「真正產出發布圖片的 round」的 model 推出必須出現的 hashtag；未知模型直接報錯，不猜。"""
    approved = set(data["approved"]) | {c["file"] for c in data.get("approved_clips") or []}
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
# 模板包（每日流程）走「無字笑點」版型：圖片自己講完笑話，文字只留可複製的模板與填空（使用者 2026-12-10）。
PACK_COPY_KEYS = ("hook", "hashtags", "x_text")
MAX_PACK_HOOK = 40
MAX_MY_TAKE = 60
# 原創性（2026-12-12）：開頭不能是英文（中文或 emoji 先講），英文 Prompt 留在模板區與最後一張卡。
# 個人頁 hook 例外：emoji 起頭時，後面可以接一句很短的英文反應；社團開頭不適用。
HOOK_LATIN_MAX = 0.5
# 一聽就是範本的句子：出現就退回重寫。只放「誰都會寫」的空話，不放使用者自己的口頭禪。
BANNED_PHRASES = ("不看後悔", "史上最強", "絕對不能錯過", "讓我們一起", "震驚", "你一定要知道", "效果驚人", "超乎想像")
RECENT_POSTS_FOR_REPEATS = 5


def twitter_weight(text: str) -> int:
    return sum(1 if any(lo <= ord(c) <= hi for lo, hi in _LIGHT_RANGES) else 2 for c in text)


def find_simplified(text: str) -> list[str]:
    if _S2T is None:
        return sorted({c for c in text if c in _FALLBACK_SIMPLIFIED})
    in_words = {c for word in _SIMPLIFIED_WORDS if word in text for c in word if c in "游划仆托"}
    return sorted(in_words | {c for c in text if "一" <= c <= "鿿" and c not in _SHARED_FORMS
                              and _S2T.convert(c) != c and _S2TW.convert(c) != c})


def latin_share(text: str) -> float:
    """字母裡英文字母的比例（emoji、標點、數字不算）。用來擋「英文先講」的開頭。"""
    latin = sum(1 for c in text if c.isascii() and c.isalpha())
    cjk = sum(1 for c in text if "\u3400" <= c <= "\u9fff")
    return latin / (latin + cjk) if latin + cjk else 0.0


def _has_cjk(text: str) -> bool:
    return any("\u3400" <= c <= "\u9fff" for c in text)


def _group_key(name: str) -> str | None:
    from . import publish
    if name in publish.GROUPS:
        return name
    for key, group in publish.GROUPS.items():
        if name in (group["short"], group["name"], group["id"]):
            return key
    return None


def _one_line_hook_errors(label: str, text: str) -> list[str]:
    errors = []
    if NL in text or len(text) > MAX_PACK_HOOK:
        errors.append(f"{label} 只能一行且 ≤ {MAX_PACK_HOOK} 字")
    if latin_share(text) > HOOK_LATIN_MAX:
        errors.append(f"{label} 不能英文先講：開頭用中文或 emoji，英文 Prompt 留在模板區和最後一張卡")
    return errors


def validate_originality(copy: dict[str, Any], groups: tuple[str, ...] | None = None) -> list[str]:
    """原創性的機械檢查：社團各自的開頭、使用者自己的一句話、範本空話。

    group_hooks（選填）：{社團簡稱或平台鍵: 一行開頭}。寫了就要涵蓋「這一包輪到的社團」（groups；None＝全部社團）、
    彼此不同、也不同於個人頁的 hook；多寫沒輪到的社團沒關係。沒寫時社團沿用個人頁全文（使用者 2026-12-10 的規則）。
    my_take（選填）：使用者自己的一句話（他的反應、他為什麼做這張），一行、要有中文。
    """
    from . import publish
    errors: list[str] = []
    hook = str(copy.get("hook") or "").strip()
    take = str(copy.get("my_take") or "").strip()
    if take and (NL in take or len(take) > MAX_MY_TAKE or not _has_cjk(take)):
        errors.append(f"my_take 只能一行、≤ {MAX_MY_TAKE} 字、要用中文寫（這是你自己的一句話）")
    hooks = copy.get("group_hooks")
    if hooks:
        if not isinstance(hooks, dict):
            return errors + ["group_hooks 要寫成 {社團簡稱: 開頭}"]
        mapped: dict[str, str] = {}
        for name, line in hooks.items():
            key = _group_key(str(name))
            if key is None:
                errors.append(f"group_hooks 裡的社團不在發文名單：{name}")
                continue
            mapped[key] = str(line).strip()
        needed = tuple(publish.GROUPS) if groups is None else groups
        missing = [publish.GROUPS[k]["short"] for k in needed if k not in mapped]
        if missing and len(mapped) == len(hooks):
            scope = "每個社團都要寫" if groups is None else "這一包輪到的社團都要寫"
            errors.append(f"group_hooks {scope}，缺：{'、'.join(missing)}")
        for key, line in mapped.items():
            errors += _one_line_hook_errors(f"group_hooks[{publish.GROUPS[key]['short']}]", line)
        lines = [hook, *mapped.values()]
        if len(set(lines)) != len(lines):
            errors.append("group_hooks 每個社團的開頭要不一樣，也不能跟個人頁的 hook 一樣（同一段話貼四次會被當重複內容）")
    texts = [hook, take, str(copy.get("cta") or ""), str(copy.get("x_text") or "")]
    texts += [str(v) for v in (hooks.values() if isinstance(hooks, dict) else [])]
    used = sorted({p for p in BANNED_PHRASES if any(p in t for t in texts)})
    if used:
        errors.append(f"出現範本空話，請用自己的話重寫：{'、'.join(used)}")
    return errors


def repeated_lines(copy: dict[str, Any], directory: Path, root: Path | None = None) -> list[str]:
    """跟最近幾則貼文一字不差的文案行（hook／cta 每一行）。只提醒、不擋：審核訊息會列出來。"""
    root = root or directory.parent
    mine = [str(copy.get("hook") or "")] + str(copy.get("cta") or "").split(NL)
    mine = [line.strip() for line in mine if len(line.strip()) >= 6]
    seen: set[str] = set()
    others = sorted((p for p in root.glob("*/post.json") if p.parent != directory), reverse=True)
    for path in others[:RECENT_POSTS_FOR_REPEATS]:
        try:
            old = manifest.load(path.parent).get("copy") or {}
        except Exception:  # noqa: BLE001 — 壞掉的舊貼文不影響這次 compose
            continue
        seen.update(line.strip() for line in [str(old.get("hook") or "")] + str(old.get("cta") or "").split(NL))
    return [line for line in mine if line in seen]


def validate_copy(copy: dict[str, Any], *, pack: bool = False, groups: tuple[str, ...] | None = None) -> list[str]:
    errors: list[str] = []
    for key in (PACK_COPY_KEYS if pack else REQUIRED_COPY_KEYS):
        if not copy.get(key):
            errors.append(f"copy.json 缺少欄位：{key}")
    if errors:
        return errors
    if pack:
        hook = str(copy["hook"]).strip()
        if NL in hook or len(hook) > MAX_PACK_HOOK:
            errors.append(f"hook 只能一行且 ≤ {MAX_PACK_HOOK} 字：笑點由圖片講，文字越少越好")
        emoji_first = unicodedata.category(hook[:1] or " ") == "So"
        if latin_share(hook) > HOOK_LATIN_MAX and not emoji_first:
            errors.append("hook 不能英文先講：開頭用中文或 emoji，英文 Prompt 留在模板區和最後一張卡")
        errors += validate_originality(copy, groups)
    elif len(copy["why_it_works"]) < 3:
        errors.append("why_it_works 至少 3 點（設計巧思是收藏率的來源）")
    tags = copy["hashtags"]
    if not 3 <= len(tags) <= 6 or any(not str(t).startswith("#") for t in tags):
        errors.append("hashtags 需 3-6 個且以 # 開頭")
    flat = "\n".join(str(v) for v in copy.values() if isinstance(v, (str, int, float)))
    if isinstance(copy.get("group_hooks"), dict):
        flat += "\n" + "\n".join(str(v) for v in copy["group_hooks"].values())
    flat += "\n".join(str(x) for x in copy.get("why_it_works", [])) + "\n".join(str(x) for x in copy.get("variations", []))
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


def render_group(profile_caption: str, opening: str | None = None) -> str:
    """社團貼文 = 個人專頁全文（使用者 2026-12-10：提示詞直接放內文）。

    opening：這個社團自己的一行開頭（copy.json 的 group_hooks），換掉第一行；其餘內容（模板、填空、圖序）不變，
    完整 Prompt 仍在內文。社團禁止連結／網址。
    """
    text = profile_caption
    if opening:
        rest = profile_caption.split(NL, 1)
        text = opening.strip() + (NL + rest[1] if len(rest) > 1 else NL)
    if _LINK_RE.search(text):
        raise manifest.ManifestError("社團禁止連結／網址：請移除文案中的連結。")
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


def render_facebook_pack(copy: dict[str, Any], pack: dict[str, Any]) -> str:
    """一行鉤子 → 模板 → 填空 →（選填）一行收尾 → hashtag。說明文字刻意不放：笑點在圖裡。

    影片包多一段動作模板：① 生起始圖 → ② 把那張圖拿去做影片（image-to-video）。
    """
    rule = "━━━━━━━━━━━━━━"
    template = pack["versions"][-1]["template"]
    motion = pack.get("motion")
    if motion:
        parts = [copy["hook"].strip(), "", "👇 ① 圖片模板｜Image template（AI 生成｜AI-generated）", rule, template, rule,
                 "", "🎬 ② 影片模板｜Video template（image-to-video）", rule, motion[-1]["template"], rule]
    else:
        parts = [copy["hook"].strip(), "", "👇 Prompt 模板｜Template（AI 生成｜AI-generated）", rule, template, rule]
    if str(copy.get("my_take") or "").strip():  # 自己的一句話緊接在開頭下面：讀者先看到人，再看到模板
        parts[1:1] = [copy["my_take"].strip()]
    for fill in pack["fills"]:
        parts += ["", f"【{fill['label']}】"] + [f"<{k}> = {fill['values'][k]}" for k in pack["slots"]]
        if motion:  # 影片專屬填空接在同一組下面，讀者一組填完圖和影片
            parts += [f"<{k}> = {v}" for k, v in fill.get("motion_values", {}).items()]
    if str(copy.get("cta") or "").strip():
        parts += ["", copy["cta"].strip()]
    parts += ["", " ".join(copy["hashtags"])]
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


PROMPT_CARD = "card/prompt_card.png"
GROUP_CARD = "card/group_card.png"
_SLOT_SPLIT = re.compile(r"(<[a-z][a-z0-9_]*>)")
_SLOT_COLORS = ((255, 196, 61), (120, 220, 170), (130, 170, 255), (255, 140, 170), (200, 160, 255), (255, 170, 90))
GROUP_CARD_MAX_THUMB = 208


def _flow_template(draw, text: str, font, x0: int, y: int, max_width: int, line_height: int,
                   colors: dict[str, tuple[int, int, int]]) -> int:
    """逐字排版模板：<slot> 用該空格的顏色塗底。draw=None 只量高度。回傳下一行的 y。"""
    space = font.getlength(" ")
    for para in text.split(NL):
        x = x0
        for word in para.split(" "):
            pieces = [p for p in _SLOT_SPLIT.split(word) if p]
            width = sum(font.getlength(p) for p in pieces)
            if x > x0 and x + width > x0 + max_width:
                x, y = x0, y + line_height
            for piece in pieces:
                w = font.getlength(piece)
                slot = _SLOT_SPLIT.fullmatch(piece)
                if draw is not None:
                    if slot:
                        draw.rounded_rectangle([x - 4, y - 2, x + w + 4, y + line_height - 8], radius=8,
                                               fill=colors.get(piece[1:-1], (255, 255, 255)))
                        draw.text((x, y), piece, font=font, fill=(14, 16, 24))
                    else:
                        draw.text((x, y), piece, font=font, fill=(226, 232, 255))
                x += w
            x += space
        y += line_height
    return y


def _card_label(fill: dict[str, Any]) -> str:
    """卡上的字型沒有 emoji 字形（會變方框）：標籤只留文字，emoji 留在貼文內文；純 emoji 標籤改用填空的 name。"""
    text = "".join(c for c in str(fill["label"]) if unicodedata.category(c) not in {"So", "Cs", "Cf", "Mn", "Me"}
                   and not "\U0001F3FB" <= c <= "\U0001F3FF").strip()  # 膚色修飾符是 Sk，不在上面的分類裡
    return text if any(c.isalnum() for c in text) else str(fill["name"])


def render_group_card(data: dict[str, Any], directory: Path, out_path: Path, *, brand: str = "AI Art Lab") -> Path:
    """社團專用圖解卡（1080x1350）：模板的空格上色 → 每張圖與它的填空值對照。

    純程式繪製、沒有時間戳或亂數，同樣的包永遠畫出同樣的位元組。圖解多出來的是「公式怎麼套」這層新資訊，
    不是把已發的圖再貼一次。放不下就報錯（只影響社團版），不縮到看不見。
    """
    from PIL import Image, ImageDraw, ImageOps

    pk = data["pack"]
    template = pk["versions"][-1]["template"]
    colors = {slot: _SLOT_COLORS[i % len(_SLOT_COLORS)] for i, slot in enumerate(pk["slots"])}
    fills = {f["name"]: f for f in pk["fills"]}
    rows = [(name, fills[name], file) for name, file in zip(data["approved_variants"], data["approved"]) if name in fills]
    if not rows:
        raise manifest.ManifestError("沒有可對照的填空：圖解卡畫不出來。")

    width, height, margin = 1080, 1350, 72
    img = Image.new("RGB", (width, height), (14, 16, 24))
    draw = ImageDraw.Draw(img)
    for y in range(height):
        shade = int(14 + 22 * y / height)
        draw.line([(0, y), (width, y)], fill=(shade, shade + 2, shade + 14))
    draw.rectangle([margin, 96, margin + 8, 168], fill=(255, 196, 61))
    draw.text((margin + 28, 98), "公式拆解｜How this prompt works", font=_font("cjk", 44), fill=(255, 255, 255))
    draw.line([(margin, 200), (width - margin, 200)], fill=(70, 76, 98), width=2)

    usable = width - 2 * margin
    top, template_bottom = 224, 224 + 330
    for size in range(30, 17, -1):
        font = _font("mono", size)
        line_height = int(size * 1.5)
        if _flow_template(None, template, font, margin, top, usable, line_height, colors) <= template_bottom:
            break
    else:
        raise manifest.ManifestError("模板太長，圖解卡放不下；請精簡模板。")
    y = _flow_template(draw, template, font, margin, top, usable, line_height, colors) + 8
    draw.line([(margin, y + 6), (width - margin, y + 6)], fill=(70, 76, 98), width=2)
    y += 24

    thumb_col = int(GROUP_CARD_MAX_THUMB * 0.75)
    text_x = margin + thumb_col + 28
    body_bottom = height - 130
    pitch = min((body_bottom - y) // len(rows), GROUP_CARD_MAX_THUMB + 16)
    for value_size, line_h, label_h, label_size in ((24, 30, 42, 28), (21, 26, 36, 25), (18, 23, 31, 22)):  # 填空多就縮字
        value_font, label_font = _font("mono", value_size), _font("cjk", label_size)
        text_h = max(label_h + sum(line_h * len(_wrap_px(f"<{slot}> = {fill['values'][slot]}", value_font,
                                                          width - margin - text_x)) for slot in pk["slots"])
                     for _, fill, _ in rows)
        if pitch >= text_h + 12:
            break
    else:
        raise manifest.ManifestError("填空太多或太長，圖解卡放不下；請精簡填空。")
    thumb_h = pitch - 16
    thumb_w = int(thumb_h * 0.75)
    badge = _font("cjk", 26)
    for i, (_, fill, file) in enumerate(rows, 1):
        try:
            with Image.open(directory / file) as src:
                thumb = ImageOps.fit(src.convert("RGB"), (thumb_w, thumb_h), Image.LANCZOS)
        except Exception:  # noqa: BLE001 — 縮圖失敗就留空框，不讓圖解卡整張畫不出來
            thumb = Image.new("RGB", (thumb_w, thumb_h), (40, 44, 60))
        img.paste(thumb, (margin, y))
        draw.ellipse([margin + 6, y + 6, margin + 42, y + 42], fill=(255, 196, 61))
        draw.text((margin + 24, y + 24), str(i), font=badge, fill=(14, 16, 24), anchor="mm")
        draw.text((text_x, y), _card_label(fill), font=label_font, fill=(255, 255, 255))
        ty = y + label_h
        for slot in pk["slots"]:
            for line in _wrap_px(f"<{slot}> = {fill['values'][slot]}", value_font, width - margin - text_x):
                draw.text((text_x, ty), line, font=value_font, fill=colors[slot])
                ty += line_h
        y += pitch
    draw.text((margin, height - 96), f"{brand}  ·  換掉上色的空格，同一個模板長出不同畫面", font=_font("cjk", 28),
              fill=(255, 196, 61))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)
    return out_path


def check_group_card_fits(pk: dict[str, Any]) -> None:
    """建包、改模板、改填空時就試畫一次圖解卡。等到 compose 才發現放不下，圖都生完了，
    那一包只能放棄社團版（2026-12-23 噴嚏包）。用全部填空試畫，沒有圖的格子畫空框。"""
    names = [f["name"] for f in pk["fills"]]
    probe = {"pack": pk, "approved_variants": names, "approved": ["missing"] * len(names)}
    with tempfile.TemporaryDirectory() as tmp:
        render_group_card(probe, Path(tmp), Path(tmp) / "fit.png")


def group_media(data: dict[str, Any]) -> list[str]:
    """社團圖序與個人專頁相同（圖片在前），但最後一張換成社團專用圖解卡（若有）；不重複貼一次同一張 Prompt 卡。"""
    media = list(data["composed"]["facebook_profile"]["media"])
    if data.get("group_card"):
        media = [data["group_card"] if m == PROMPT_CARD else m for m in media]
    return media


def group_openings(copy: dict[str, Any]) -> dict[str, str]:
    """copy.json 的 group_hooks 換成 {平台鍵: 開頭}；沒寫就是空的（社團沿用個人頁全文）。"""
    hooks = copy.get("group_hooks") or {}
    return {key: str(line).strip() for name, line in hooks.items() if (key := _group_key(str(name)))}


def group_caption_path(directory: Path, platform: str) -> Path:
    """有各社團自己的版本就用 out/<平台鍵>.txt，否則用共用的 out/group.txt（舊貼文）。"""
    own = directory / "out" / f"{platform}.txt"
    return own if own.is_file() else directory / "out" / "group.txt"


def _clear_group_files(directory: Path) -> None:
    from . import publish
    for key in publish.GROUPS:
        (directory / "out" / f"{key}.txt").unlink(missing_ok=True)
    (directory / "out" / "group.txt").unlink(missing_ok=True)
    (directory / "out" / "groups_review.txt").unlink(missing_ok=True)


def _apply_groups(directory: Path, data: dict[str, Any]) -> str:
    """輪到的社團（publish.select_groups，存在 data["group_rotation"]）放進 composed；其餘社團放進 composed_extra，
    只有審核者在 Discord 按「全發」才會併進去發（使用者 2026-12-30）。"""
    from . import publish
    profile = directory / "out" / "facebook.txt"
    if not profile.is_file() or "facebook_profile" not in (data.get("composed") or {}):
        raise manifest.ManifestError("缺少個人專頁版本：請先 compose。")
    chosen = publish.select_groups(directory, data)
    if not chosen:
        raise manifest.ManifestError("沒有設定任何社團：不產生社團版。")
    data["group_rotation"] = list(chosen)  # 先記下：圖解卡畫失敗時下次 compose 也不會換社團
    base = profile.read_text(encoding="utf-8")
    openings = group_openings(data.get("copy") or {})
    extra = [key for key in publish.GROUPS if key not in chosen]
    texts = {key: render_group(base, openings.get(key)) for key in chosen}
    if openings and not all(openings.get(key) for key in publish.GROUPS):
        extra = []  # 有各社團開頭時，全發要四個都寫（重複的開頭 validate_copy 已擋）；缺的社團不能拿個人頁原文去貼
    try:  # 全發用的其他社團版有問題，只是少了「全發」按鈕，不能連累輪到的社團
        texts |= {key: render_group(base, openings.get(key)) for key in extra}
    except manifest.ManifestError:
        extra = []
    texts = {key: texts[key] for key in publish.GROUPS if key in texts}
    pk = data.get("pack")
    data.pop("group_card", None)
    if pk and not pk.get("motion"):  # 圖片包：社團多一張「公式怎麼套」的圖解卡，取代重複的 Prompt 卡
        try:
            render_group_card(data, directory, directory / GROUP_CARD)
        except manifest.ManifestError:
            raise
        except Exception as exc:  # noqa: BLE001 — 繪圖的任何錯誤只影響社團版，個人頁與 X 照常
            raise manifest.ManifestError(f"社團圖解卡畫不出來：{exc}") from exc
        data["group_card"] = GROUP_CARD
    _clear_group_files(directory)
    for key in [k for k in data["composed"] if k.startswith("fbgroup_")]:
        del data["composed"][key]  # 上一次挑到、這次沒輪到的社團不能留著
    data.pop("composed_extra", None)
    data.pop("group_scope", None)
    if openings:  # 各社團自己的開頭：每個社團一個檔；審核用一個合併檔（Discord 附件上限 10 個）
        review = []
        for key, text in texts.items():
            (directory / "out" / f"{key}.txt").write_text(text, encoding="utf-8")
            only_all = "（只有按「全發」才會發）" if key in extra else ""
            review += [f"===== {publish.GROUPS[key]['short']}{only_all} =====", text]
        (directory / "out" / "groups_review.txt").write_text(NL.join(review), encoding="utf-8")
    else:
        (directory / "out" / "group.txt").write_text(next(iter(texts.values())), encoding="utf-8")
    for key in chosen:
        data["composed"][key] = {"media": group_media(data), "weight": None}
    if extra:
        data["composed_extra"] = {key: {"media": group_media(data), "weight": None} for key in extra}
    return NL.join(texts[key] for key in chosen) if openings else texts[chosen[0]]


def compose_groups(directory: Path) -> dict[str, Any]:
    """只加／更新社團版，不碰個人頁與 X 的檔案；已發布過個人頁的貼文也能補發社團。"""
    data = manifest.load(directory)
    manifest.assert_publishable(data)
    prior = [r for r in data.get("publish", []) if str(r.get("platform", "")).startswith("fbgroup_")
             and r.get("status") in {"published", "unconfirmed"}]
    if prior:
        raise manifest.ManifestError("社團已有發布（或待確認）收據：不能再改社團文案。")
    if any(not item.get("done") for item in data.get("group_schedule", [])):
        raise manifest.ManifestError("社團已在排程中（核准時定案）：不能再改社團文案，否則指紋不符、排程會被擋住。")
    if data.get("group_scope") and any(r.get("status") in {"published", "unconfirmed"} for r in data.get("publish", [])):
        raise manifest.ManifestError("這一包核准了全發且已有發布收據：社團版定案，重新送審只會重試沒發出的社團。")
    copy_path = directory / "copy.json"
    if copy_path.is_file():  # 只吃 copy.json 裡社團用的欄位（group_hooks）；個人頁與 X 不動
        import json
        fresh = json.loads(copy_path.read_text(encoding="utf-8"))
        merged = {**(data.get("copy") or {}), "group_hooks": fresh.get("group_hooks")}
        from . import publish
        errors = validate_originality(merged, publish.select_groups(directory, data))
        if errors:
            raise manifest.ManifestError("；".join(errors))
        data["copy"] = {k: v for k, v in merged.items() if v is not None}
    text = _apply_groups(directory, data)
    data.pop("group_warning", None)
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
    from . import publish
    errors = validate_copy(copy, pack=bool(data.get("pack")), groups=publish.select_groups(directory, data))
    if not errors:
        errors = check_model_tags(copy, required_model_tags(data))
    if errors:
        raise manifest.ManifestError("；".join(errors))
    card = None
    if data.get("pack"):
        pk = data["pack"]
        if pk.get("motion"):  # 影片包：只發影片（模板在 FB 內文）。X 影片和圖片混放未驗證，不冒半套發布的風險
            fb_media = x_media = [data["video"]["file"]]
        else:  # FB：4 張 + 卡片；X 最多 4 張：最強 3 張 + 卡片（模板在卡片上）
            card = render_prompt_card(pack_card_text(copy, pk, data["approved_variants"][0]),
                                      directory / "card" / "prompt_card.png")
            media = list(data["approved"])
            fb_media = media + ["card/prompt_card.png"]
            x_media = media[:3] + ["card/prompt_card.png"]
        out = {
            "facebook_profile": {"caption": render_facebook_pack(copy, pk), "media": fb_media},
            "twitter": {"caption": render_x(copy), "media": x_media},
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
    publish.drop_unsent_approval(data)  # 內容換了，舊核准排的社團一併作廢
    repeats = repeated_lines(copy, directory)
    if repeats:  # 只提醒：跟最近貼文一字不差的句子，審核時看得到
        data["repeat_warning"] = f"這幾句跟最近的貼文一模一樣，建議換成自己的話：{'／'.join(repeats)}"
    else:
        data.pop("repeat_warning", None)
    warning = ""
    data.pop("group_warning", None)
    try:
        _apply_groups(directory, data)
    except manifest.ManifestError as exc:  # 社團規則不合只影響社團版：個人頁與 X 照常，並清掉過期的社團版
        warning = f"社團版沒有產生：{exc}"
        for key in list(data.get("composed", {})):
            if key.startswith("fbgroup_"):
                del data["composed"][key]
        data.pop("composed_extra", None)
        _clear_group_files(directory)
        data["group_warning"] = warning  # 排程跑時沒人看 CLI 輸出：審核訊息會讀這個欄位
    manifest.save(directory, data)
    return {"card": str(card) if card else None, **out, **({"group_warning": warning} if warning else {})}
