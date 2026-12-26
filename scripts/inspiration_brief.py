#!/usr/bin/env python3
"""
每日靈感簡報 / Daily inspiration brief（離線、可重現；外部即時來源由 /daily-inspiration skill 用 WebSearch 補）

輸入（全部在 repo 內，不需網路）:
  - data/inspiration/calendar.json   時節日曆
  - data/inspiration/axes.json       靈感碰撞軸（題材世界 × 反差機制 × 媒材 × 情緒 × 模仿格）
  - Prompt/**                        已用過的題材（pending / shared / abandon 全部算）
  - data/review_log.jsonl            Discord 審核紀錄（退回原因 = 雷區）
  - research/inbox/*.md              你隨手丟進來的觀察（連結、截圖描述、靈感）

輸出: 印出並寫入 research/daily/<日期>-brief.md

用法:
    python scripts/inspiration_brief.py
    python scripts/inspiration_brief.py --date 2026-12-08 --seeds 6 --lookahead 28
"""

import argparse
import calendar as cal
import json
import random
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA = PROJECT_ROOT / "data" / "inspiration"


def load(name: str) -> Dict:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def event_dates(rule: Dict, year: int) -> List[date]:
    t = rule["type"]
    if t == "fixed":
        return [date(year, rule["m"], rule["d"])]
    if t == "dates":
        return [date.fromisoformat(d) for d in rule["dates"] if d.startswith(str(year))]
    if t == "nth_weekday":
        first_wd, days = cal.monthrange(year, rule["m"])
        day = 1 + (rule["wd"] - first_wd) % 7 + 7 * (rule["n"] - 1)
        return [date(year, rule["m"], day)] if day <= days else []
    return []


def upcoming(today: date, lookahead: int) -> List[Dict]:
    out = []
    for ev in load("calendar.json")["events"]:
        for year in (today.year, today.year + 1):
            for d in event_dates(ev["rule"], year):
                delta = (d - today).days
                if 0 <= delta <= lookahead:
                    out.append({**ev, "date": d, "in_days": delta, "in_window": delta <= ev["lead"]})
    return sorted(out, key=lambda e: e["in_days"])


def prompt_corpus() -> List[Dict]:
    """所有 Prompt（含 shared / abandon）的名稱 + 開頭文字，用來統計題材使用度。"""
    corpus = []
    for kind in ("Image", "Video"):
        for p in (PROJECT_ROOT / "Prompt" / kind).rglob("*.md"):
            try:
                head = p.read_text(encoding="utf-8")[:400]
            except OSError:
                head = ""
            corpus.append({"name": p.stem, "text": p.stem + " " + head,
                           "abandon": "abandon" in [x.lower() for x in p.parts]})
    for post in _daily_posts():  # 每日流程的貼文也算已用過的題材
        corpus.append({"name": post["dir"], "text": f"{post['dir']} {post.get('title', '')}", "abandon": False})
    return corpus


