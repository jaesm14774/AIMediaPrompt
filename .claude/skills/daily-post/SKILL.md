---
name: daily-post
description: 每日變現貼文主流程（v4）：選題公式 → 模板 + 4 組填空 → Krea/gflow 生 4 張 → 獨立審核（附可落地 fixes）→ 優化 → 組 FB/X 文案 + Prompt Card → 送 Discord 審核，按「通過並發布」即自動發到個人 FB 與 X。取代舊的 full-pipeline。
---

# Daily Post：每天一則「收藏型」模板包貼文

唯一目標：**長久穩定地每天產出「讓人想模仿」的 AI Media Prompt 模板包**，累積會收藏、會分享的受眾，並讓每一則貼文可量測。不保證收益：Meta 營利資格是邀請制，看「合格觀看」。本流程保證的是穩定產出、品質把關、不踩原創性與版權、每篇有收據。

**整體經營方向（2026-12-11）見 `Radar/direction.md`；情報與技巧用 `ai-radar` skill 累積。**

**方向（使用者 2026-12-10）：受眾是全世界。** 只看圖或影片就懂：幽默、有趣、漂亮、有美感，沒有語言隔閡（Bug Capoo 只是「不靠文字」的比喻，**不做固定角色或吉祥物**）。本頁是 AI media prompt 教學，**圖片 prompt 和影片 prompt 都教**：畫面講笑話，文字只留可複製的模板與填空。Kirby 系列已停止發到個人專案。

**使用者 2026-12-18：** 他最愛的是每種風格與配色都不同、卻都像精品的作品；貼文要帶給觀看者喜悅、讓人直接想「我也要生成」，而且能長久做下去。所以每包除了一個一秒看懂的點子，還要有一個**設計過的風格**，從 `data/inspiration/styles.json` 輪替（做法見 `style-bible.md`）。幽默只是喜悅的一種，漂亮、療癒、驚嘆也算。

腳本入口：`python scripts/daily_post.py <new|pack-init|pack-version|pack-fill|pack-motion|pack-status|image|video|frames|review|approve|compile|compose|publish|discord|status>`（`PYTHONUTF8=1`）。規則集中在 `scripts/daily/manifest.py`、`pack.py`，不要在 skill 裡另外發明門檻。標準見 `rubric.md`（最新 v12）；風格配方與配色構圖規則見 `style-bible.md`。

## 使用者要求 2026-12-14：先給他看、只改他指的地方

審核門檻與 Discord 人工審核照下面原規定，不放寬。多加這幾步，讓使用者更早看到、更少重生：

1. 先生 1 張就傳給使用者看（SendUserFile），他點頭或指出要改哪裡，才生其他 3 張。
2. 他指出哪裡要改，就只改那一處、從現有版本出發。
3. 審核沒過時，不自行重生、改模板或換題材：停下來，把現有圖和一句原因給使用者，由他決定。
4. 排程執行（沒有人回覆）時：每個變體照 rubric v11 最多兩輪（4 選 1，再精修一輪），全部傳給使用者。兩輪後仍沒過、但沒有硬傷的，照樣送 Discord 並標 ❓ 與原因，由他決定（使用者 2026-12-14 改）；只有硬傷的不送，停下來回報。

## 鐵則

