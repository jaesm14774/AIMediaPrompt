---
name: daily-post
description: 每日變現貼文主流程（v5）：選題公式 → 模板 + 填空 → 圖片包 4 組各 1 張／影片包 2 張首幀 → AI 審一次、最多多生一次，之後交人 → 影片包經 Discord 首幀驗證後生 2 支片 → 組文案 → Discord 終審，使用者按「通過並發布」後發到個人 FB 與 X。取代舊的 full-pipeline。
---

# Daily Post：每天一則「收藏型」模板包貼文

目標：**每天穩定產出一包讓人想模仿的 AI Media Prompt 模板**，累積會收藏、會分享的受眾，每則貼文可量測。收益看 Meta 是否邀請營利，以合格觀看為依據。

**成品要做到**
- 全世界只看圖或影片就懂：幽默、有趣、漂亮、有美感。畫面講笑話，文字是可複製的模板與填空。圖片 prompt 和影片 prompt 都教。
- 每包一個新點子＋一個設計過的風格。喜悅可以是笑、漂亮、療癒或驚嘆（使用者 2026-12-18）。
- 每包換主角與題材；Kirby 系列留在個人專案之外（使用者 2026-12-10）。
- 經營方向見本機 `Radar/direction.md`（有就讀）；情報用 `ai-radar` skill 累積。

腳本入口：`python scripts/daily_post.py <todo|new|pack-init|pack-version|pack-fill|pack-motion|pack-pick|pack-status|pack-verify|image|video|frames|review|approve|compile|compose|publish|discord|status>`（`PYTHONUTF8=1`）。**門檻與上限以 `scripts/daily/` 的程式為準。** 缺檔案、欄位或格式時，照訊息補齊再跑；碰到批數、填空修改次數、審核次數、硬傷、點數、首幀接受或發布核准的上限，停在這裡回報使用者（影片做不出來的退路照 3b 第 7 步）。`pack-override` 與 `pack-swap` 只在使用者指示時執行。

必讀：`rubric.md`（審核標準）、`reviewer-brief.md`（派審核者）、`prompt-craft.md`（寫 prompt）、`style-bible.md`（風格與版型）。查案例才讀：`lessons.md`、`history.md`。

## 發布與帳號的範圍（其他檔引用這裡）

