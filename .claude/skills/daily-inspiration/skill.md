---
name: daily-inspiration
description: 每日靈感引擎：整合時節日曆、外部即時趨勢（含非 AI 圈）、你的收件匣、repo 飽和度與 Discord 退回教訓，產出 3 個通過「想模仿測試」的創意簡報，直接餵給 /generate-prompt
version: "1.0.0"
---

# Daily Inspiration（每日靈感引擎）

目標：每天都有**新鮮、跨界、而且讓人看完立刻想照著做**的 AI 媒體教學題材。靈感來源不能只靠 repo 內的 shared / not shared —— 那只會越做越像自己。

## 使用方式

```bash
/daily-inspiration                 # 完整流程
/daily-inspiration --type video    # 偏向影片題材
/daily-inspiration --count 3       # 輸出幾個簡報（預設 3）
```

可接 `/full-pipeline`：簡報確定後以其中一個切入點啟動。也可用排程每天固定跑（見最後）。

---

## 五層靈感來源（缺一層就會變窄）

| 層 | 來源 | 取得方式 | 防止的問題 |
|----|------|----------|-----------|
| L1 時節 | 節慶/節氣/季節氛圍，提前 7–28 天預備 | `scripts/inspiration_brief.py`（離線） | 錯過情緒預熱窗口 |
| L2 即時趨勢 | 台灣熱話、Threads/Dcard/PTT、Reels/TikTok 的 AI 模板、r/midjourney、Civitai/HF 趨勢 | WebSearch（查詢清單在簡報 §5） | 撈舊梗 |
| L3 跨界 | **非 AI 圈**：設計、電影預告、科普、料理、歷史冷知識、傳統工藝、遊戲 UI | WebSearch + 碰撞軸 | 近親繁殖（AI 圈只會互相模仿） |
| L4 你的觀察 | `research/inbox/*.md`（連結＋一句為什麼有感）；舊版 `research/templates/viral-source-template.md` | 讀檔 | 好直覺被浪費 |
| L5 內部回饋 | repo 各題材使用度、`data/review_log.jsonl` 的 **abandon 退回原因**、`evaluate_media_output.py` 的 reuse/reject 元件 | 離線統計 | 重複犯同樣的錯 |

---

## 執行流程

### Step 1：離線簡報（L1 + L4 + L5 + 碰撞種子）

```bash
export PYTHONIOENCODING=utf-8
python scripts/inspiration_brief.py
```

產出 `research/daily/<日期>-brief.md`：時節雷達、避雷清單（最常用題材 + 被退回原因）、5 組碰撞種子（題材 × 機制 × 媒材 × 情緒 × 模仿格，偏向 repo 用最少的組合）、風格輪替與版型（近 7 包用過的風格 + 今日 3 個沒用過的候選；近 7 包的 framing 原文 + 今日 4 個版型候選（範本，附試做成品位置）；選好機制後從這裡挑風格與版型，見 `daily-post/style-bible.md`）、收件匣、外部偵察查詢。

### Step 2：外部偵察（L2 + L3，平行 WebSearch）

執行簡報 §5 的所有查詢（平行發出）。對每個結果只問兩件事：
1. **它為什麼讓人停下來？**（Hook 機制，不是題材本身）
2. **這個機制能搬到哪個完全不相干的題材？**

WebSearch 失敗或無資料時：退回 L1 + L4 + 碰撞種子，並在報告註明「今日無外部資料」。**不得編造趨勢**。

### Step 3：發想 → 想模仿測試（Imitation Bait Test）

把 L1 時節 + L2/L3 機制 + 碰撞種子混搭出 8–10 個候選，每個以 5 題檢驗，**≥ 4/5 才留下**，且第 1、2 題必須過：