1. **成品是「模板包」**：圖片包＝一個模板（`<空格>`）+ ≥ 4 組填空 + 4 張同公式不同題材的圖；影片包＝圖片包再加一個**影片動作模板**（image-to-video，帶自己的影片填空如 `<action>`）+ **每一組填空各一支片段**（使用者 2026-12-10）。每個變體的 prompt 由「模板 + 填空」機械產生，不手寫（`image --variant`、`video --variant`）。
2. **原創主體，不用 IP 角色**（版權與 Meta 原創性）。IP 只在使用者當次明確指定時用，且不進營利路徑。
3. **創意優先**：先想「oh my god、我也想畫」的公式，再選模型。AI 審核只篩掉明顯不行的（四維各自及格，見 rubric），**最終關卡是使用者在 Discord 按鈕**。
4. **審核意見必須能落地**：退回一定附 `--fixes`（target / 原句 / 新句，正面描述）。優化 = 改模板（最多 3 版）或改單一填空（每個最多 2 次），不是換概念、不是原樣重抽。三版用完才放棄公式。
5. 審核者不是寫 prompt 的人：派 `quality-reviewer` 子代理，用 `reviewer-brief.md`，分數原樣登記。
6. 對外貼文以 emoji 與英文 prompt 為主，不寫中英對照長文；有出現中文時一律繁體、中文在前，compose 用 OpenCC 檢查簡體。
7. **對外發布只有一條路：送進 Discord，由 `discord_review_allowed_user_ids` 內的人按「通過並發布」**（使用者 2026-12-08 指示，取代舊的「對話中同意再 submit」）。訊息裡附全部圖片 + FB/X 原文 + 指紋；內容送審後被改過，按鈕自動失效。**你自己不會、也不能按通過**；`publish --mode submit` 只在按鈕回呼裡執行。
8. **生圖只用兩個模型：gflow `--model nano3` 或本機 `--backend krea`（Krea2），兩個都可以**（使用者 2026-12-10）。一包的全部變體用同一個後端。**gflow 一張都沒生出來（額度用完、逾時等）時，`image` 指令會自動改用 Krea，之後同一篇都走 Krea**（使用者 2026-12-13）；切換後，這篇先前的 nano3 圖（即使已過關）不再算數；看到「整包要用同一個後端」警告，就把列出的變體用 `--backend krea` 重生。Krea 也失敗就停下來回報（它說要重啟 ComfyUI 時照實轉告，不自己重啟）。**不得改用 nano2／nano21／nano-pro／其他模型。** 影片用 gflow `veo-lite`（i2v），**花 Flow 點數**（2026-12-10 實測報價一支 10 點），起始圖必須先審過才生影片。
9. **所有發布的圖片必須由公開的模板 + 公開的填空逐字產生**，不能私下改 prompt；發布前 `pack-verify` 必須 ok（publish 與送審也會自動檢查）。
10. **hashtag 必須包含實際使用的模型並排在前 3 個**（krea2-turbo→#Krea2、nano3→#NanoBanana3；影片 veo-lite→#Veo3、omni→#GeminiOmni，影片包兩個模型標籤都要）；compose 會強制檢查。
11. 生圖失敗不自動重試（上面第 8 條的自動改用 Krea 是唯一例外，不要再拿 gflow 重送）；不使用已退場模型 `omni-flash` / `veo-fast` / `veo-quality`。
12. **風格每包換、7 包內不重複；構圖也要選版型（使用者 2026-12-18、12-19）**：每天選題前先跑 `python scripts/inspiration_brief.py`（`PYTHONUTF8=1`），從簡報「3b. 風格輪替」的候選挑一個配方，`medium`／`palette`／`light` 逐字寫進模板與特色卡；構圖可換的配方再從「3c. 版型」挑一個，用它的 `framing` 取代配方預設的（鎖定構圖的配方照自己的），且不要與 3c 列出的近 7 包排法相同。版型是範本、不是限制（使用者 2026-12-19 看完 18 張試做成品後說的）：3c 的候選只是建議，18 個任選、微調 `framing` 或自己設計都可以，只要說得出視線怎麼走、仍逐字寫進模板與特色卡；有試做圖的先看 `Daily/layout-trials-2026-12-19/media/<版型 id>.png` 再寫模板。不要每天臨時發明風格，也不要落回模型預設的 3D 味與「置中、正面、全身」。待試的配方、沒有試做圖的版型、尚未驗證的 `framing_alt` 先生 1 張看手感，生不出就換下一個。

## 流程

### 0. 預檢（唯讀）
- ComfyUI Krea：`curl http://127.0.0.1:8188/system_stats`；gflow：`gflow auth status`。
- 發文橋接：`curl http://127.0.0.1:9225/health`（mediaoverload 的 Chrome CDP bridge；沒活就依 `mediaoverload/docs/browser-cdp-publishing-guide.md` 啟動並登入）。
- Discord 設定從 `mediaoverload/media_overload.env` 執行時讀取（token／頻道／允許名單），不複製、不印出。