def _daily_posts() -> List[Dict]:
    """Daily/<日期-slug>/post.json（每日變現流程）；壞檔直接略過。"""
    out = []
    for f in sorted((PROJECT_ROOT / "Daily").glob("*/post.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict):
            out.append({**data, "dir": f.parent.name})
    return out


def usage(item: Dict, corpus: List[Dict]) -> int:
    kws = item.get("kw", [])
    return sum(1 for c in corpus if any(k.lower() in c["text"].lower() for k in kws))


def rejected_reasons(limit: int = 12) -> List[Dict]:
    """舊流程（data/review_log.jsonl）與每日流程（Daily/*/post.json 的終審與首幀驗證）的退回紀錄，依時間排序。"""
    rows = []
    log = PROJECT_ROOT / "data" / "review_log.jsonl"
    if log.exists():
        for line in log.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("action") == "reject":
                rows.append(r)
    for post in _daily_posts():
        review = post.get("review")
        if isinstance(review, dict) and review.get("status") == "rejected":
            rows.append({"name": post["dir"], "reason": review.get("reason", ""), "ts": review.get("at", "")})
        pack = post.get("pack")
        for r in (pack.get("rejections") or []) if isinstance(pack, dict) else []:  # 影片包首幀被退回
            rows.append({"name": f"{post['dir']}（首幀）", "reason": r.get("reason", ""), "ts": r.get("at", "")})
    rows.sort(key=lambda r: str(r.get("ts", "")))
    return rows[-limit:]


# 近幾包一直重複的招式。只看模板原文，出現在 ≥ TIC_MIN 個題材就提醒今天換掉。
TICS = {"吐舌頭": r"tongue (sticking )?out|sticks? out (its |their )?tongue|sticking out (its |their )?tongue",
        "眨一隻眼": r"\bwink",
        "張大嘴傻眼": r"jaw(s)? dropped|mouth (wide )?open",
        "有人偷偷搗蛋": r"secretly|unaware|no idea|\bprank|\bstolen|\btheft|\bsneak"}
TIC_WINDOW, TIC_MIN = 7, 3
_TOPIC = re.compile(r"^\d{4}-\d{2}-\d{2}-(.+?)(?:-(?:v\d+|reel|nano))?$")


def repeated_tics(posts: List[Dict]) -> List[str]:
    """最近 TIC_WINDOW 個題材（重做版與原版算同一個，取最新）裡重複出現的招式。"""
    templates: Dict[str, str] = {}
    for post in sorted(posts, key=lambda p: str(p.get("dir", ""))):
        pack = post.get("pack")
        versions = pack.get("versions") if isinstance(pack, dict) else None
        match = _TOPIC.match(str(post.get("dir", "")))
        if versions and match:
            templates.pop(match.group(1), None)  # 重做版移到最後面，順序跟著最新那次
            templates[match.group(1)] = str(versions[-1].get("template", ""))
    recent = list(templates.values())[-TIC_WINDOW:]
    counts = {name: sum(bool(re.search(rx, t, re.I)) for t in recent) for name, rx in TICS.items()}
    return [f"{name}（近 {len(recent)} 個題材有 {n} 個）" for name, n in counts.items() if n >= TIC_MIN]


def inbox_items(today: date, days: int = 14) -> List[str]:
    inbox = PROJECT_ROOT / "research" / "inbox"
    if not inbox.exists():
        return []
    cutoff = datetime.combine(today - timedelta(days=days), datetime.min.time()).timestamp()
    items = []
    for p in sorted(inbox.glob("*.md")):
        if p.stat().st_mtime >= cutoff:
            first = next((l.strip("# ").strip() for l in p.read_text(encoding="utf-8").splitlines() if l.strip()), p.stem)
            items.append(f"{p.name}: {first}")
    return items


def pick_least_used(items: List[Dict], corpus: List[Dict], rng: random.Random, k: int) -> List[Dict]:
    """使用度越低權重越高；同一天用同一個 seed 結果固定。"""
    scored = [(usage(i, corpus), i) for i in items]
    weights = [1.0 / (1 + u) ** 1.5 for u, _ in scored]
    chosen, pool = [], list(zip(scored, weights))
    for _ in range(min(k, len(pool))):
        total = sum(w for _, w in pool)
        r, acc = rng.uniform(0, total), 0.0
        for idx, (si, w) in enumerate(pool):
            acc += w
            if r <= acc:
                chosen.append({**si[1], "_used": si[0]})
                pool.pop(idx)
                break
    return chosen


def _style_section(today: date) -> List[str]:
    """風格輪替（3b）與版型（3c）段落（data/inspiration/styles.json）；讀不到就各留一行說明，不讓整份簡報壞掉。"""
    try:
        from daily import styles
        posts = _daily_posts()
        lines = styles.render_section(posts, today)
    except Exception as exc:  # noqa: BLE001 - 簡報是輔助工具，任何失敗都只提示
        return ["## 3b. 風格輪替 / Style rotation", "", f"- 風格庫讀取失敗：{exc}", ""]
    try:
        lines += styles.render_layout_section(posts, today)
    except Exception as exc:  # noqa: BLE001
        lines += ["## 3c. 版型 / Layout", "", f"- 版型庫讀取失敗：{exc}", ""]
    return lines


def build(today: date, seeds: int, lookahead: int) -> str:
    axes = load("axes.json")
    corpus = prompt_corpus()
    rng = random.Random(today.toordinal())

    events = upcoming(today, lookahead)
    moods = load("calendar.json")["seasonal_moods"].get(str(today.month), [])

    worlds = pick_least_used(axes["worlds"], corpus, rng, seeds)
    mechs = pick_least_used(axes["mechanisms"], corpus, rng, seeds)
    mediums = pick_least_used(axes["mediums"], corpus, rng, seeds)
    emotions = pick_least_used(axes["emotions"], corpus, rng, seeds)
    slots = rng.sample(axes["imitation_slots"], min(seeds, len(axes["imitation_slots"])))

    saturated = sorted(
        ((usage(i, corpus), i["zh"]) for ax in ("worlds", "mechanisms", "mediums") for i in axes[ax]),
        reverse=True)[:6]

    L = [f"# 每日靈感簡報 / Daily Inspiration Brief — {today.isoformat()}", "",
         f"> Repo 現有 Prompt {len(corpus)} 筆（含 shared / abandon）。以下由離線資料產生；外部即時趨勢請接著執行 `/daily-inspiration` 的 Step 2。", ""]

    L += ["## 1. 時節雷達 / Calendar radar", ""]
    if events:
        for e in events:
            flag = ("📍 在地節日：外國人看不懂，只取畫面通用的部分" if e.get("scope") == "local"
                    else "🔥 現在就該做" if e["in_window"] else "⏳ 預備")
            L.append(f"- **{e['zh']}**（{e['en']}）{e['date']}，還有 {e['in_days']} 天 {flag}｜切入點：{'、'.join(e['hooks'])}")
    else:
        L.append(f"- 未來 {lookahead} 天內無節慶，改走時節氛圍。")
    L.append(f"- 本月氛圍：{'、'.join(moods)}")
    L.append("")

    L += ["## 2. 避雷 / Avoid", "", "**最常被用的題材（請刻意避開）：**"]
    L += [f"- {zh}（已用 {n} 次）" for n, zh in saturated if n]
    tics = repeated_tics(_daily_posts())
    if tics:
        L += ["", "**最近一直重複的招式（今天的模板換別的俏皮法，不要照抄）：**"]
        L += [f"- {x}" for x in tics]
    rej = rejected_reasons()
    L += ["", "**Discord 審核被退回的原因（使用者原話，新的在下面；裡面稱讚的部分是要保留的）：**"]
    L += [f"- {r['name']}：{r.get('reason') or '（未填）'}" for r in rej] or ["- 尚無退回紀錄（之後 `prompt_lifecycle.py reject --reason` 會累積在這裡）"]
    L.append("")

    L += [f"## 3. 碰撞種子 / Collision seeds（偏好 repo 內用得最少的組合）", ""]
    for i in range(len(worlds)):
        parts = [
            f"**題材** {worlds[i]['zh']}（用過 {worlds[i]['_used']}）",
            f"**機制** {mechs[i % len(mechs)]['zh']}",
            f"**媒材** {mediums[i % len(mediums)]['zh']}",
            f"**情緒** {emotions[i % len(emotions)]['zh']}",
            f"**模仿格** {slots[i % len(slots)]}",
        ]
        L.append(f"{i + 1}. " + " × ".join(parts))
    L.append("")
    L.append("> 種子只是起手式：每組要再追問「第二層是什麼」，並通過 skill 內的 Imitation Bait Test。")
    L.append("")

    L += _style_section(today)

    L += ["## 4. 你的收件匣 / Inbox（research/inbox/，近 14 天）", ""]
    L += [f"- {x}" for x in inbox_items(today)] or ["- 空。看到有感的 Reel/貼文/新聞，丟一個 .md 到 `research/inbox/`（一行連結＋一句為什麼有感）即可。"]
    L.append("")

    d = today.isoformat()
    theme = next((e["en"] for e in events if e.get("scope") != "local"), None)
    L += ["## 5. 外部偵察查詢 / Scout queries（交給 WebSearch；受眾是全世界，全球來源優先）", "",
          f"- Instagram Reels viral AI trend this week", f"- TikTok AI image video trend template {d[:7]}",
          f"- r/midjourney r/aiArt top this week prompt", f"- Civitai / Hugging Face trending this week",
          f"- {theme} creative visual idea funny" if theme else "- creative visual idea funny this week",
          "- 非 AI 圈：本週話題設計 / 電影預告 / 科普 / 美食 / 歷史冷知識（跨界才有新鮮感）",
          f"- 台灣今日熱門話題 {d}（選用；只有能改成全世界都懂的笑點才用）", ""]
    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser(description="每日靈感簡報（離線）")
    ap.add_argument("--date", help="YYYY-MM-DD，預設今天")
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--lookahead", type=int, default=28)
    ap.add_argument("--no-write", action="store_true")
    args = ap.parse_args()

    today = date.fromisoformat(args.date) if args.date else date.today()
    text = build(today, args.seeds, args.lookahead)
    print(text)
    if not args.no_write:
        out = PROJECT_ROOT / "research" / "daily" / f"{today.isoformat()}-brief.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"\n[OK] 已寫入 {out.relative_to(PROJECT_ROOT)}")
        from daily import db
        db.sync_quietly()  # 每天第一步：簡報、情報與檔案端的落差一起寫進 MySQL
    return 0


if __name__ == "__main__":
    sys.exit(main())
