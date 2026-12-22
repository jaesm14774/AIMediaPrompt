"""風格配方庫（data/inspiration/styles.json）：每天挑一個沒用過的風格，輪替不重複。

只做四件事：讀配方、從舊貼文的特色卡推回「用的是哪個配方」、挑今天的候選、印成簡報段落。
純函式、不碰網路也不改任何工作區檔案，所以 inspiration_brief 與測試都能直接用。

為什麼不在特色卡加 `style` 欄位：pack.check_signature 只留固定六個 key；配方的 medium 本來就要逐字寫進模板，
用它反推就夠了（match 是小寫子字串），不必動 pack 的資料結構。

版型（layouts）是另一條軸：整張圖怎麼排。它不從舊貼文推回來（framing 每包都會依概念改寫，認不準），
所以只做兩件簡單的事：印近幾包 framing 的原文給選題的人看，並每天沿清單等距取幾個當候選。
framing 本身就是風格一部分的配方（locked_framing）不配版型。
版型是範本、不是限制（使用者 2026-12-19）：試做過的有 tried_in（指到成品圖，先看再寫模板），沒試做過的老實標「待試」；
framing_alt 是試做後想到、尚未驗證的改寫。程式不強制任何一個，只負責把這些印進簡報。
"""
from __future__ import annotations

import json
import random
from datetime import date
from pathlib import Path
from typing import Any

STYLES_FILE = Path(__file__).resolve().parents[2] / "data" / "inspiration" / "styles.json"
RECENT_PACKS = 7     # 近幾包算「剛用過」，這些配方今天不建議
SPACED_FAMILIES = 2  # 最近這幾包用過的「家族」也盡量避開（同家族長得太像）
PICKS = 3            # 每天給幾個風格候選
LAYOUT_PICKS = 4     # 每天給幾個版型候選
SAFE_STATUSES = ("proven", "tried")  # 看過成品的配方；其餘（untested）是探索
SIGNATURE_FIELDS = ("medium", "palette", "light", "framing", "anchor")
STATE_LABEL = {
    "proven": "已有發布紀錄",
    "tried": "生過圖、還沒有成功發布的貼文（成品可直接看）",
    "untested": "待試（第一次用，先生 1 張看手感）",
}