### 1. 選公式（每天 1 個主公式 + 2 個備胎）
**題材天天往外開（使用者 2026-12-10）**：不從表現好的貼文延伸變形，也不同公式再做一輯；題材沒有固定清單。累積的是手藝（怎麼讓陌生題材一秒看懂、好填、好看），不是題材。選題前把最近 10 包的視覺機制與生活領域列成「已探索地圖」，3 個候選都要在地圖外、彼此不同機制也不同領域。靈感可來自 `Daily/backlog.md` 還沒做的點子、網路上有趣的 prompt（**換一個概念**實作，不照抄）、日常觀察；`Daily/ledger.jsonl` 與 `Post/shared` 只拿來學「為什麼讓人停下來」，不沿用題材。缺靈感時先跑 `python scripts/inspiration_brief.py`（時節日曆 + 碰撞種子 + 近期退回原因與已用題材），再依 `daily-inspiration` skill 的「想模仿測試」篩，換成原創概念後寫進 backlog。
好公式 = 一格畫面同時看到「原因」和「後果」的笑點 + 空格明顯可換 + 圖上沒有任何文字 + **不需要語言或在地知識就看得懂**（吃、睡、寵物、嬰兒、上班、手機、天氣、重力、愛面子這類全世界都有的事；只是例子，不是題材清單）。捷運、夜市、招牌文化、節慶、時事梗等要看懂得先知道背景的一律不選；`inspiration_brief.py` 的台灣熱話只在能改成通用笑點時才用。**跨天不重複（使用者第 8 次裁決）**：每天的**核心視覺機制**要和近幾天不同，不只換主體。選題前先列出最近 7 包各用了哪個機制（`rubric.md`「驚奇從哪裡來」的清單，例如尺度／容器反差、物件變身、寫實渲染×荒謬造型、情緒／身分反差、材質轉換、版面型素材），候選以不同機制領頭；盲評時給審核者這份清單，凡被配對到最近兩包同一招的一律淘汰。讓觀眾想追的理由是「每次都有沒看過的點子，而且抄得動」，每篇讓人多學到一招。
**同時選風格（使用者 2026-12-18）**：簡報（`inspiration_brief.py`）的「3b. 風格輪替」列出近 7 包用過的風格與今天的 3 個候選（約兩個待試、一個看過成品的）。選好機制後，從候選挑最搭的一個；配方的 `medium`／`palette`／`light` 逐字寫進模板與特色卡；`framing`：構圖可換的配方用簡報「3c. 版型」今天 4 個候選之一（範本，可微調或自創）的 `framing` 取代，鎖定構圖（簡報標 🔒）的照配方的；`anchor` 依概念微調（仍要逐字寫進模板）。配方與版型的狀態都誠實：配方 `untested`、版型標「待試」都是沒生過圖，先生 1 張看手感；版型有「看成品」的先看圖再寫模板；生不出配方的樣子就換下一個，不硬救。配色（主色 2–3 個加一個重點色，重點色放在原因物或主角）、構圖與不用文字的收尾裝置見 `style-bible.md`。

### 2. 寫模板與 4 組填空
- **先用一句英文寫下「觀眾應該看到的笑點」**（不含專有名詞），生圖後拿它和第 3 步的盲讀結果比對。笑點寫法見 `prompt-craft.md`「無字笑點」。
- 模板：英文 prompt，空格用 `<小寫_底線>`，核心視覺承諾與 LOCK 寫在模板（`prompt-craft.md`）。**輕鬆填原則（使用者第 6、7 次裁決）：空格 ≤ 3、每格填空 ≤ 32 字元（一個詞或一小句），創意與畫面機關（鏡頭、光線、風格、生活小動作、彩蛋）全部寫死在模板；使用者只換「主體」與「地點／材質」，換填後效果要幾乎一樣。** `pack-init` 會機械擋下長句填空。
- 先做**純文字結構關卡**再生圖：把 3–5 個模板方向（各附 4 組示範填空）丟給盲評，評填空輕鬆度、換填一致性、驚艷度、是否氾濫；同時給審核者近期機制清單做查重（成功範例的是**結構**：兩格短詞、機關寫死，不是它的題材）。
- 填空：4 組換**主體或場景**（不必再跨文化），每組 `{name,label,values}`；示範圖用原創／泛用主體，不用 IP。
- `new <slug> --title ...` → `pack-init <post> --template-file ... --fills-file ... --signature-file ...`。特色卡寫法見 `prompt-craft.md`「模板特色卡」：系列名、畫材、配色、光線、構圖、錨點，後五項逐字寫進模板，換填後仍是同一個系列。風格配方與版型的 `checks`（簡報 3b、3c 印出的「驗收點」）附進審核簡報，只用來寫 `finish` 的 `notes`，不是新門檻。