1. **代理的工作到 Discord 送審為止。** 發布由 `discord_review_allowed_user_ids` 內的人按「通過並發布」完成（使用者 2026-12-08），首幀由他按「接受首幀」。✅ 與「接受首幀」由使用者本人按；`publish --mode submit` 只由按鈕回呼執行（開啟延後發社團時，`publish-due` 送出同一份已核准的社團內容），對外發文只走這條流程，其他管道只做唯讀檢查。送審後內容有更動，重新送審。
2. **每個平台發一次。** 有 `published` 或 `unconfirmed` 收據就算完成；`unconfirmed` 由人到帳號確認。
3. **社團只發當批輪到的那幾個。** 清單固定最多四個；每個社團每天最多 2 則、間隔 5 分鐘；只有當批試過但失敗的可以重試。文案只放內容本身（社團版規禁連結與宣傳）。
4. **內容用原創主體、中性動詞、真實陳述。** IP 只在使用者當次指定時用，且限非營利貼文。互動靠內容本身（[Meta 政策](https://www.facebook.com/business/help/1348682518563619)把投票、「留言 X 才給」、按讚分享換東西列為不可營利）。闖禍寫成動作（`knocking over`），取代 `destroyed`、`wrecking`、「破壞」。`my_take` 只放使用者說過的話，沒有就留空。
5. **中文一律繁體。**
6. **公開什麼就生成什麼**：發布的圖片與影片由公開模板＋公開填空機械產生，`pack-verify` ok 後發布。
7. **秘密留在原處**：Discord 設定只在執行時從 `mediaoverload/media_overload.env` 載入使用；指令輸出、日誌、貼文與回報一律只寫變數名稱。

## 審核與重生上限（使用者 2026-12-20：人看得比 AI 準，AI 審一次）

1. 圖片包每個變體生 1 張 → `quality-reviewer` 審一次 → 沒過就依 fixes 多生 1 張 → 作者看過沒有硬傷，用 `pack-pick` 交給使用者決定（標 ❓）。每個變體的批數跨模板版本合計最多 2 批。AI 已過關的變體即定案。
2. 改模板會讓所有變體重生、各用掉第 2 批，所以單張的問題優先改填空。
3. 影片包的首幀與影片由使用者在 Discord 決定。
4. 使用者退回（首幀或終審）都附原因；依那個原因修，沿用原題材。人退回首幀會多給一批生圖額度。
5. 額度用完仍沒過：停在這裡，把現有圖和一句原因交給使用者決定下一步。
6. 先把圖傳給使用者看（SendUserFile），他指哪裡就改哪裡（2026-12-14）。
7. **Flow 額度**：同一個 project 約 7–9 張圖會回 403（`UNUSUAL_ACTIVITY`，冷卻 30–60 分、不扣點）。圖片少而準，影片前把額度留給影片。

## 通用心得（只寫方法，題材與畫風每包自己決定）

1. **重做前把退回原因拆成「保留／修改／拿掉」三行。** 使用者稱讚或說不用改的元素原樣保留，動他指出的那一處。
2. **構圖配合笑點類型。** 有因果事件的點子要看得出前因後果與人物朝向的變化；單純表情或造型反差適合置中靜態構圖。鎖定構圖的風格讓事件看不清楚時，換風格或自行設計 `framing`。
3. **場合要日常、一句話說得出來**；讓事件成立的關鍵道具與環境線索留在畫面裡。
4. **主角和道具是同一件事**：道具依該角色的喜好或天性挑，寫填空時逐組說得出「為什麼是它配這個」（使用者 2026-12-27）。
5. **填空物件彼此顏色分得開、輪廓一眼認得出**，多數與背景明顯分離。
6. **改了構圖或場景時，先生 1 張確認方向。**
7. **AI 分數用來確認笑點看得懂**；「構圖死板」「場景脫離日常」在選題與構圖階段自己先檢查，最終以使用者為準。
8. **生圖後先量實際尺寸**。`image` 印出短邊不到 500 的 `[WARN]`（多半存到預覽檔）就放大原圖。

## 鐵則

1. **成品是「模板包」**：圖片包＝一個模板（`<空格>`）+ 4 組填空 + 每組 1 張圖；影片包（`pack-init --video`，剛好 2 組填空）＝2 張首幀 + 一個影片動作模板（image-to-video，帶自己的影片填空）+ 2 支片。每個變體的 prompt 由「模板 + 填空」機械產生（`image --variant`、`video --variant`）。
2. **主體原創**（範圍 4）。
3. **創意優先**：先想「oh my god、我也想畫」的公式，再選模型。最後由使用者在 Discord 決定。
4. **審核意見要能照做**：沒過的圖附 `--fixes`（target／原句／新句）。優化路徑是改模板（最多 3 版）或改單一填空（每個最多 2 次），沿用同一個概念；三版用完就停下回報。
5. **審核與寫作分開**：派 `quality-reviewer`，用 `reviewer-brief.md`，分數原樣登記。
6. 對外貼文以 emoji 與英文 prompt 為主；出現中文時中文在前，內容精簡。
7. **發布由使用者按鈕完成**（範圍 1）。
8. **生圖用 gflow `--model nano3` 或本機 `--backend krea`（Krea2）**，一包用同一個後端。gflow 一張都生不出來時 `image` 自動改用 Krea 並把整篇固定在 Krea（使用者 2026-12-13），照警告用 `--backend krea` 把先前的變體重生。Krea 也失敗就停下回報（它要求重啟 ComfyUI 時照實轉告，由使用者重啟）。影片用 gflow `veo-lite`（i2v，一支 10 Flow 點），起始圖過關後生。
9. **逐字產生**（範圍 6）。
10. **hashtag 前 3 個含實際使用的模型**（#Krea2、#NanoBanana3、#Veo3、#GeminiOmni；影片包兩個模型都要）。
11. **一次生成一次結果**：失敗時的自動備援就是第 8 條的 Krea。模型清單就是第 8 條的 nano3、Krea2、veo-lite。
12. **風格每包換、7 包內各不相同，構圖選版型**（使用者 2026-12-18、12-19）：選題前跑 `python scripts/inspiration_brief.py`，照「3b. 風格輪替」「3c. 版型」挑，寫法見 `style-bible.md`。版型是範本：清單裡任選、微調或自創都可以，說得出視線怎麼走、逐字寫進模板與特色卡即可。待試的配方與版型先生 1 張看手感，生不出就換下一個。

## 流程

### 0. 預檢（唯讀）
- ComfyUI Krea：`curl http://127.0.0.1:8188/system_stats`。
- gflow：以 `gflow credits list` 讀得到點數為準（`gflow auth status` 偶爾誤報未登入）。
- 發文橋接：`curl http://127.0.0.1:9225/health`（沒回應就依 `mediaoverload/docs/browser-cdp-publishing-guide.md` 啟動並登入）。
- **先收尾再開新題材**：跑 `daily_post.py todo`（看最近 7 天），依序處理：沒做完的 Reel → 被退回待重做的（建 `<原 slug>-v2`）→ 做好待送審的。今天做了收尾就以它為今天的成品；使用者當次指定要新做一包時，照他的指示。畫不出來或決定放棄的用 `todo --drop <post> --reason "原因"`。「發布待處理」只列給使用者，重送與重發由使用者決定。

**接續沒做完的 Reel**（最近 7 天、影片包、尚未送終審）：先 `pack-status <post>`，從第一個沒完成的步驟接著做，沿用已完成的部分。
- `frames_review.status` 是 `accepted`：照 3b 第 4–6 步補完，已有片段的那組沿用；要生片時先確認點數。`publish --mode check` 預檢失敗仍照常送終審，回報寫明。
- `rejected`：先看退回之後是否已重生過（比 round 時間與 `pack.human_picks`），有就挑好送驗證，沒有就依使用者的原因重生首幀 → `pack-pick` → 再送 `--stage frames`。
- `pending`：等使用者按，保持原樣。

### 1. 選公式（每天 1 個主公式 + 2 個備胎）
- **每天開新題材**（使用者 2026-12-10）：累積手藝，題材往沒做過的地方走。表現好的貼文拿來學手法。
- 先把最近 10 包的視覺機制、生活領域、主角類型列成「已探索地圖」，3 個候選都在地圖外、彼此機制與領域不同。最近 3 包同一類主角或同一招時，至少一個候選換掉它；簡報「避雷」段列出的重複招式，今天換別的演法。
- 候選以不同的核心視覺機制領頭（`rubric.md`「驚奇從哪裡來」）；盲評時給審核者最近機制清單，撞到最近兩包同一招的換下一個。
- 好公式＝一格同時看到「原因」和「後果」＋空格明顯可換＋畫面純圖像＋**全世界的人靠日常經驗就懂**。先寫一句「全世界都經歷過＿＿」，笑點是把那件事誇張化。
- 台灣熱話要能改寫成全球通用的笑點才採用。
- 笑點來自**有角色故意來亂或出乎意料、表情俏皮的互動**（使用者 2026-12-17）；動作放大或物品放大要搭配這樣的互動才成立。俏皮的演法每包換。
- 使用者覺得「物品或食物裡藏一個世界」做太多了，選別的機制。
- 靈感：`Daily/backlog.md`、網路上有趣的 prompt（換一個概念實作）、日常觀察、`daily-inspiration` skill。
- **同時選風格**（鐵則 12）：選好機制後從候選挑最搭的；重點色給原因物或主角。

### 2. 寫模板與填空（圖片包 4 組、影片包 2 組）
- 先用一句英文寫下「觀眾應該看到的笑點」，生圖後拿來和盲讀比對。
- 模板：英文 prompt，空格 `<小寫_底線>`。**輕鬆填**：空格 ≤ 3、每格填空 ≤ 32 字元（一個詞或一小句）；創意與畫面機關（鏡頭、光線、風格、生活小動作、彩蛋）全部寫在模板裡，使用者換「主體」與「地點／材質」就得到幾乎一樣的效果。
- 圖片包可先做**一次**純文字結構關卡：3–5 個模板方向各附 4 組示範填空丟給盲評，評填空輕鬆度、換填一致性、驚艷度、是否氾濫。
- 填空：每組換主體或場景，格式 `{name,label,values}`。
- `new <slug> --title ...` → `pack-init <post> --template-file ... --fills-file ... --signature-file ...`（特色卡見 `prompt-craft.md`）。

### 3. 圖片包：生圖 → AI 審一次 → 交人
- 審核看手機大小：`ffmpeg -y -v error -i <原圖> -vf scale=480:-2 <暫存資料夾>/1.jpg`。
- **A. 無字盲讀**：縮圖命名 `1.jpg`、`2.jpg`（讓檔名不透露題材），給 `quality-reviewer` 圖片路徑與簡報「第一段」。
- **B. 完整評分**：另派一次，給簡報「第二段」。
```
image <post> --variant <name> --backend gflow --model nano3   # 每個變體 1 張，一張一張生
#   或 image <post> --variant <name> --backend krea            # 整包同一個後端
→ A 盲讀 → B 評分（AI 唯一一次審核）
→ review <post> --round rNN --sample 1 --scores '{...,"finish":7.4}' --hard-fail <代碼> --fixes '[{...}]' --notes '還差在哪' --reviewer quality-reviewer
#   沒過 → pack-fill 或 pack-version 後多生 1 張 → 作者看過沒有硬傷 → pack-pick <post> <變體> --round rNN
#          （這張的硬傷由作者把關；有硬傷就停下回報）
→ pack-status 的 ready=true → approve <post> --pack → 組文案 → Discord 終審
```
`pack-swap` 在使用者指示換題材時使用。

### 3b. 影片包（使用者 2026-12-20，影片是重點）
前提：`gflow credits list` ≥ 40、首幀 `--aspect 9:16`、`pack-init --video`。
1. **寫模板**：圖片模板（首幀，單張就看得懂「因」與「果的開頭」）與影片動作模板（`prompt-craft.md`「影片動作模板」；總空格 ≤ 3、1–2 個影片專屬）。`pack-motion <post> --template-file motion.txt --fills-file video-fills.json`（`{"<變體名>": {"action": "..."}}`）。
2. **生 2 張首幀**：`image <post> --variant <name> --aspect 9:16`；自己看過、傳給使用者後 `pack-pick`。
3. **Discord 首幀驗證**：`discord ensure` → `discord send --send <post> --stage frames`。首幀的 ✅ 解鎖影片生成。收尾回報前再讀一次 `frames_review.status`，`accepted` 就直接做第 4 步（使用者 2026-12-25）。退回就依原因重生 → `pack-pick` → 再送。Flow 點數在首幀接受後才花；接受後改過首幀或影片 prompt 就重新驗證。
4. **生 2 支片**：`video <post> --variant <name>`（每支 10 點，prompt＝影片模板代入填空）。每支最多抽 2 次（失敗也算）。第一支確認有效後生第二支。
5. `approve <post> --pack`、`approve <post> --video` → `compile <post> --music <配樂檔…>`（依序硬切成 `media/final.mp4`，≤ 9.5MB，純畫面）。
   - **有配樂、情緒演得明顯**（使用者 2026-12-26）。`--music` 給 1 個檔鋪滿，或每段各 1 個。
   - 喜劇配樂：`python scripts/reel_music.py <out.wav> <重擊秒> <慌亂結束秒> <收尾秒> [移調半音]`（每檔 8 秒；兩段就合成兩個、用不同移調、兩個都給 `--music`）。秒數用 `frames <post> --round rNN --out <暫存資料夾>` 看影格抓。它平均抽 6 格；檢查瑕疵另用 ffmpeg 以 6 fps 密集抽，才抓得到約 1 秒的糊團。其他情緒另外寫配樂。
   - 音樂用自己合成或確定無版權的；片段檔由 `compile` 處理。聲音由使用者在 Discord 開聲音確認。
6. 組文案 → **Discord 終審**（`discord send --send <post>`）。
7. 影片做不出來（點數或版本用完）：`pack-motion <post> --drop` 退回圖片包；`copy.json` 已寫就拿掉 `#Veo3` 再 `compose`。

### 4. 文案（`copy.json`，欄位見 `copy-template.json`）
- 寫 `hook`、`hashtags`、`x_text`（`cta` 選填，預設留空）。版型由 `compose` 固定：一行 hook → Prompt 模板 → 每組填空 → hashtag。內文就這些。
- `hook`、`x_text` 一行：emoji 為主，可加一句很短的英文真人反應；讓圖自己講笑點。填空 `label` 用 emoji。
- **原創性**（Meta 降「重複、微改」內容的觸及）：
  - 中文或 emoji 開頭（個人頁 hook 以 emoji 起頭時可接短英文；社團開頭用中文）。
  - `group_hooks`（選填）：每個社團各一行不同的開頭（key 用 `config/daily_groups.json` 的 short），四個都寫（不知道輪到誰，「全發」也會用到）。留空時社團用個人頁全文。
  - `my_take`（選填）：使用者自己的一句話，排在 hook 下面。
  - 和最近 5 則一字不差的句子會寫進審核訊息，換成新的。
  - `compose` 檢查範本空話、簡體字、社團文案網址、模型標籤位置。作者另外自己看：填空 `label` 是繁體、個人頁與 X 沒有連結、沒有互動誘餌、用中性動詞。
- hashtag 英文為主。
- FB 發 4 張圖 + Prompt Card；X 發最強 3 張 + Prompt Card（280 加權字）。影片包欄位相同，版型自動排「圖片模板 → 影片模板 → 每組填空」；FB／社團發影片，X 發影片和那一行字。
- 影片要有看得見的動作與結果（Meta 把靜態圖串接和循環列為不可營利）。
- 寫實風格貼文提醒使用者自己開 FB 的「AI 標籤」（橋接不會勾）。

### 5. 送審與發布
```
compose <post>
python scripts/daily_post.py discord ensure                  # 確保常駐監聽程式在跑
python scripts/daily_post.py discord send --send <post>      # 常駐程式 20 秒內掛上按鈕
```
- 按 ✅ 後程式重算指紋、發布、回收據；按 ❌ 要填原因。重啟 `discord serve` 會重掛 pending 的按鈕。
- **退回且有原因就直接重做重送**：新工作區 `<原 slug>-v2`（同公式改寫或換公式，沿用原題材），走第 2–5 步。同一原貼文最多重做 2 次，第 3 次退回請使用者決定。
- 收據寫入 `post.json`、`Daily/ledger.jsonl`、MySQL（`docs/database.md`）。
- **社團**（範圍 3）：
  - `compose` 產出社團版（`out/group.txt`），每包進輪到的 `DAILY_GROUPS_PER_PACK` 個（預設 2；固定循環 12/34、13/24、14/23，每兩包四個各一次），清單在本機 `config/daily_groups.json`。
  - **全發**（使用者 2026-12-30）：終審訊息多一顆「🌟 通過＋全部社團發」，給特別有創意的作品；沒輪到的社團版存在 `composed_extra`，只有按它才會送。任何平台已發出後就不再提供；有寫 `group_hooks` 時要四個社團都寫才提供。按鈕由使用者本人按。
  - **個人頁**（使用者 2027-01-01）：只有這包要進的社團裡有 `requires_profile: true` 的才發個人 FB，其餘只發社團與 X。版規要求發個人頁的社團，在 `config/daily_groups.json` 那一列標記。
  - 社團沿用 `out/facebook.txt` 長文（個人頁不發也會產生），可換開頭；圖片包最後一張換成公式圖解卡；X 用短文。有 `group_hooks` 時全文在 `out/fbgroup_<id>.txt`，審核附檔 `groups_review.txt`。
  - 社團是主要觀眾來源（2026-12-10 約九成瀏覽）。版規見 `Daily/groups.md`。新社團第一則送審前先 `publish <post> --mode check`。社團橋接在 mediaoverload，改了要重啟。
  - 選用延後發社團（預設關）：先把 `publish-due` 排進工作排程器（每 15 分鐘），再設 `DAILY_GROUP_STAGGER_HOURS=3`；超過 24 小時的排程自動放棄。
- **影片貼文**：橋接 2026-12-26 修過、修完後還沒實際送過影片，下一支要看收據。送審前跑 `publish <post> --mode check`；失敗照常送審並在回報寫明預檢結果；發布維持這條流程，每個平台一次。
- YouTube 尚未接上。

### 6. 回饋
約 1 萬追蹤前專心做內容，用 Discord 退回原因校準（使用者 2026-12-11）。之後啟用時看創作者主控板的合格觀看、追蹤、收藏、分享，找有效的手法套在新題材上。

## 每日排程與節奏
- 排程任務 `daily-prompt-pack`（每天約 10:04，本機，需 app 開著且電腦醒著；提示在 `~/.claude/scheduled-tasks/`）。每次隨機做 Reel 或圖片包（使用者 2026-12-17），做完送 Discord。
- 每天 1 則（社團與 X；個人 FB 只在版規要求時）；點數不夠就做圖片包；同日多篇間隔 ≥ 30 分鐘。
- Reel 維持現有頻率（2026-12-10：合格觀看只有 5、94% 觀看太短；Meta 觀看滿 5 秒才算合格、影片滿 10 秒才計收益）；第一幀就看得懂笑點。
