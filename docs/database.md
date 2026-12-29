# 資料庫紀錄

每日流程的資料都會寫進本機 MySQL 的 `aimediaprompt` 資料庫。`post.json` 仍是流程讀寫的工作檔，**能不能發布只看它**；資料庫是完整紀錄，用來跨貼文查詢，也用來救回不見的檔案。

## 第一次設定

```powershell
powershell -ExecutionPolicy Bypass -File ops\setup_db.ps1
```

腳本會在 `docker_db` 容器建立資料庫與專用帳號，把連線設定寫到 `config\credentials\mysql.env`（不進 git），再匯入現有的 `Daily\` 歷史。重跑不會改密碼，也不會動資料。範例見 `config\mysql.env.example`；`DAILY_MYSQL_ENV` 可以指定別的設定檔。

## 什麼時候寫入

| 時機 | 寫入內容 |
|---|---|
| 任何指令或 Discord 按鈕存了 `post.json` | 該貼文的全部資料，同一個交易寫完 |
| `inspiration_brief.py`（加 `--no-write` 除外）、`new`、`discord send` | 順便執行一次同步 |
| Discord 終審按 ✅ | 圖片包與影片包的模板進模板庫（見下方「模板庫」） |
| `daily_post.py db sync` | 補齊檔案與資料庫的落差，並匯入 `Radar/`、簡報與筆記 |
| `daily_post.py db import-legacy` | 把 `Prompt/` 的舊頁面收進模板庫，要自己執行 |
| `daily_post.py` 每次執行 | `runs` 一列；只讀指令與常駐監聽程式不記 |

資料庫沒開時，流程照常進行，只印出 `[WARN] MySQL：…`。漏掉的內容在下次同步時補上，但 `runs` 不會補。

手動改過 `Daily/`、`Radar/` 或 `research/` 的文字檔後，執行一次 `db sync`。不要直接改資料表，下次存檔會被檔案內容蓋掉。

## 指令

```bash
python scripts/daily_post.py db status                          # 各表筆數，以及還沒同步的貼文
python scripts/daily_post.py db sync                            # 補齊落差，重跑安全
python scripts/daily_post.py db restore 2026-12-22-workout-sofa # 寫回不見的 post.json、文案與輸入檔
python scripts/daily_post.py db restore Radar/log.md            # 寫回不見的文字檔
python scripts/daily_post.py db import-legacy                   # 舊頁面 → 模板庫，重跑安全
```

`restore` 只補不存在的檔案，已存在的一律不動。圖片與影片只存路徑，本身留在硬碟，資料庫救不回來；模板庫裡的縮圖是給別的專案用的，不是備份。

## 資料表

欄位說明寫在 `scripts/daily/schema.sql` 的註解裡。時間一律是 UTC，台灣時間要加 8 小時。

| 資料表 | 一列是什麼 |
|---|---|
| `posts` | 一則貼文；`doc` 是 `post.json` 原文 |
| `pack_templates` | 圖片或影片動作模板的一個版本 |
| `pack_fills` | 一個變體的填空 |
| `rounds` | 一次成功的生成：prompt、模型、變體 |
| `samples` | 一張圖或一支片，連同 AI 審核分數、硬傷與建議 |
| `discord_reviews` | 一次人工審核。重新送審會多一列，舊的保留（`post.json` 把舊的移到 `past_reviews`）；還沒人按就重送的，舊的記為 `superseded` |
| `captions` | 一個平台的完整文案與媒體順序 |
| `publications` | 一次發布的收據，只增不刪。事後改判過的，以 `post.json` 的狀態為準，可能和 `ledger.jsonl` 不同 |
| `social_groups` | 社團名稱對照 |
| `documents` | 一個文字檔的全文：情報、每日簡報、筆記、貼文輸入檔 |
| `radar_entries` | `Radar/log.md` 表格的一列 |
| `runs` | 一次 `daily_post.py` 執行，含失敗原因；被中斷的停在 `running` |
| `prompt_templates` | 一個使用者接受過的模板 |
| `prompt_template_pictures` | 模板核准過的一張圖（JPEG，長邊最多 1536） |

不匯入的：`data/inspiration/` 的風格與版型庫（已在 git），以及舊流程的 `Post/`。`Prompt/` 只有模板本身進模板庫。

## 模板庫

`prompt_templates` 和 `prompt_template_pictures` 是給其他專案讀的介面，目前由 MediaOverload 的 `media_prompt` 策略取用。它只讀這兩張表，不碰 `Daily/`、`Prompt/` 或其他資料表，所以**改這兩張表的欄位要連同 MediaOverload 的 `media_prompt_library.py` 一起改**。轉換規則在 `scripts/daily/templates.py`。

- **只收使用者接受過的。** 看的是最後一次終審決定：按過 ✅ 就收（發布有沒有成功不影響），之後退回就移除；重新送審還沒按的維持原狀。存的是接受那一刻的內容：之後再改模板或填空，要重新送審並接受才會更新。只接受首幀、AI 審過、還沒送審的都不收。
- **兩種來源同一種格式。** 空格寫成 `<名稱>`，`slots` 說明每格填什麼。舊頁面的 `[選項清單]` 變成 `<slot_1>`，清單放進說明。
- **舊頁面不會自動匯入**，因為它們沒經過 Discord 審核；使用者 2026-12-28 同意沿用現有的。移到 `abandon/` 或刪掉後再跑一次 `db import-legacy`，模板庫就會跟著移除。

## 常用查詢

```sql
-- 每天做了什麼
SELECT p.post_date, COUNT(*) AS posts, SUM(p.images_spent) AS images, SUM(p.videos_spent) AS videos,
       SUM(p.status = 'published') AS published, SUM(p.status = 'rejected') AS rejected
FROM posts p GROUP BY p.post_date ORDER BY p.post_date DESC;

-- 被退回的原因
SELECT post_id, stage, reason, decided_at FROM discord_reviews WHERE status = 'rejected' ORDER BY decided_at DESC;

-- 各模型的 AI 審核通過率
SELECT r.model, COUNT(*) AS reviewed, ROUND(AVG(s.verdict = 'pass') * 100) AS pass_pct, ROUND(AVG(s.wow), 2) AS wow
FROM samples s JOIN rounds r USING (post_id, round_id) WHERE s.verdict IS NOT NULL GROUP BY r.model;

-- 各社團最近一次發文
SELECT g.short_name, COUNT(p.id) AS posts, MAX(p.published_at) AS last_post
FROM social_groups g LEFT JOIN publications p ON p.platform = g.platform AND p.status IN ('published', 'unconfirmed')
GROUP BY g.platform, g.short_name;

-- 最近失敗的執行
SELECT started_at, command, post_id, error FROM runs WHERE status = 'failed' ORDER BY started_at DESC LIMIT 20;
```

## 改欄位

`CREATE TABLE IF NOT EXISTS` 不會替既有資料表加欄位。要先手動 `ALTER TABLE`，再改 `schema.sql` 與 `db.py`，並把 `db.py` 的 `SOURCE_VERSION` 加 1，下次同步就會把全部貼文重寫一遍。

`prompt_templates` 例外：每日模板在接受那一刻就固定，同步不會重寫。改它的格式時，先刪掉 `source = 'pack'` 的列再執行 `db sync`；舊頁面重跑 `db import-legacy`。