### 3. 生成 → 審核 → 優化
**審核分兩段，順序不能顛倒：**
- **審核只看手機大小**（使用者 2026-12-10：只擋醜、平淡、沒亮點、不吸引人；放大才看得到的不管）：A、B 兩段都給縮圖，`ffmpeg -y -v error -i <原圖> -vf scale=480:-2 <暫存資料夾>/1.jpg`。
- **精緻度另外看全尺寸**（rubric v11）：B 段同時給原圖路徑，只用來打 `finish`。`finish` 不到 8 只寫 `--notes`，不退件、不重抽到過為止。
- **A. 無字盲讀**：縮圖放暫存資料夾、命名 `1.jpg`、`2.jpg`（原路徑會透露題材），只給 `quality-reviewer` 圖片路徑與 `reviewer-brief.md` 的「第一段」，不給標題、模板、prompt。
- **B. 完整評分**：另派一次，依「第二段」給模板與 prompt。A 的盲讀沒講中預期笑點的變體，`wow` 上限 6.5（未過 7.0 即退回），並附模板級或填空級 fix。
```
image <post> --variant <name> --backend gflow --model nano3   # 第 1 輪：自動生 4 張（一張一張生，共 4 次；4 選 1）
#   或 image <post> --variant <name> --backend krea            # 整包同一個後端；影片包兩者都要加 --aspect 9:16
→ A 無字盲讀 → B quality-reviewer 並排挑最好的一張評分（含 finish；沒過的附 fixes）
→ review <post> --round rNN --sample <挑到的那張> --scores '{...,"finish":7.4}' --hard-fail <代碼> --fixes '[{...}]' --notes '還差在哪' --reviewer quality-reviewer
→ 最多再一輪（自動 2 張）：
#   過關但 finish < 8 → image <post> --variant <name> --ref media/rNN_k.png   # 以最佳張精修（只有 gflow；Krea 就原樣再生 2 張）
#   4 張都沒過 → 套用 fixes（fill:<名稱> → pack-fill；template → pack-version，全變體重生、輪數重算）再生
→ pack-status 的 ready=true（每個變體都有要送的那張）：approve <post> --pack → 送 Discord
#   兩輪後仍沒過、沒有硬傷的變體會以最佳張送出，訊息標 ❓ 與原因；精緻度不到 8 的標 📝。使用者決定，不再重抽。
#   互動時（使用者在線）審核沒過，照上方第 3 點先問他，不自動跑第 2 輪。
```

### 3b. 影片包（每週二、五；圖片包四張全過之後才做）
前提：`gflow credits list` ≥ 60（4 支 × 10 點 + 2 支重抽）且本包圖片用 `--aspect 9:16` 生成；不符就照圖片包發，回報原因。
1. 寫**影片動作模板**與**每組的影片填空**（寫法見 `prompt-craft.md`「影片動作模板」）：影片模板可沿用圖片空格，並**一定要帶 1–2 個影片專屬空格**（例如 `<action>`），影片包固定 4 組填空，總空格 ≤ 3、每格 ≤ 32 字元、4 組的影片 prompt 彼此不同。`pack-motion <post> --template-file motion.txt --fills-file video-fills.json`（`{"<變體名>": {"action": "..."}}`）。
2. **每一組填空各生一支**（`video <post> --variant <name>`，每支 10 點）。**先生一支、審過再生其他三支**：模板有問題要在花掉其餘點數前改。prompt 逐字＝影片模板代入該組填空，**不附加任何隱藏文字**。
3. 審核：`frames <post> --round rNN --out <暫存資料夾>` 抽 6 格（檔名 1.jpg..6.jpg），照 `reviewer-brief.md`「影片」兩段審，再用 `review` 登記。審核者聽不到聲音，由使用者在 Discord 開聲音確認。
4. 不過的修法：只有某一組不行 → `pack-fill <post> <name> --values '{"action":"..."}'`（只作廢那一支）；模板問題 → 再跑 `pack-motion`（最多 3 版，已生的片段全部作廢）。整包最多 6 支（60 點）。版本、預算或點數用完 → `pack-motion <post> --drop` 退回圖片包發；`copy.json` 若已寫，拿掉 `#Veo3` 再 `compose`。
5. `approve <post> --video` → `compile <post>`（4 支依圖片順序硬切接成 `media/final.mp4`，≤ 9.5MB，不加字卡）。