| # | 測試 | 通過標準 |
|---|------|---------|
| 1 | **替換格 Slot** | 觀眾能把「自己的」寵物/照片/城市/物件放進去，且指令裡有明確的 `[佔位符]` |
| 2 | **1.5 秒奇蹟** | 縮圖一眼就看得出「哇」的點，不用讀文字解釋 |
| 3 | **三步配方** | 觀眾看完教學，3 步內能複製（選主角 → 貼 Prompt → 換一格） |
| 4 | **社交貨幣** | 轉發會讓人覺得「我很有梗／有品味」，想 tag 特定朋友 |
| 5 | **換填成立** | 同一模板換 3 組不同主體仍成立，讀者套自己的也行（這是檢查模板，不是叫我們同公式再出一輯） |

另外過 `/evaluate-prompt` 的「第二層」檢查：第一眼意外、第二眼合理、第三眼想分享。**只是角色放錯地方 / 只是可愛 / 只是精緻 = 淘汰。**

### Step 4：輸出（繁體中文為主，英文輔助）

```
━━━ 今日靈感簡報 {日期} ━━━
🎯 推薦 1：{一句話概念}
  公式：{題材} × {機制} × {媒材}
  為什麼會讓人想模仿：{替換格 + 1.5 秒奇蹟}
  第二層：{更深一層的情感/反差/雙關}
  時效/來源：{L1~L5 哪一層、窗口幾天}
  避雷確認：未撞 repo 飽和題材、未踩退回原因
  類型：image / video
  接入：/generate-prompt "{概念}"   或   /full-pipeline "{概念}" --type image --platforms fb
🎯 推薦 2 / 3 …
🗑️ 淘汰清單（附一句原因）— 寫入 research/daily/<日期>-brief.md 尾端，避免明天重想
```

### Step 5：落地規則（與 Discord 審核銜接）

**每日變現流程（優先）**：簡報選定的概念，交給 `.claude/skills/daily-post/SKILL.md` 的「1. 選公式」——把它寫進 `Daily/backlog.md` 當「進行中」公式，之後走模板包 → 盲評 → Discord 審核。示範圖一律原創主體、不用 IP 角色；Discord 退回原因記在該貼文 `post.json` 的 `review.reason`，隔天的簡報會自動列為雷區。下面兩條只適用舊 `/full-pipeline`：

- 後續產出的 Prompt **一律直接存 `Prompt/Image/` 或 `Prompt/Video/`**（待審 pending），存完跑 `python scripts/prompt_lifecycle.py ensure "<名稱>" --type image|video`。
- Discord 審核：通過並發布 → `shared/`（`publish_to_social.py` 會自動處理，或手動 `prompt_lifecycle.py approve`）；退回 → `python scripts/prompt_lifecycle.py reject "<名稱>" --reason "<一句話原因>"` → `abandon/`。
- **退回原因要寫具體**（例：「只是可愛沒有第二層」「縮圖看不出重點」），明天的簡報會自動列為雷區。

---

## 「讓人 Oh my god 想模仿」的教學貼文結構

套用在 `/create-tutorial`：

1. **標題 = 成品的震撼 + 你也能做**（例：「一張照片，變成會呼吸的刺繡」，不要寫「XX Prompt 教學」）
2. **前 2 行只放結果**：成品圖/影片放最前，先讓人 Oh my god，再給配方
3. **一格替換**：明講「只要換這一格：`[你的寵物]`」——降低動手門檻
4. **三步配方**：選主角 → 貼 Prompt → 換掉那一格
5. **對照**：同一 Prompt 換 3 個主角的並排圖（證明可複製、可成系列）
6. **CTA 是邀請不是是非題**：「換成你家的貓，留言貼給我看」

---

## 每日排程（可選）

需要時才設定：每天固定時間（建議台灣 10:00 前後，避開發文尖峰）觸發本 skill，輸出簡報後**停在簡報**，由你或 Discord 選題再進 pipeline；`full-pipeline` 仍只到媒體上傳，不自動發布。

## 注意事項

- 離線腳本的「使用度」是關鍵字比對，屬粗估；`data/inspiration/axes.json`、`calendar.json` 歡迎隨時增刪（農曆節日日期請每年校對）。
- 種子只是起手式，**不可直接當 Prompt**。
- 所有輸出使用繁體中文；Prompt 角色預設 `[IP角色]`。