def load(path: Path = STYLES_FILE) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def infer(signature: dict[str, Any] | None, library: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """由特色卡的 medium 推回配方；比對 match 關鍵字（小寫子字串），命中最多的勝，同分取檔案裡較前面的。
    也會比對 legacy（模型預設味）；都沒命中回 None。"""
    if not isinstance(signature, dict):
        return None
    library = load() if library is None else library
    text = str(signature.get("medium") or "").lower()
    best, best_score = None, 0
    for entry in [*library["styles"], *library.get("legacy", [])]:
        score = sum(1 for kw in entry.get("match", []) if kw.lower() in text)
        if score > best_score:
            best, best_score = entry, score
    return best


def recent_usage(posts: list[dict[str, Any]], library: dict[str, Any] | None = None,
                 n: int | None = RECENT_PACKS) -> list[dict[str, Any]]:
    """依資料夾名（日期開頭）排序的各包風格；有特色卡的才算。連續同一風格的只算一包（重做版 -v2、-v3 就是這樣），
    保留最新那包。認不出風格的（style=None）不合併，也不會被當成某個配方。n=None 回全部。"""
    library = load() if library is None else library
    rows: list[dict[str, Any]] = []
    for post in sorted(posts, key=lambda p: str(p.get("dir", ""))):
        pack = post.get("pack")
        signature = pack.get("signature") if isinstance(pack, dict) else None
        if not isinstance(signature, dict) or not signature:
            continue  # 沒有特色卡（舊貼文）或格式不對：不算一包風格
        entry = infer(signature, library)
        medium = str(signature.get("medium") or "").strip()
        row = {"dir": post.get("dir", ""), "title": post.get("title", ""),
               "style": entry["id"] if entry else None,
               "zh": entry["zh"] if entry else f"（未歸類：{medium[:40] or '沒寫畫材'}）",
               "legacy": bool(entry and "family" not in entry),
               "review": (post.get("review") or {}).get("status")}
        if rows and row["style"] is not None and rows[-1]["style"] == row["style"]:
            rows[-1] = row  # 同一風格的重做版：保留最新的那包
        else:
            rows.append(row)
    return rows if n is None else rows[-n:]


def live_status(posts: list[dict[str, Any]], library: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """依貼文實況補正配方狀態：發布過就是 proven、生過圖就是 tried，並附上資料夾。只升不降，也不寫回檔案。
    styles.json 的狀態靠人維護，排程發完文不會有人去改；沒有這層，已發布的風格會一直被當成待試。"""
    out = {s["id"]: {"status": s["status"], "proven_in": list(s.get("proven_in", [])),
                     "drafted_in": list(s.get("drafted_in", []))} for s in library["styles"]}
    for post in posts:
        pack = post.get("pack")
        entry = infer(pack.get("signature") if isinstance(pack, dict) else None, library)
        live = out.get(entry["id"]) if entry else None
        if live is None:
            continue
        folder = str(post.get("dir", ""))
        if (post.get("review") or {}).get("status") == "published":
            live["status"] = "proven"
            key = "proven_in"
        elif any(r.get("kind") == "image" for r in post.get("rounds") or []):
            if live["status"] == "untested":
                live["status"] = "tried"
            key = "drafted_in"
        else:
            continue
        if folder and folder not in live[key]:
            live[key].append(folder)
    for s in library["styles"]:  # 已有發布成品的風格只推薦成品：被退回的草稿不能當「看成品」的範本
        if out[s["id"]]["status"] == "proven":
            out[s["id"]]["drafted_in"] = list(s.get("drafted_in", []))
    return out


def suggest(posts: list[dict[str, Any]], today: date, library: dict[str, Any] | None = None,
            k: int = PICKS, recent: int = RECENT_PACKS, proven_only: bool = False) -> list[dict[str, Any]]:
    """今天的風格候選：近 `recent` 包沒用過、家族彼此不同；從沒用過的優先，其次是隔最久的。
    探索與穩定兼顧：待試的與看過成品的（proven／tried）交錯排，k=3 時是 2 個待試 + 1 個看過成品的。
    同一天的結果固定（用日期當亂數種子）；有 months 的配方只在那幾個月出現。"""
    library = load() if library is None else library
    live = live_status(posts, library)
    library = {**library, "styles": [{**s, **live[s["id"]]} for s in library["styles"]]}
    usage = recent_usage(posts, library, None)
    ago = {row["style"]: len(usage) - 1 - i for i, row in enumerate(usage) if row["style"]}  # 越小越近
    just_used = {row["style"] for row in usage[-recent:]}
    families = {s["id"]: s["family"] for s in library["styles"]}
    near_families = {families[row["style"]] for row in usage[-SPACED_FAMILIES:] if row["style"] in families}
    rng = random.Random(today.toordinal())
    tiebreak = {s["id"]: rng.random() for s in library["styles"]}

    pool = [s for s in library["styles"]
            if s["id"] not in just_used
            and (not s.get("months") or today.month in s["months"])
            and (not proven_only or s["status"] == "proven")]
    pool.sort(key=lambda s: (s["id"] in ago, -ago.get(s["id"], 0), tiebreak[s["id"]]))
    sources = {"fresh": [s for s in pool if s["status"] not in SAFE_STATUSES],
               "safe": [s for s in pool if s["status"] in SAFE_STATUSES]}

    picks: list[dict[str, Any]] = []

    def fits(s: dict[str, Any], relax: bool) -> bool:
        return (all(p["id"] != s["id"] and p["family"] != s["family"] for p in picks)
                and (relax or s["family"] not in near_families))

    for relax in (False, True):  # 先避開最近用過的家族；不夠才放寬
        for want in ["fresh", "safe"] * k:
            if len(picks) >= k:
                break
            other = "safe" if want == "fresh" else "fresh"
            for src in (want, other):
                s = next((c for c in sources[src] if fits(c, relax)), None)
                if s:
                    picks.append({**s, "_ago": ago.get(s["id"])})
                    break
    return picks


def render_section(posts: list[dict[str, Any]], today: date, library: dict[str, Any] | None = None) -> list[str]:
    """簡報的「風格輪替」段落（Markdown 行）。"""
    library = load() if library is None else library
    L = ["## 3b. 風格輪替 / Style rotation（每天一個新風格；規則見 `.claude/skills/daily-post/style-bible.md`）", ""]
    rows = recent_usage(posts, library)
    L.append(f"**近 {RECENT_PACKS} 包用的風格（這些今天不選）：**")
    for r in rows:
        mark = "　⚠️ 模型預設味，要用就改成有設計的材質與配色" if r["legacy"] else ""
        L.append(f"- {r['dir'][5:10]} {r['title']} → {r['zh']}" + (f"（`{r['style']}`）" if r["style"] else "") + mark)
    if not rows:
        L.append("- 還沒有帶特色卡的貼文，從下面任選。")
    picks = suggest(posts, today, library)
    L += ["", f"**今日 {len(picks)} 個候選（近 {RECENT_PACKS} 包沒用過、家族各不同；待試與看過成品的各佔一部分）：**", ""]
    for i, s in enumerate(picks, 1):
        L.append(f"{i}. **{s['zh']}** `{s['id']}`｜家族 {s['family']}｜{STATE_LABEL.get(s['status'], s['status'])}")
        L.append(f"   - 長相：{s['look']}")
        L.append(f"   - 適合：{s['suits']}　避開：{s['avoid']}")
        if s.get("checks"):
            L.append("   - 驗收點（附給審核者寫 finish 的 notes，不是新門檻）：" + "；".join(s["checks"]))
        for field in SIGNATURE_FIELDS:
            L.append(f"   - {field}: {s[field]}")
        if s.get("palette_alts"):
            L.append("   - 換色票（同配方不同色）：" + " ／ ".join(s["palette_alts"]))
        if is_locked(s):
            L.append("   - 🔒 構圖鎖定：framing 是這個風格的一部分，照上面那行寫，不配 3c 的版型")
        elif library.get("layouts"):
            L.append("   - 構圖可換：從 3c 挑一個版型，用它的 framing 取代上面那行（逐字寫進模板與特色卡）")
        refs = [*s.get("proven_in", []), *s.get("drafted_in", [])]
        if refs:
            L.append("   - 看成品（先看再寫模板）：" + "、".join(f"`Daily/{d}/media/`" for d in refs))
        L.append("")
    L.append("> 先選公式（機制），再從候選挑最搭的風格。medium／palette／light 逐字寫進模板與特色卡；"
             "framing：構圖可換的風格用 3c 的版型取代，鎖定的照配方；anchor 依概念微調（仍要逐字寫進模板）。"
             "同一個配方可以換 palette_alts 的色票。")
    L.append("")
    return L


# ── 版型 ──────────────────────────────────────────────────────

def is_locked(style: dict[str, Any]) -> bool:
    """framing 本身就是這個風格的一部分（照相館的合照、黏土的黑底特寫）：不配自由版型。"""
    return bool(style.get("locked_framing"))


def layout_picks(today: date, library: dict[str, Any] | None = None, k: int = LAYOUT_PICKS) -> list[dict[str, Any]]:
    """今天的版型候選：不看歷史，沿清單等距取 k 個，每天往後移一格。
    同一天結果固定、k 個一定各不相同、每個版型大約每 n/k 天出現一次；清單長度 n ≥ 2k 時相鄰兩天完全不重複
    （n 太短就會重疊，真實清單由測試守住）。清單的順序是刻意排的（相隔 n/k 格的版型長得不一樣）。"""
    layouts = (load() if library is None else library).get("layouts") or []
    n = len(layouts)
    if n == 0:
        return []
    k = max(1, min(k, n))
    step = max(1, n // k)
    base = today.toordinal() % n
    return [layouts[(base + j * step) % n] for j in range(k)]


def recent_framings(posts: list[dict[str, Any]], n: int = RECENT_PACKS) -> list[dict[str, str]]:
    """近 n 包特色卡裡 framing 的原文（依資料夾名排序；沒有特色卡或沒寫 framing 的略過；連續相同的只留一筆）。
    pack-init 強制特色卡六項都要寫，所以有特色卡就有 framing，這裡的 n 包和 recent_usage 的 n 包是同一批。
    只給人看、不拿來推論：framing 每包都會被改寫，用關鍵字認版型很不準。"""
    rows: list[dict[str, str]] = []
    for post in sorted(posts, key=lambda p: str(p.get("dir", ""))):
        pack = post.get("pack")
        signature = pack.get("signature") if isinstance(pack, dict) else None
        framing = str(signature.get("framing") or "").strip() if isinstance(signature, dict) else ""
        if not framing:
            continue
        row = {"dir": str(post.get("dir", "")), "title": str(post.get("title", "")), "framing": framing}
        if rows and rows[-1]["framing"] == framing:
            rows[-1] = row
        else:
            rows.append(row)
    return rows[-n:]


def layout_sample_line(layout: dict[str, Any]) -> str:
    """版型的試做狀態一行：有 tried_in 就指到成品圖（先看再寫模板）；沒有就老實說沒試做過。
    不檢查檔案在不在：圖片不進 git，和配方的 proven_in／drafted_in 一樣。"""
    folders = [str(d).strip() for d in layout.get("tried_in") or [] if str(d).strip()]
    if not folders:
        return "待試：沒有試做圖，第一次用先生 1 張看手感，生不出來就換下一個"
    line = "看成品（先看再寫模板；圖片不進 git）：" + "、".join(f"`Daily/{d}/media/{layout['id']}.png`" for d in folders)
    return line + ("（這張是原句 framing 的結果，不是改寫的）" if layout.get("framing_alt") else "")


def render_layout_section(posts: list[dict[str, Any]], today: date, library: dict[str, Any] | None = None) -> list[str]:
    """簡報的「版型」段落（Markdown 行）：近幾包的排法原文 + 今天的版型候選。"""
    library = load() if library is None else library
    L = ["## 3c. 版型 / Layout（整張圖怎麼排也要設計；規則見 `.claude/skills/daily-post/style-bible.md` 第五節）", ""]
    rows = recent_framings(posts)
    L.append(f"**近 {RECENT_PACKS} 包用的 framing 原文（今天不要再用同一種排法；全是「置中、正面」就是沒設計）：**")
    for r in rows:
        shown = r["framing"] if len(r["framing"]) <= 200 else r["framing"][:200] + "…"
        L.append(f"- {r['dir'][5:10]} {r['title']} → {shown}")
    if not rows:
        L.append("- 還沒有帶 framing 的貼文，從下面任選。")
    picks = layout_picks(today, library)
    if not picks:
        return L + ["", "- 版型庫是空的（`data/inspiration/styles.json` 沒有 layouts）。", ""]
    L += ["", f"**今日 {len(picks)} 個版型候選（沿清單等距取、每天往後移一格；這些是範本、不是限制，任選一個、依概念微調或自己設計都可以）：**", ""]
    for i, s in enumerate(picks, 1):
        L.append(f"{i}. **{s['zh']}** `{s['id']}`")
        L.append(f"   - 看圖：{s['look']}")
        L.append(f"   - framing（逐字寫進模板與特色卡）: {s['framing']}")
        if s.get("framing_alt"):
            L.append(f"   - 可試的改寫（試做後想到、尚未驗證；選它就先生 1 張看手感）: {s['framing_alt']}")
        L.append(f"   - 視線：{s['eye_path']}　重點色：{s['accent']}")
        L.append(f"   - 適合：{s['suits']}　避開：{s['avoid']}")
        L.append("   - 驗收點（附給審核者寫 finish 的 notes，不是新門檻）：" + "；".join(s["checks"]))
        L.append(f"   - {layout_sample_line(s)}")
        L.append("")
    L.append("> 只有「構圖可換」的風格才配版型，鎖定構圖的風格照自己的 framing。版型是範本、不是限制：挑哪個都行，"
             "也可以微調 framing 或自己設計一個說得出視線怎麼走的排法，只要逐字寫進模板與特色卡。"
             "四張共用同一個 framing（模板逐字寫死），相機位置相同本來就是公式的一部分；想要變化放在空格（主體、動作），不要靠換構圖。")
    L.append("")
    return L