### 4. 文案（`copy.json`，欄位見 `copy-template.json`）
只需要 `hook`、`hashtags`、`x_text`（`cta` 選填）。版型由 `compose` 固定：一行 hook → Prompt 模板 → 4 組填空 → hashtag。**不寫**價值說明、空格說明、設計巧思、變化玩法、中英翻譯。
- `hook`、`x_text`：一行。emoji 為主，可加一句很短的英文真人反應或實驗心情（像剛玩出新招的人在分享）；不解釋笑點。圖看不懂就改圖，不要靠文字解釋。
- 填空的 `label` 用 emoji（例 `🐱☕`），不用中文題目。
- **原創性（2026-12-12）**：Meta 會降觸及「重複、微改」的內容，同一段話貼五個地方最容易被判成重複。`compose` 會擋：
  - `hook` 與社團開頭不能英文先講；中文或 emoji 先講（個人頁 `hook` 用 emoji 起頭時，後面可接那句很短的英文反應；社團開頭的英文字母超過一半就退回），英文 Prompt 留在模板區和最後一張卡。
  - `my_take`（選填）：使用者自己的一句話，排在 hook 下面。只用使用者說過的話或他當天的反應；沒有就不寫，**不要替他編**。
  - `group_hooks`（選填）：每個社團各一行不同的開頭（換掉第一行，模板、填空、圖片不變，完整 Prompt 仍在內文；key 用 `config/daily_groups.json` 的 short）。寫了就每個社團都要寫、彼此不同、也不同於個人頁 hook。沒寫時社團照舊用個人頁全文。
  - 範本空話（`compose.BANNED_PHRASES`，例如「不看後悔」「史上最強」）出現就退回。
  - 跟最近 5 則貼文一字不差的 hook／cta 句子不擋，但會寫進審核訊息提醒換掉。
- **不用投票式、「留言 X 才給」、按讚分享換東西的 CTA**：Meta 內容營利政策把這類互動誘餌列為不可營利（<https://www.facebook.com/business/help/1348682518563619>）。預設不放 `cta`。
- hashtag 以英文為主，模型標籤仍在前 3 個。
- 模板與文案避免 `destroyed`、`wrecking`、「破壞」這類字眼：Meta 受限類別含「損毀財產」。要拍闖禍就寫動作（`knocking over`、`making a mess`）。
- FB 發 4 張圖 + Prompt Card；X 受 280 加權字限制，發最強 3 張 + Prompt Card（模板在卡片上）。AI 生成標示由版型自動帶上；不宣稱未驗證的事。
- 影片包的 `copy.json` 欄位相同；版型自動排成「① 圖片模板 → ② 影片模板 → 每組的圖片＋影片填空」。FB／社團發影片（模板在內文）；X 只發影片和那一行字（影片和圖片混放未驗證）。Meta 政策把「靜止圖連續播放」與循環影片列為不可營利：**不要把靜態圖串成影片**，片段要有看得見的動作與結果。

