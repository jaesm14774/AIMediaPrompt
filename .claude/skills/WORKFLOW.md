# Daily Template Pack Workflow

本文件是 `AIMediaPrompt` 現行每日模板包流程的快速對照。完整運作規範以 [daily-post/SKILL.md](daily-post/SKILL.md) 與 `scripts/daily/` 實作為準。

## 流程總覽

```text
Stage 0：環境預檢（唯讀）
  gflow auth status / ComfyUI :8188 / CDP Bridge :9225

Stage 1：選題、風格與版型輪替
  python scripts/inspiration_brief.py
  → 讀簡報 3b（風格輪替）與 3c（版型），避開近 7 包風格與近期機制
  → 選出 1 個主公式 + 2 個備胎（全球無字、原創主體、空格 ≤ 3）

Stage 2：建立工作區與模板包
  python scripts/daily_post.py new <slug> --title "標題"
  python scripts/daily_post.py pack-init <post> --template-file ... --fills-file ... --signature-file ...

Stage 3：生圖、兩段盲審與核准
  python scripts/daily_post.py image <post> --variant <name> --backend gflow --model nano3
    （或 --backend krea，或 Flow 網頁 --import-dir）
  → 480px 縮圖無字盲讀（Stage A）→ quality-reviewer 完整評分（Stage B）
  → python scripts/daily_post.py review <post> --round rNN --sample K --scores '{...}' ...
    （每個變體 1 張、AI 只審這一次）
  → 沒過：依 fixes 改 pack-fill / pack-version，多生 1 張（不再經 AI）→ pack-pick 選出，交給人在 Discord 決定
  → python scripts/daily_post.py approve <post> --pack

Stage 3b（選配，取代 Stage 3）：影片包（pack-init --video、剛好 2 組填空、Flow 點數 ≥ 40、不做 AI 審核）
  python scripts/daily_post.py pack-motion <post> --template-file motion.txt --fills-file video-fills.json
  python scripts/daily_post.py image <post> --variant <name> --aspect 9:16   # 每組 1 張首幀 → pack-pick
  python scripts/daily_post.py discord ensure
  python scripts/daily_post.py discord send --send <post> --stage frames     # 使用者接受首幀才解鎖影片
  python scripts/daily_post.py video <post> --variant <name>                 # 每組 1 支
  → approve --pack → approve --video → compile（產出 media/final.mp4 ≤ 9.5MB）

Stage 4：組裝文案與 Prompt Card
  撰寫 copy.json → python scripts/daily_post.py compose <post>
  python scripts/daily_post.py pack-verify <post>

Stage 5：Discord 人工審核與發布（唯一對外出口）
  python scripts/daily_post.py discord ensure
  python scripts/daily_post.py discord send --send <post>
  → 允許名單內的使用者按 ✅ → 自動執行 publish --mode submit --confirm <digest>
  →（若開啟 DAILY_GROUP_STAGGER_HOURS > 0，排程器每 15 分鐘跑 publish-due）
```

## 階段對照表

| 階段 | 核心任務 | 完成條件 |
|------|----------|----------|
| Stage 0 預檢 | 確認 ComfyUI、gflow、CDP bridge 可用 | 所需服務回應正常 |
| Stage 1 選題 | 跑靈感簡報，挑點子機制、風格配方與構圖版型 | 選定未重複機制、風格與版型 |
| Stage 2 建包 | 建立 `Daily/<日期-slug>/`，寫入模板、填空（圖片包 4 組／影片包 `--video` 剛好 2 組）與 6 欄特色卡 | `pack-init` 驗證通過 |
| Stage 3 圖片 | 每個變體生 1 張；`quality-reviewer` 最多審一次，沒過最多多生 1 張，第 2 張起不再經 AI，用 `pack-pick` 交給人在 Discord 決定 | `pack-status` 顯示 `ready=true` 並完成 `approve --pack` |
| Stage 3b 影片（選配） | 2 張首幀 → Discord 首幀驗證（接受／退回＋必填原因）→ 用同一個動作模板、只換填空生 2 支片 → 接片（影片包不做 AI 審核） | 首幀被接受後才花點數；`approve --video` 並產出已鎖定指紋的 `media/final.mp4`；終審退回同樣必填原因 |
| Stage 4 組裝 | 寫 `copy.json`，產出個人 FB、X、社團文案與 Prompt Card | `compose` 與 `pack-verify` 全數通過 |
| Stage 5 送審發布 | 啟動常駐 Discord 監聽並送審，由人工按鈕核准 | Discord 按 ✅ 後寫入 `post.json`、`Daily/ledger.jsonl` 與 MySQL 收據 |

