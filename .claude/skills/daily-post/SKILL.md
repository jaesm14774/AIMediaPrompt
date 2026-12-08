---
name: daily-post
description: 每日變現貼文主流程（v4）：選題公式 → 模板 + 4 組填空 → Krea/gflow 生 4 張 → 獨立審核（附可落地 fixes）→ 優化 → 組 FB/X 文案 + Prompt Card → 送 Discord 審核，按「通過並發布」即自動發到個人 FB 與 X。取代舊的 full-pipeline。
---

# Daily Post：每天一則「收藏型」模板包貼文

唯一目標：**長久穩定地每天產出「讓人想模仿」的 AI Media Prompt 模板包**，累積會收藏、會分享的受眾，並讓每一則貼文可量測。不保證收益：Meta 營利資格是邀請制，看「合格觀看」。本流程保證的是穩定產出、品質把關、不踩原創性與版權、每篇有收據。

腳本入口：`python scripts/daily_post.py <new|pack-init|pack-version|pack-fill|pack-status|image|review|approve|compose|publish|discord|status>`（`PYTHONUTF8=1`）。規則集中在 `scripts/daily/manifest.py`、`pack.py`，不要在 skill 裡另外發明門檻。標準見 `rubric.md`（v4）。

## 鐵則

1. **成品是「模板包」**：一個模板（`<空格>`）+ 空格說明 + ≥ 4 組填空範例 + 4 張同公式不同題材的圖。每個變體的 prompt 由「模板 + 填空」機械產生，不手寫（`image --variant <名稱>`）。
2. **原創主體，不用 IP 角色**（版權與 Meta 原創性）。IP 只在使用者當次明確指定時用，且不進營利路徑。
3. **創意優先**：先想「oh my god、我也想畫」的公式，再選模型。AI 審核只篩掉明顯不行的（四維各自及格，見 rubric），**最終關卡是使用者在 Discord 按鈕**。
4. **審核意見必須能落地**：退回一定附 `--fixes`（target / 原句 / 新句，正面描述）。優化 = 改模板（最多 3 版）或改單一填空（每個最多 2 次），不是換概念、不是原樣重抽。三版用完才放棄公式。
5. 審核者不是寫 prompt 的人：派 `quality-reviewer` 子代理，用 `reviewer-brief.md`，分數原樣登記。
6. 所有中文只用繁體；文案先中文後英文；compose 用 OpenCC 檢查簡體。
7. **對外發布只有一條路：送進 Discord，由 `discord_review_allowed_user_ids` 內的人按「通過並發布」**（使用者 2026-12-08 指示，取代舊的「對話中同意再 submit」）。訊息裡附全部圖片 + FB/X 原文 + 指紋；內容送審後被改過，按鈕自動失效。**你自己不會、也不能按通過**；`publish --mode submit` 只在按鈕回呼裡執行。
8. **生圖免費（Google Flow 與 Krea 都是），後端不限 Krea**：`--backend gflow`（nano2／nano-pro）或 `--backend krea` 擇可用者；模板包單包上限 48 張只是防無限重抽的保險。
9. **所有發布的圖片必須由公開的模板 + 公開的填空逐字產生**，不能私下改 prompt；發布前 `pack-verify` 必須 ok（publish 與送審也會自動檢查）。
10. **hashtag 必須包含實際使用的模型並排在前 3 個**（krea2-turbo→#Krea2、nano2→#NanoBanana2、nano-pro→#NanoBananaPro）；compose 會強制檢查。
11. 生圖失敗不自動重試；不使用已退場模型 `omni-flash` / `veo-fast` / `veo-quality`。

## 流程

### 0. 預檢（唯讀）
- ComfyUI Krea：`curl http://127.0.0.1:8188/system_stats`；gflow：`gflow auth status`。
- 發文橋接：`curl http://127.0.0.1:9225/health`（mediaoverload 的 Chrome CDP bridge；沒活就依 `mediaoverload/docs/browser-cdp-publishing-guide.md` 啟動並登入）。
- Discord 設定從 `mediaoverload/media_overload.env` 執行時讀取（token／頻道／允許名單），不複製、不印出。

