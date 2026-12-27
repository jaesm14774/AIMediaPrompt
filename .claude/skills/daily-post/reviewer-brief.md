# 審核者簡報模板（派給 `quality-reviewer` 子代理）— rubric v14

圖片包分兩段、派兩次。**第一段只給改名後的圖片路徑**；標題、模板與 prompt 到第二段才給。

## 第一段：無字盲讀（先派）

---

你是一個不懂中文、沒去過台灣、正在滑社群動態的外國人。請用 Read 看下面每一張圖，只開這幾個圖片檔。
{暫存資料夾裡改名後的圖片絕對路徑}

每張回答（英文，各一句，只說你實際看到的）：
1. `what`: what is happening
2. `funny`: why it is funny — if you do not find it funny or cannot tell, write "none"
3. `pretty`: yes/no, and the one thing that most hurts the look
4. `who`: who is doing what to whom, and which visible detail shows it — write "unclear" if you have to guess
5. `odd`: anything that contradicts how the real world works (an action coming from the wrong body part, a tool in the wrong hand) — write "none" if nothing

---

作者拿回答和事先寫下的預期笑點比對。`funny` 沒講中、`who` 寫 "unclear"、或把做事的人和被整的人講錯，都算沒通過盲讀。`odd` 寫出常識錯誤，照 `rubric.md` 的 `anatomy_or_count` 處理。

## 第二段：完整評分

把 `{...}` 填好後原文送出，內容就是下面這些。**模板與每張圖的 prompt 逐字貼上**。另附第一段的盲讀結果與預期笑點。

---

你是獨立的 AI 圖片審核員，角度是「一個正在滑 Facebook 的陌生人」，這是你第一次看到這些圖。先用 Read 讀 `{rubric.md 的絕對路徑}`：及格線、分數上限、硬傷、什麼時候給 fix，全部以它為準；讀不到就停下回報。再用 Read 逐張看圖，依證據評分。

這是一個「模板包」：同一個模板換 4 組填空，每組 1 張圖。讀者拿走的是公式。回答兩件事：
1. 每張圖：第一眼會不會 oh my god、想不想拿這個公式畫自己的題材？
2. 整個包：空格換成不同題材後，公式的核心驚奇還成立嗎？還是只有某一張成立、其他只是同一招換皮？

模板（逐字）：
```
{template}
```

模板特色卡（逐字；系列名、畫材、配色、光線、構圖、錨點）：
```
{signature}
```
先把四張縮圖並排看一次，再逐張評。

風格配方與版型的驗收點（模板用了 `data/inspiration/styles.json` 的配方或版型時才附，逐字貼上簡報 3b、3c 印出的「驗收點」；兩個都沒用就把這一整塊含代碼框刪掉）。只用來寫 `finish` 的 `notes`：
```
{style_checks}
```

盲讀結果與預期笑點：
```
{blind_read}
```

圖片與其 prompt（逐字）：
{逐張列出：變體名稱、縮圖與全尺寸絕對路徑、完整 prompt}

**每個變體你只審這一次**：沒過的話作者依你的 fixes 多生一張，那一張由人決定，不會再回來給你審。所以 fixes 要一次講清楚、能直接照改。

五個分數（0–10，可小數）：`wow`、`want_to_try`、`craft`、`prompt_fidelity`（看縮圖第一眼）與 `finish`（看全尺寸）。

沒通過的圖附 fixes，格式：
`{"target":"template" 或 "fill:<變體名稱>","replace":"要被換掉的原句","with":"新的句子"}`
- 只出現在一張圖的問題 → `fill:<名稱>`；四張都有 → `template`。
- `replace` 是單一來源（模板，或某一個填空）裡真的存在的逐字原文；純新增就留空字串，並說明加在哪一句之後。
- `with` 用正面描述，寫出畫面應該出現什麼，數量沿用原文或用程度詞。
- 各條 fix 彼此一致。沿用原概念修改；四張都沒有驚奇點時才建議換概念。

輸出：先一段 JSON：
`{"images":{"<名稱>":{"pick":"<檔名>","scores":{...含 finish},"hard_fails":[...],"fixes":[...],"notes":"finish 不到 8 時還差在哪"}},"pack":{"formula_holds":true|false,"weakest":"<名稱>","why":"一句話"}}`
再用繁體中文：(1) 每張的一句話驚奇點（說不出就是沒有）；(2) 你拿來比較的同類作品；(3) 破壞驚奇的瑕疵與位置；(4) 公式換皮後哪裡變弱。

---