## 常用指令速查

Windows 執行前先設定 UTF-8：`$env:PYTHONUTF8="1"`（PowerShell）或 `export PYTHONUTF8=1`（bash）。

| 使用情境 | 指令 |
|----------|------|
| 產出今日靈感與風格／版型簡報 | `python scripts/inspiration_brief.py` |
| 建立每日工作區 | `python scripts/daily_post.py new <slug> --title "標題"` |
| 初始化模板包 | `python scripts/daily_post.py pack-init <post> --template-file t.txt --fills-file f.json --signature-file s.json` |
| 生成圖片（gflow / Krea） | `python scripts/daily_post.py image <post> --variant <name> --backend gflow --model nano3` |
| 從 Flow 網頁資料夾匯入圖片 | `python scripts/daily_post.py image <post> --variant <name> --import-dir <dir>` |
| 修改單一填空 / 升級模板版號 | `python scripts/daily_post.py pack-fill <post> <name> --values '{...}'` / `pack-version <post> --template-file t2.txt` |
| 登記 AI 審核結果（每變體僅第 1 批） | `python scripts/daily_post.py review <post> --round r01 --sample 1 --scores '{...}' --reviewer quality-reviewer` |
| 選出要交給人決定的那張（AI 沒過、多生的那張） | `python scripts/daily_post.py pack-pick <post> <name> --round r02 --sample 1 --note "..."` |
| 影片包：建立／送首幀驗證 | `pack-init <post> ... --video` / `python scripts/daily_post.py discord send --send <post> --stage frames` |
| 核准圖片包 / 檢視狀態 | `python scripts/daily_post.py approve <post> --pack` / `pack-status <post>` |
| 登記影片動作模板 / 退回圖片包 | `python scripts/daily_post.py pack-motion <post> --template-file m.txt --fills-file vf.json` / `pack-motion <post> --drop` |
| 生成影片 / 抽 6 格 / 核准 / 接片 | `video <post> --variant <name>` / `frames <post> --round rNN --out <dir>` / `approve <post> --video` / `compile <post>` |
| 組裝文案與驗證一致性 | `python scripts/daily_post.py compose <post>` / `pack-verify <post>` |
| 預覽文案指紋 / 橋接不送出預檢 | `python scripts/daily_post.py publish <post> --mode preview` / `--mode check` |
| 啟動 Discord 監聽並送審 | `python scripts/daily_post.py discord ensure` / `discord send --send <post>` |
| 送出到期排程社團貼文 | `python scripts/daily_post.py publish-due` |
| 執行單元測試 | `pytest -q` |

## 不可違反的硬規則

1. **逐字一致**：所有發布圖片與影片必須由公開模板與公開填空機械產生，不可手寫覆蓋 prompt。
2. **單一後端**：同一包的圖片必須維持同一個後端（`nano3` 或 `krea2-turbo`）；`gflow` 產出 0 張自動切 Krea 後，同包舊 `nano3` 圖須改用 `--backend krea` 重生。
3. **停用退場模型**：禁止使用 `omni-flash`、`veo-fast`、`veo-quality`，生圖不得擅自換成 `nano2`、`nano21` 或 `nano-pro`。
4. **Discord 為唯一發布關卡**：代理不得自行點擊通過或直接呼叫 `publish --mode submit`；送審後改動內容會使按鈕指紋失效。
5. **不重發、不補發**：已有 `published` 或 `unconfirmed` 收據的平台一律拒絕重發；已發布貼文不補發社團。
6. **繁體中文與原創性**：全中文強制繁體（OpenCC 檢查），社團禁止網址與英文先講，示範圖預設使用原創主體不放 IP。

## 相關規格文件

- [daily-post/SKILL.md](daily-post/SKILL.md)：完整執行規則與排程說明
- [daily-post/rubric.md](daily-post/rubric.md)：審核維度、硬傷定義與校準規則（最新 v13）
- [daily-post/style-bible.md](daily-post/style-bible.md)：風格配色、版型與完成度檢核
- [daily-post/prompt-craft.md](daily-post/prompt-craft.md)：無字笑點、特色卡與影片動作模板寫作指南
- [daily-post/reviewer-brief.md](daily-post/reviewer-brief.md)：`quality-reviewer` 兩段盲審簡報範本
- [daily-inspiration/skill.md](daily-inspiration/skill.md)：五層靈感引擎與想模仿測試
- [ai-radar/SKILL.md](ai-radar/SKILL.md)：AI 影像／影視新知與技巧雷達