### 1. 選公式（每天 1 個主公式 + 2 個備胎）
來源優先序：`Daily/ledger.jsonl` 表現好的方向 > `Daily/backlog.md` 的公式庫 > 網路上有趣的 prompt（搜尋後**換一個概念**實作，不照抄）> `Post/shared` 的歷史爆款機制。缺靈感時先跑 `python scripts/inspiration_brief.py`（時節日曆 + 碰撞種子 + 近期退回原因與已用題材），再依 `daily-inspiration` skill 的「想模仿測試」篩，換成原創概念後寫進 backlog。
好公式 = 一句話講得清楚的反差 + 空格明顯可換 + 不需要可讀文字 + 台灣受眾有共鳴。範例：`<食物>` 裡的日出（蛋黃是太陽）、`<容器>` 裡的世界、`<物品>` 的內部宇宙。

### 2. 寫模板與 4 組填空
- 模板：英文 prompt，空格用 `<小寫_底線>`，核心視覺承諾與 LOCK 寫在模板（`prompt-craft.md`）。
- 填空：4 組要**跨食物文化／時段／質感**，至少一組是台灣日常；每組 `{name,label,values}`。
- `new <slug> --title ...` → `pack-init <post> --template-file ... --fills-file ...`。

### 3. 生成 → 審核 → 優化
```
image <post> --variant <name> --backend krea     # 每個變體 1 張；krea 免費、gflow 要點數
→ quality-reviewer 盲評（reviewer-brief.md，附 fixes）
→ review <post> --round rNN --sample 1 --scores '{...}' --hard-fail <代碼> --fixes '[{...}]' --reviewer quality-reviewer
→ 套用 fixes：fill:<名稱> → pack-fill；template → pack-version（全變體重生）
→ 全部變體過關：approve <post> --pack
```

### 4. 文案（`copy.json`，欄位見 `copy-template.json`；包版多一個 `slot_hints`）
順序：鉤子 → 一句話價值 → **Prompt 模板** → 空格說明 → **4 組填空範例** → 設計巧思（≥3 點）→ 變化玩法 → 英文 → A/B/C 投票式 CTA → 3-6 hashtag。
FB 發 4 張圖 + Prompt Card；X 受 280 加權字限制，發最強 3 張 + Prompt Card（模板在卡片上）。照片感圖片要標明 AI 生成；不宣稱未驗證的事。

### 5. 送審與發布
```
compose <post>
python scripts/daily_post.py discord ensure                  # 確保常駐監聽程式在跑（脫離終端機；Daily/.discord_listener.log）
python scripts/daily_post.py discord send --send <post>      # 送審後結束；常駐程式 20 秒內掛上按鈕
```
- 按 ✅：重算指紋 → 搶占狀態 → `publish.run(mode="submit", confirm=指紋)` → 回覆收據。按 ❌：跳出視窗填原因，記進 `post.json`，下一版依原因改。
- 重啟後 `discord serve` 會把 `post.json` 裡 `review.status=pending` 的貼文按鈕重新掛上，晚按也有效。
- 收據寫入 `post.json` 與 `Daily/ledger.jsonl`；`unconfirmed` 要人工到帳號確認，絕不重發。
- **社團（2026-12-08 起）**：`compose` 會一併產出社團版（`out/group.txt`）。只有個人專頁用 FB 長文；X 與社團都用 X 風格短文，社團的 **Prompt 卡放第一張**（之後是同 X 的最強 3 張），文案裡「最後一張」自動改成「第一張」，hashtag 與 X 相同。社團清單與 id 在 `publish.GROUPS`（檔名安全的平台鍵 `fbgroup_<id>`，各自獨立收據）；舊貼文沒有社團版時只發個人頁與 X，要補發用 `compose-groups <post>`。社團之間隔 `GROUP_GAP_SECONDS`（5 分鐘），每個社團一天最多 2 則。**不得在文案放連結或宣傳**（Group A、Group B都禁止；compose 會擋網址）。社團發文橋接在 mediaoverload（`facebook_group` + 數字 group_id），改了橋接要重啟。
- 影片與 YouTube 尚未接上（需 `mediaoverload/utils/generate_youtube_token.py`）。

### 6. 回饋（每週）
把觸及、收藏、分享、合格觀看填回 ledger，淘汰低表現公式、放大高表現公式；Discord 退回原因拿來校準 rubric。

## 每日排程
排程任務 `daily-prompt-pack`（每天 10:04，本機，需 app 開著且電腦醒著）自動走完 1–5 步並送 Discord；發布仍要使用者按通過。

## 發文節奏
個人 FB 與 X 每天 1 則模板包；每週 2-3 支短影片；同日多篇間隔 ≥ 30 分鐘。
