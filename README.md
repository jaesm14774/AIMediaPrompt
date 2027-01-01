# AIMediaPrompt

`AIMediaPrompt` 是一套用 Claude Code skills 與本機 Python CLI 驅動的每日 AI 媒體內容產線。它負責把靈感變成「好套用、無語言隔閡」的圖片或影片 Prompt 模板包，經過兩段式 AI 盲審與 Discord 人工按鈕核准後，自動發布到個人 Facebook、Facebook 社團與 X。

## 目錄

- [核心概念：模板包](#核心概念模板包)
- [完整工作流程](#完整工作流程)
- [環境準備與設定](#環境準備與設定)
- [日常操作步驟](#日常操作步驟)
- [CLI 指令速查](#cli-指令速查)
- [品質把關與發布防呆](#品質把關與發布防呆)
- [專案結構與文件索引](#專案結構與文件索引)
- [測試與常見排查](#測試與常見排查)

## 核心概念：模板包

這套流程產出的不是單張作品，而是讀者可以直接複製改填的 **Prompt 模板包（Template Pack）**：

- **圖片包（預設）**：1 份英文模板（含 `<slot>` 空格）+ 1 張模板特色卡 + 至少 4 組短詞填空 + 4 張同公式、不同題材的示範圖（每組 1 張）。
- **影片包（選配，`pack-init --video`）**：剛好 2 組填空、2 張 `9:16` 首幀，外加 1 份 image-to-video 動作模板與各組影片填空。流程是「2 張首幀 → Discord 首幀驗證（接受／退回＋必填原因）→ 用同一個動作模板、只換填空生 2 支片 → 硬切接成 `media/final.mp4` → Discord 終審（退回同樣必填原因）→ 通過才發各社群」。影片包不做 AI 審核。
- **模板與成品逐字一致**：每個變體的生圖與生片 prompt 都由腳本依「模板 + 填空」機械組裝，不接受手寫覆蓋；送審與發布前會由 `pack-verify` 驗證公開貼文與實際產圖 prompt 完全吻合。
- **全球無字與原創主體**：畫面不靠文字就能看懂，示範圖一律使用原創主體（預設不用 IP 角色），降低版權與原創性風險。

## 完整工作流程

```mermaid
flowchart TD
    A["1. 每日靈感與風格輪替<br/>inspiration_brief.py"] --> B["2. 建立工作區與模板包<br/>new / pack-init"]
    B --> C["3. 每個變體生 1 張圖<br/>gflow nano3 或本機 Krea2"]
    C --> D["4. AI 最多審一次<br/>縮圖盲讀 → 完整評分 → review"]
    D -- 未過（最多多生 1 張，不再經 AI） --> E["套用 fixes 改填空或改模板<br/>pack-fill / pack-version → pack-pick 交給人"]
    E --> C
    D -- 過關或已交給人 --> F["approve --pack"]
    F --> G{"是否製作影片包"}
    G -- 是 --> H["pack-motion → 首幀 Discord 驗證<br/>→ video ×2 → approve --video → compile"]
    G -- 否 --> I["5. 組裝文案與 Prompt Card<br/>compose"]
    H --> I
    I --> J["6. 送進 Discord 人工審核<br/>discord ensure / discord send"]
    J -- 人工按通過並發布 --> K["自動執行 publish --mode submit<br/>FB 社團 / X（版規要求時加個人 FB）"]
    J -- 人工按退回並填原因 --> L["寫入 post.json 供下版修正"]
```

整個流程只有一個對外發布出口：**Discord 審核訊息上的「通過並發布」按鈕**。AI 代理與排程任務只做到送審為止，不會自行點擊通過或直接執行 `submit`。

## 環境準備與設定

### 1. 安裝 Python 套件

```bash
pip install -r requirements.txt
```

若要在本機啟動 Discord 審核監聽程式（`daily_post.py discord`），執行環境另需安裝 `discord.py` 與 `psutil`。

### 2. 設定終端機編碼（Windows）

Windows 執行腳本前先開啟 UTF-8，避免繁體中文輸出亂碼：

```powershell
$env:PYTHONUTF8="1"
```

```bash
export PYTHONUTF8=1
```

### 3. 外部工具與本機服務

| 元件 | 用途 | 備註 |
|------|------|------|
| `gflow-cli` | 圖片（`nano3`）與影片（`veo-lite` i2v）生成 | `nano3` 需 `gflow-cli >= 0.116.0`；`veo-lite` 每支 10 Flow 點數 |
| ComfyUI（Krea 2 Turbo） | 本機免費生圖後端（`krea2-turbo`） | 可主動用 `--backend krea`，或在 `gflow` 產出 0 張時自動備援 |
| `ffmpeg` / `ffprobe` | 審核縮圖、影片抽 6 格影格、硬切接片 | 須在 `PATH` 中 |
| Chrome CDP Publishing Bridge | 將文案與媒體發送到個人 FB、X 與 FB 社團 | 預設 `http://127.0.0.1:9225` |
| Discord Bot | 傳送待審訊息並監聽核准／退回按鈕 | 僅白名單使用者可操作按鈕 |

### 4. 設定檔與環境變數

Facebook 社團清單不會進版控。需要同步發到社團時，先複製範例檔並填入數字社團 ID：

```bash
cp config/daily_groups.example.json config/daily_groups.json
```

若 `config/daily_groups.json` 不存在，流程會略過社團，只發布到個人 Facebook 與 X。

有設定社團時，貼文預設只發社團與 X。版規要求也要發在個人頁的社團，在那一列加 `"requires_profile": true`，輪到它的那一包才會同時發個人 Facebook。

常用環境變數如下（未設定時使用預設值）：

| 環境變數 | 說明 | 預設值 |
|------|------|------|
| `GFLOW_PROJECT` | `gflow-cli` 預設專案名稱 | 空 |
| `COMFYUI_URL` | 本機 ComfyUI API 位址 | `http://127.0.0.1:8188` |
| `KREA2_WORKFLOW` | Krea 2 Turbo ComfyUI workflow JSON 路徑 | 同級 `mediaoverload` 內 workflow |
| `KREA2_SIZE` | 覆寫 Krea 輸出解析度（格式 `WxH`） | 依比例決定（`3:4` 為 `768x1024`） |
| `BROWSER_CDP_BRIDGE_URL` | 本機發文橋接服務位址 | `http://127.0.0.1:9225` |
| `BROWSER_CDP_BRIDGE_TOKEN` | 發文橋接 Bearer Token（選填） | 空 |
| `MEDIAOVERLOAD_ROOT` | 橋接媒體暫存根目錄（寫入其 `output/ai_art_lab/`） | 同級 `mediaoverload` 目錄 |
| `MEDIAOVERLOAD_ENV` | Discord 審核設定檔路徑（讀 `discord_review_bot_token`、`discord_review_channel_id`、`discord_review_allowed_user_ids`） | 同級 `mediaoverload/media_overload.env` |
| `DAILY_GROUPS_PER_PACK` | 每包貼文輪替進幾個社團（0＝全部）；審核者在 Discord 按「🌟 通過＋全部社團發」可讓單一包進全部社團 | `2` |
| `DAILY_GROUPS_FILE` | 自訂 FB 社團清單 JSON 路徑 | `config/daily_groups.json` |
| `DAILY_GROUP_GAP_SECONDS` | 兩次社團發文之間的冷卻秒數 | `300` |
| `DAILY_GROUP_STAGGER_HOURS` | X（與需要發的個人頁）先發後，各社團錯開的小時數（`0` 表示不排程、當下依序發送） | `0` |

MySQL 紀錄（選用）：執行一次 `powershell -ExecutionPolicy Bypass -File ops\setup_db.ps1`，會建立資料庫並產生 `config/credentials/mysql.env`；沒有這個檔案時流程照常，只寫檔案。`DAILY_MYSQL_ENV` 可以指定別的設定檔。詳見 [docs/database.md](docs/database.md)。

### 5. 開始前的服務健康檢查

```bash
gflow auth status
curl http://127.0.0.1:8188/system_stats
curl http://127.0.0.1:9225/health
```

## 日常操作步驟

### 步驟 1：產生每日靈感與風格／版型簡報

```bash
python scripts/inspiration_brief.py
```

腳本會離線讀取 `data/inspiration/`（時節日曆、碰撞軸、風格配方與構圖版型）及歷史貼文與退回紀錄，將簡報寫入 `research/daily/<YYYY-MM-DD>-brief.md`。簡報中的 **3b. 風格輪替** 與 **3c. 版型** 會排除近 7 包用過的風格並提供今日候選。

### 步驟 2：建立工作區並初始化模板包

```bash
# 建立 Daily/<YYYY-MM-DD>-<slug>/ 工作區
python scripts/daily_post.py new <slug> --title "貼文標題"

# 寫入模板、填空與特色卡（圖片包 4 組；影片包加 --video 且剛好 2 組；6 欄必填，後 5 欄需逐字出現於模板內）
python scripts/daily_post.py pack-init <post> \
  --template-file template.txt \
  --fills-file fills.json \
  --signature-file signature.json
```

### 步驟 3：生圖、AI 審一次與核准

```bash
# 每個變體第 1 批生成 1 張；AI 沒過最多再生 1 張（這張不再經 AI，用 pack-pick 交給人決定）
python scripts/daily_post.py image <post> --variant <name> --backend gflow --model nano3
# 或指定本機 Krea 2 Turbo（整包須維持同一個後端）
python scripts/daily_post.py image <post> --variant <name> --backend krea

# 登記獨立審核結果（4 維分數 + 軟目標 finish + 可落地 fixes）
python scripts/daily_post.py review <post> \
  --round r01 --sample 1 \
  --scores '{"wow":7.5,"want_to_try":8.0,"craft":7.5,"prompt_fidelity":8.0,"finish":8.0}' \
  --reviewer quality-reviewer

# 視需要調整單一填空、換掉變體、改版模板；多生的那張用 pack-pick 選出（批數跨模板版本一起算）
python scripts/daily_post.py pack-fill <post> <name> --values '{"subject":"..."}'
python scripts/daily_post.py pack-pick <post> <name> --round r02 --sample 1

# 確認 4 個變體皆就緒後核准圖片包
python scripts/daily_post.py pack-status <post>
python scripts/daily_post.py approve <post> --pack
```

後端備援與網頁匯入規則：
- **自動備援**：使用 `--backend gflow` 時若產出 0 張圖（例如額度用完或逾時，但不含本機設定錯誤 exit 11 或 `--ref`），腳本會自動切換成 `krea2-turbo` 並鎖定該貼文後續圖片都走 Krea；同包先前的 `nano3` 圖需用 `--backend krea` 重生以保持畫風一致。
- **Flow 網頁匯入**：若改在 Flow 網頁以同一段 prompt 生圖或生片，可用 `image <post> --variant <name> --import-dir <dir>` 或 `video <post> --variant <name> --import-file <mp4>` 匯入，輪數、預算與審核關卡完全相同。

### 步驟 4（選配）：製作影片包

影片包以 `pack-init --video` 建立（剛好 2 組填空），首幀以 `--aspect 9:16` 生成，並確認 `gflow credits list` 至少有 40 點（2 支 × 10 點加上 2 次重抽緩衝）。**首幀沒被使用者在 Discord 接受之前，不會花任何 Flow 點數**：

```bash
# 登記影片動作模板與各組專屬填空（2 組、總空格 ≤ 3、須含 no speech）
python scripts/daily_post.py pack-motion <post> \
  --template-file motion.txt \
  --fills-file video-fills.json

# 兩張首幀選定後送 Discord 首幀驗證（接受才解鎖影片；退回必須附原因）
python scripts/daily_post.py image <post> --variant <name> --aspect 9:16
python scripts/daily_post.py pack-pick <post> <name> --round r01 --sample 1
python scripts/daily_post.py discord ensure
python scripts/daily_post.py discord send --send <post> --stage frames

# 首幀被接受後，同一個動作模板、只換填空，逐一生成 2 支（建議先生 1 支確認有效）
python scripts/daily_post.py video <post> --variant <name>

# 抽影格自己先看一次，再核准並接片成 media/final.mp4（≤ 9.5MB），最後 Discord 終審
python scripts/daily_post.py frames <post> --round r05 --out <tmp_dir>
python scripts/daily_post.py approve <post> --pack
python scripts/daily_post.py approve <post> --video
python scripts/daily_post.py compile <post> --music <track.wav>
```

若影片效果不理想或點數不足，可執行 `python scripts/daily_post.py pack-motion <post> --drop` 退回圖片包發布。

### 步驟 5：組裝文案、送進 Discord 人工審核

在貼文工作區撰寫 `copy.json`（欄位範本見 `.claude/skills/daily-post/copy-template.json`），接著組裝並送審：

```bash
# 產出 out/facebook.txt、out/x.txt、Prompt Card 與社團文案，並驗證繁體與規則
python scripts/daily_post.py compose <post>
python scripts/daily_post.py pack-verify <post>

# 選用：離線預覽完整內容與指紋，或跑橋接不送出預檢
python scripts/daily_post.py publish <post> --mode preview
python scripts/daily_post.py publish <post> --mode check

# 啟動常駐監聽程式並送出審核訊息
python scripts/daily_post.py discord ensure
python scripts/daily_post.py discord send --send <post>
```

當允許名單內的使用者在 Discord 按下 **✅ 通過並發布**，常駐監聽程式會自動重新驗算內容指紋並執行發布，再將收據寫入 `post.json`、`Daily/ledger.jsonl` 與 MySQL。

若啟用了 `DAILY_GROUP_STAGGER_HOURS > 0`（社團隔數小時再發），需在系統排程器每 15 分鐘執行一次：

```bash
python scripts/daily_post.py publish-due
```

## CLI 指令速查

### `scripts/daily_post.py`

| 指令 | 用途 |
|------|------|
| `todo [--days N] [--drop <post> --reason ...]` | 列出最近 7 天沒做完的 Reel、退回沒重做、做好沒送審與發布待處理；開新題材前先跑。`--drop` 放棄做不出來的一包 |
| `new <slug> --title "..."` | 在 `Daily/<YYYY-MM-DD>-<slug>/` 建立貼文工作區與 `post.json` |
| `pack-init <post> --template-file ... --fills-file ... --signature-file ...` | 初始化模板包並檢查空格數、字數與特色卡 |
| `pack-version <post> --template-file ...` | 升級模板版本（最多 3 版），需維持原空格與特色卡 |
| `pack-fill <post> <name> --values '{...}'` | 修改單一變體的圖片或影片填空（圖片填空最多改 2 次） |
| `pack-swap <post> <old> --fill-file ...` | 替換尚未過關的變體題材 |
| `pack-override <post> <variant> --round rNN --sample K --reason "..."` | 由使用者指名放行被 AI 退回的樣本（送審訊息會公開揭露） |
| `pack-motion <post> --template-file ... --fills-file ...` | 登記或改版影片動作模板；加 `--drop` 可退回圖片包 |
| `pack-status <post>` / `pack-verify <post>` | 檢視各變體進度／驗證圖片、公開模板與填空逐字一致 |
| `image <post> --variant <name>` | 生成圖片（支援 `--backend gflow\|krea`、`--aspect`、`--ref`、`--import-dir`） |
| `video <post> --variant <name>` | 生成影片片段（支援 `--model veo-lite`、`--import-file`） |
| `frames <post> --round rNN --out <dir>` | 從影片抽出順序影格，給作者自己先看 |
| `compile <post> [--music 檔…]` | 將核准片段硬切接成 `media/final.mp4` 並記錄 SHA-256；配樂給 1 個鋪滿整支，或每段各 1 個 |
| `review <post> --round rNN --sample K --scores '{...}'` | 登記審核分數、硬傷代碼、`--fixes` 與 `--notes` |
| `approve <post> --pack` / `--video` | 鎖定核准的圖片包或影片片段清單 |
| `compose <post>` / `compose-groups <post>` | 組裝各平台文案與 Prompt Card（含 OpenCC 簡體檢查與原創性驗證） |
| `publish <post> --mode preview\|check\|submit` | 預覽、橋接預檢或提交發布（`submit` 僅由 Discord 按鈕回呼執行） |
| `publish-due` | 排程器專用，送出已到期且仍在 24 小時內的排程社團貼文 |
| `discord ensure\|send\|serve` | 管理常駐 Discord 審核監聽程式與送審訊息 |
| `db sync\|status\|restore\|import-legacy` | MySQL 紀錄：補齊落差、看筆數、從資料庫寫回不見的檔案、把 `Prompt/` 舊頁面收進模板庫（見 [docs/database.md](docs/database.md)） |
| `status <post>` | 印出預算消耗、各 round 狀態、模板包進度與發布紀錄 |

### `scripts/inspiration_brief.py`

```bash
python scripts/inspiration_brief.py [--date YYYY-MM-DD] [--seeds 5] [--lookahead 28] [--no-write]
```

## 品質把關與發布防呆

所有機械規則集中在 [scripts/daily/manifest.py](scripts/daily/manifest.py)、[scripts/daily/pack.py](scripts/daily/pack.py)、[scripts/daily/compose.py](scripts/daily/compose.py) 與 [scripts/daily/publish.py](scripts/daily/publish.py)。

### 1. 模板包與風格設計

| 規則項目 | 現行標準 |
|------|------|
| 空格與填空長度 | 空格 ≤ `3` 個（`<小寫_底線>`）、每格填空 ≤ `32` 字元，確保讀者輕鬆套用 |
| 變體數量 | 圖片包 ≥ `4` 組；影片包固定 `2` 組 |
| 模板特色卡 | 必填 `series`、`medium`、`palette`、`light`、`framing`、`anchor`；後 5 項逐字寫入模板且每欄 ≤ `120` 字元 |
| 風格與版型輪替 | 風格與版型都收在 `data/inspiration/styles.json`，近 `7` 包不重複同風格 |
| 模板與填空上限 | 圖片／影片模板各最多 `3` 版；單一變體圖片填空最多改 `2` 次；每變體（跨所有模板版本）最多 `2` 批、每批 `1` 張：第 1 張 AI 審一次，第 2 張起交給人；人在首幀關卡退回才多給 1 批 |

### 2. AI 兩段盲審（rubric v14：每個變體最多審一次）

- **第一段（無字盲讀）**：提供 480px 寬縮圖且隱藏標題、模板與原路徑，確認外國陌生人只看圖就能理解笑點或亮點。
- **第二段（完整評分）**：四維各自達標（不看平均）且無硬傷才通過；退回時必須附可落地 `--fixes`（指向 `template` 或 `fill:<名稱>` 的逐字替換）。

| 指標 | 門檻／性質 | 說明 |
|------|------|------|
| `wow` | `≥ 7.0`（門檻） | 第一眼衝擊力與驚奇點；盲讀未講中預期笑點時上限 `6.5` |
| `want_to_try` | `≥ 7.5`（門檻） | 填空輕鬆度與換填後效果一致性 |
| `craft` | `≥ 7.0`（門檻） | 手機動態牆尺寸下無破壞驚奇的瑕疵，且符合特色卡 |
| `prompt_fidelity` | `≥ 7.0`（門檻） | 核心視覺承諾與 LOCK 兌現程度 |
| `finish` | 目標 `8.0`（軟目標） | 全尺寸精緻度檢查；低於 8 不退件，僅附說明（📝）給 Discord 參考 |
| 硬傷代碼 | 任一即退件 | `anatomy_or_count`、`garbled_text`、`watermark_or_logo`、`off_prompt`、`ip_or_real_person` |

AI 審過一次未通過、多生一張後仍有疑慮但**沒有硬傷**的變體，會把 `pack-pick` 選出的那張送進 Discord 並標示 ❓ 與原因，由人工最終拍板；AI 不會審第二次。影片包完全不經 AI，首幀與終審都由人決定，兩關退回都必須附原因。

### 3. 文案驗證與對外發布安全

- **語言與標籤**：全中文強制繁體（OpenCC 檢查）；實際使用的模型 hashtag（如 `#NanoBanana3`、`#Krea2`、`#Veo3`）必須排在前 3 個；X 文案加權長度 ≤ `280`。
- **原創性與社團規範**：禁止範本空話；社團開頭不可英文先講、不可放網址連結；`my_take` 僅放使用者本人說過的話。
- **指紋鎖定**：送審後若修改任何圖檔或文案，SHA-256 指紋會改變，舊按鈕自動失效。
- **防重發與防洗版**：已有 `published` 或 `unconfirmed` 收據的平台一律拒絕重發；已發布貼文不補發社團；每個社團每日最多 `2` 則，跨社團與跨貼文強制間隔冷卻時間。

## 專案結構與文件索引

```text
AIMediaPrompt/
├── scripts/
│   ├── daily_post.py            # 每日模板包主 CLI 入口
│   ├── inspiration_brief.py     # 每日靈感、風格與版型輪替簡報
│   └── daily/                   # 核心模組（manifest / pack / flow / krea / styles / video / compose / publish / discord_review）
├── data/
│   └── inspiration/             # calendar.json、axes.json、styles.json（風格配方 + 構圖版型）
├── config/
│   └── daily_groups.example.json # FB 社團清單範例（實際 daily_groups.json 不進版控）
├── tests/                       # pytest 單元測試（規則、備援、風格與版型輪替）
├── .claude/
│   ├── agents/                  # quality-reviewer 等子代理規格
│   └── skills/
│       ├── WORKFLOW.md          # 日常流程與規則速查
│       ├── daily-post/          # 主流程完整規格、rubric、風格聖經、寫作與審核範本
│       ├── daily-inspiration/   # 五層靈感引擎 skill
│       └── ai-radar/            # AI 影像／影視情報雷達 skill
├── Daily/                       # [git-ignored] 本機工作區、post.json、媒體、文案、ledger.jsonl
├── CLAUDE.md                    # Claude Code 專案規則
└── AGENTS.md                    # 跨 Agent 專案規則
```

### 進階文件索引

| 文件 | 內容 |
|------|------|
| [.claude/skills/daily-post/SKILL.md](.claude/skills/daily-post/SKILL.md) | 每日模板包完整操作規範與排程規則 |
| [.claude/skills/daily-post/rubric.md](.claude/skills/daily-post/rubric.md) | 審核標準（v14 單一現行版） |
| [.claude/skills/daily-post/style-bible.md](.claude/skills/daily-post/style-bible.md) | 風格配色、版型與視覺完成度指南 |
| [.claude/skills/daily-post/prompt-craft.md](.claude/skills/daily-post/prompt-craft.md) | 無字笑點、特色卡與影片動作模板寫法 |
| [.claude/skills/daily-post/reviewer-brief.md](.claude/skills/daily-post/reviewer-brief.md) | 派給 `quality-reviewer` 的兩段盲審簡報範本 |
| [.claude/skills/daily-inspiration/skill.md](.claude/skills/daily-inspiration/skill.md) | 五層靈感引擎與「想模仿測試」 |
| [.claude/skills/ai-radar/SKILL.md](.claude/skills/ai-radar/SKILL.md) | AI 模型、優惠與影視技巧情報蒐集流程 |
| [docs/database.md](docs/database.md) | MySQL 紀錄：設定、資料表、常用查詢 |
| [.claude/skills/WORKFLOW.md](.claude/skills/WORKFLOW.md) | 精簡版每日流程與不變量對照表 |

## 測試與常見排查

### 執行測試

```bash
pytest -q
```

測試涵蓋模板包驗證、風格與版型輪替、`gflow` → `krea` 備援、文案原創性檢查、Discord 按鈕指紋驗證與排程社團發布，均不依賴外部網路。

### 常見排查

- **Discord 按鈕失效或 `discord ensure` 回報 `stale`**：代表常駐監聽程式是在 `scripts/daily/` 修改前啟動的，請依提示結束該 PID 後重新執行 `python scripts/daily_post.py discord ensure`。
- **`gflow` 回傳 exit 11 且沒有切換成 Krea**：exit 11 表示本機 gflow profile 被佔用或設定異常，屬於本機衝突而非生圖失敗，等前一個 gflow 結束後重跑即可。
- **影片生成被拒絕**：確認起始圖已過關、模型使用 `veo-lite`（已退場的 `omni-flash`、`veo-fast`、`veo-quality` 會直接被擋下），且 `gflow credits list` 餘額足夠。
- **發布收據出現 `unconfirmed`**：代表橋接請求在送出階段逾時或回傳異常，無法確認平台是否已發文。請先到該帳號手動確認，切勿強制重發。
- **開啟 `DAILY_GROUP_STAGGER_HOURS` 後社團沒有自動發文**：確認系統排程器已固定每 15 分鐘執行 `python scripts/daily_post.py publish-due`，且沒有超過 24 小時寬限期。
