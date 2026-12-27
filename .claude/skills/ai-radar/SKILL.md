---
name: ai-radar
description: AI 影像／影視情報雷達與自我進化：搜尋新知、優惠、使用技巧，查證後累積到 Radar/，挑值得發的寫草稿，並記下這次學到什麼、下次怎麼改。使用者說「跑雷達」「收集 AI 情報」「最近有什麼新的／優惠」時使用。
---

# AI Radar

方向以 `Radar/direction.md` 為準。現階段專注內容與技巧。`Radar/` 只在本機、不進 git；資料夾或檔案不在時，先告訴使用者，再用使用者說過的話重建。

## 每次流程
1. **先讀**：`Radar/direction.md`、`Radar/lessons.md`、`Radar/log.md` 最近的條目（掌握已記過的內容與快到期的項目）。
2. **搜尋**四類：模型與功能更新、優惠與到期、使用技巧、影視製作應用。先查自己在用的工具（Google Flow、Krea），再往外找一個沒碰過的領域。
3. **查證**：價格、額度、日期、下架一律開官方頁。狀態只有三種：`官方`、`實測`、`轉述`。發布時引用 `官方` 與 `實測`；`轉述` 留在紀錄裡。
4. **記錄**到 `Radar/log.md`（新的放最上面）：日期、類別、一句話、對使用者有什麼用、狀態、來源、截止日。過期的標 `已過期` 保留。
5. **試一招**：挑一條技巧實際做。要花點數或付費先問使用者；沒試就寫 `未實測`。
6. **寫草稿**到 `Radar/drafts/`，每份對應 `direction.md` 的一條線。只寫草稿，發布由使用者決定。
7. **進化**（必做）：在 `lessons.md` 記這次哪裡查不到、哪個來源不可靠、哪個舊說法過時、下次怎麼改。能改本檔「來源」清單的直接改；要改發布規則、品質門檻或 `CLAUDE.md`，只提出，等使用者決定。
8. **寫進資料庫**：`python scripts/daily_post.py db sync`（`Radar/` 只留本機、不進 git，資料庫是唯一的備份）。`log.md` 的表格要保留表頭，欄位照表頭名稱匯入。

## 來源（依可用性增減）
- Google Flow 模型與點數：<https://support.google.com/flow/answer/16352836>、<https://support.google.com/flow/answer/16526234>
- Veo 提示詞指南：<https://deepmind.google/models/veo/prompt-guide/>
- Gemini 學生方案：<https://gemini.google/students/>
- 阿里雲部落格：<https://www.alibabacloud.com/blog>
- 台灣影視 AI：映 CG <https://www.incgmedia.com>（媒體，屬 `轉述`）
- 尚缺可讀的官方來源：Midjourney、Krea、Kling、Seedance。