### 5. 送審與發布
```
compose <post>
python scripts/daily_post.py discord ensure                  # 確保常駐監聽程式在跑（脫離終端機；Daily/.discord_listener.log）
python scripts/daily_post.py discord send --send <post>      # 送審後結束；常駐程式 20 秒內掛上按鈕
```
- 按 ✅：重算指紋 → 搶占狀態 → `publish.run(mode="submit", confirm=指紋)` → 回覆收據。按 ❌：跳出視窗填原因，記進 `post.json`，下一版依原因改。
- 重啟後 `discord serve` 會把 `post.json` 裡 `review.status=pending` 的貼文按鈕重新掛上，晚按也有效。
- **被退回且附原因時，直接重做重送（2026-12-09 起）**：使用者在 Discord 按 ❌ 並填原因後，不必再問，直接依原因重做：新工作區 `<原 slug>-v2`（同公式改寫或換公式），走第 2–5 步重新審核、送審。原貼文的 rejected 紀錄保留；同一個原貼文最多重做 2 次，第 3 次仍被退回就停下來請使用者決定方向。退回沒附原因時不重做。重做版同樣只由使用者按「通過並發布」發布。
- 收據寫入 `post.json` 與 `Daily/ledger.jsonl`；`unconfirmed` 要人工到帳號確認，絕不重發。
- **社團（2026-12-10 起社團規則改了）**：`compose` 會一併產出社團版（`out/group.txt`）。社團（清單在本機 `config/daily_groups.json`，不進 git）與個人專頁發**同一份內容**：同樣的 FB 長文（Prompt 模板直接放內文）、同樣的圖片與順序（Prompt 卡最後一張）；只有 X 用短文。社團清單與 id 由 `publish.load_groups()` 讀本機設定檔（檔名安全的平台鍵 `fbgroup_<id>`，各自獨立收據）；舊貼文沒有社團版時只發個人頁與 X。**已經發出過的貼文不補發社團**（使用者 2026-12-10）：事後 `compose-groups` 或新增社團都不會送出，只有當批試過但失敗的社團能重試；因每日上限延後、或批次中途中斷而沒輪到的也不補。社團之間隔 `GROUP_GAP_SECONDS`（5 分鐘），每個社團一天最多 2 則。**個人頁先發、社團隔幾小時（選用，預設關閉）**：設 `DAILY_GROUP_STAGGER_HOURS=3` 後，按 ✅ 當下只發個人頁與 X，四個社團記成排程（每個晚 3 小時），由排程器每 15 分鐘跑一次 `python scripts/daily_post.py publish-due` 送出；只發同一次 Discord 核准、內容指紋沒變的版本，過期超過 24 小時就放棄（不補發）。**要先把 `publish-due` 排進工作排程器再打開**，否則社團永遠不會發。有 `group_hooks` 時各社團的全文在 `out/fbgroup_<id>.txt`，審核附檔是合併的 `groups_review.txt`。**不得在文案放連結或宣傳**（社團都禁止；compose 會擋網址）。社團發文橋接在 mediaoverload（`facebook_group` + 數字 group_id），改了橋接要重啟。社團是主要觀眾來源（2026-12-10 實測約九成瀏覽）；**社團最多就這四個，不要再加**（使用者 2026-12-10：再多會被降觸及）；版規見本機 `Daily/groups.md`。新加入、尚未實際發過的社團：第一則貼文送審前先跑 `publish <post> --mode check`。
- YouTube 尚未接上（需 `mediaoverload/utils/generate_youtube_token.py`）。**影片貼文的上傳尚未實際發過**：橋接會直接上傳 mp4，送審前先跑 `publish <post> --mode check`（只填不送）；失敗就回報，不要改用別的方式發。

### 6. 回饋（每週）
**暫停：約 1 萬追蹤前不抓瀏覽量與收益、不拿它做決策（使用者 2026-12-11）；以下做法之後再啟用。Discord 退回原因照常用來校準。**
從創作者主控板（`professional_dashboard/content/content_library`，只讀）把每則的**合格觀看、每千次瀏覽追蹤數、收藏、分享、收益**填回 ledger，用來找出哪些**手法**有效（縮圖構圖、填空設計、笑點結構），下次套在沒做過的題材上；表現好的公式不重做、不衍生；**不要用反應數判斷**。不合格原因看 `professional_dashboard/earnings/earnings_rate`。Discord 退回原因拿來校準 rubric。

## 每日排程
排程任務 `daily-prompt-pack`（每天 10:04，本機，需 app 開著且電腦醒著）自動走完 1–5 步並送 Discord；發布仍要使用者按通過。

## 發文節奏
個人 FB 與 X 每天 1 則模板包；其中每週二、五做影片包（點數不夠就改做圖片包）；同日多篇間隔 ≥ 30 分鐘。**Reel 不加頻**（2026-12-10 實測合格觀看只有 5，94% 觀看太短）：觀看少於 5 秒不算合格、影片少於 10 秒不計收益，所以第一幀就要看得懂笑點。
