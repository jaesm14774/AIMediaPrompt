# 發文社團清單

自動發文的名單在 `scripts/daily/publish.py` 的 `GROUPS`。**就這四個，不要再加**（使用者 2026-12-10：社團太多會被降觸及）。
版規為 2026-12-10 查詢結果。

| 社團 | id | 版規重點 |
|---|---|---|
| AI咒語公社 | 3208727879422567 | 禁連結、宣傳 |
| 小小詠唱師（Muse AI + NanoBanana 3 …） | 592850912909945 | 禁連結、宣傳；一天至多 3 則 |
| [AI Prompt Party](https://www.facebook.com/groups/795524902323495) | 795524902323495 | **要求附完整 prompt**；要原創；禁連結、宣傳、商標與名人；PG-17 |
| [AI Art Image Hub](https://www.facebook.com/groups/aiartimagehub) | 792222238781874 | 只收自己生成的 AI 圖與影片；每天最多 9 則（影片 3）；禁連結、宣傳、求 prompt、暴力畫面 |

## 注意

- **已經發出過的貼文不補發社團**（使用者 2026-12-10）：事後加的社團、事後補的社團版、因每日上限延後的都不送；當批試過但失敗的可以重試。
- AI Prompt Party 加入申請審核中（2026-12-10）：發文框可開、能附圖，但送出後可能要等審核才看得到；實際送出尚未驗證。
- 社團之間隔 5 分鐘，在 Discord 按鈕回呼裡等；四個社團全部發完約需 15 分鐘以上。設了 `DAILY_GROUP_STAGGER_HOURS` 就改成個人頁先發、社團每隔幾小時由 `publish-due` 送出（見 daily-post skill 第 5 步）。
- 各社團可以有自己的開頭（`copy.json` 的 `group_hooks`）：只換第一行，模板與填空照舊在內文，AI Prompt Party 的完整 prompt 規定不受影響。
- 近 30 天流量（2026-12-12 從內容資料庫讀，只讀；觀看數）：AI咒語公社 4 則約 4,000、小小詠唱師 4 則約 2,400、AI Art Image Hub 2 則約 570、AI Prompt Party 1 則 133。四個都有流量。
- AI Prompt Party 的「完整 prompt」：貼文是「模板＋填空」，若被刪文先看這一條。
- AI Art Image Hub 寫明只收 AI 生成的圖與影片；最後一張 Prompt 卡是文字圖卡，若被刪文也先看這一條。
- 新社團第一次發文：下一則貼文 `compose` 後、送 Discord 前，先跑 `publish <post> --mode check`（只填不送）。
