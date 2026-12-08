# AIMediaPrompt - Project Rules

## Language Rules

**CRITICAL**: All Chinese output MUST use **Traditional Chinese (繁體中文)**. Simplified Chinese is strictly forbidden.

- All console output, generated prompts, evaluations, tutorials, and filenames
- Bilingual format: Traditional Chinese first, English second
- When unsure about a character, use the Traditional variant

## Default Behaviors

- **Default character**: Use `[IP角色]` as a variable placeholder in prompt templates — keep characters flexible and interchangeable. Only hardcode a specific character when the scene/concept is **inseparable** from that character's unique traits (e.g., Copy Ability mechanics must be Kirby). When user specifies a character, use it; otherwise default to `[IP角色]` to maximize template reusability.
- **Default FB page**: "AI Art Lab"
- **Quality gate**: Only **S-grade (9.0/10+)** content may be published. A-grade and below must be optimized further.
- **Max optimization iterations**: 3 per prompt before flagging for manual review
- **Publishing frequency**: Max 3-5 posts/day, at least 30 min apart

## Key Commands

```bash
# Upload media to ImgBB and insert URLs into Prompt files
python scripts/auto_upload_media.py "PromptName" --env prod --type image

# Sync prompts to Notion
python scripts/sync_to_notion.py
```

## Workflow Pipeline

See @.claude/skills/WORKFLOW.md for the complete pipeline and quick reference commands.

## File Naming Conventions

- **Post files**: `YYYY-MM-DD-[Name].md` (e.g., `2026-01-07-Kirby-Office.md`)
- **Post filename language must match Prompt filename language** (no translation)
- **Prompt templates**: `[TemplateName].md` saved directly to `Prompt/Image/` or `Prompt/Video/` (pending). Every output MUST have a matching Prompt file there (verify with `python scripts/prompt_lifecycle.py ensure "<name>"`).
- **Prompt lifecycle**: pending (`Prompt/<Type>/`) → Discord review → approved & published: `shared/` (`prompt_lifecycle.py approve`, also done by `publish_to_social.py`); rejected: `abandon/` (`prompt_lifecycle.py reject "<name>" --reason "..."`). Matching `Post/` file moves with it; decisions are logged in `data/review_log.jsonl`. 這套只管舊 Pipeline；每日流程的貼文在 `Daily/<日期-slug>/`，審核結果記在各自 `post.json` 的 `review`。
- **每日靈感簡報**：`python scripts/inspiration_brief.py`（時節日曆 + 碰撞軸 + 避雷，含 `Daily/` 被退回原因）；每日流程選公式時可當題材來源，見 `.claude/skills/daily-inspiration/skill.md`。

## Quality Gates

| Gate | Threshold | Action if below |
|------|-----------|-----------------|
| Prompt evaluation | S-grade (9.0+) | Re-optimize (max 3 iterations) |
| Viral score | S-grade (9.0+) | Do not publish, optimize |
| Concept creativity | 5/10 | Cap overall at C-grade regardless of technical score |

**IMPORTANT**: Never skip quality gates. Use subagent `quality-reviewer` for pre-publish checks, and subagent `content-publisher` to execute Phase 3 safely.

## 每日變現流程（2026-12 起，優先於下方舊 Pipeline）

目標只有一個：每天產出可收藏、可量測的 Prompt 教學貼文並發到個人 FB / X。唯一入口是 `.claude/skills/daily-post/SKILL.md`，腳本是 `scripts/daily_post.py`（規則集中在 `scripts/daily/manifest.py`）。

- 成品是**模板包**：一個模板（`<空格>`）+ ≥ 4 組填空 + 4 張同公式不同題材的圖；每個變體的 prompt 由模板機械產生。生圖用本機 Krea（免費）或 **gflow-cli**（nano2），審核用 `quality-reviewer` 子代理依 `daily-post/rubric.md`（v4）盲評並附可落地的 fixes；AI 只篩掉明顯不行的（wow 7.0／want_to_try 7.5／craft 7.0／fidelity 7.0，各自及格，硬傷不放行），模板最多 3 版，用完就放棄公式。9.0 S 級門檻只屬於舊 Pipeline，不適用每日流程。
- **示範圖一律用原創主體，不用 IP 角色**（版權檢舉與 Meta 營利原創性風險）；`[IP角色]` 佔位符只留給模板，IP 只在使用者當次明確指定時使用。
- **對外發布只走 Discord 人工審核**：`python scripts/daily_post.py discord serve --send <post>` 把完整貼文（全部圖片、FB／X 原文、內容指紋）送進 Discord，只有 `discord_review_allowed_user_ids` 內的人按「通過並發布」才會執行 `publish --mode submit --confirm <指紋>`；Claude 自己不按通過、不直接 submit。這取代下方「full-pipeline 只到上傳」的舊規則；舊 skill 尚未刪除，等第一則貼文實際發出後再整併。

## Full Pipeline 自動執行規則

**CRITICAL：所有多步驟 Pipeline 必須自動連續執行，不得在每個步驟後停下來等待用戶確認。**

### /full-pipeline 自動執行順序（不中斷）

```
Phase 1（完全自動）：
  1. /research-keyword → 立即繼續
  2. /generate-prompt → 立即繼續
  3. /evaluate-prompt → 未達 S 級立即優化（最多 3 次），達標立即繼續
  4. /create-tutorial → 完成立即進入 Phase 2

Phase 2+3（完全自動）：
  5. /imagine-prompt → image 生成 4 個 Prompt；video 生成 2 個 Prompt，立即繼續
  6. image 流程：generate_media_gemini.py × 4（背景並行）→ 接受部分成功，僅在 4/4 全失敗時才重試或停下
     video 流程：先生成 2 張圖片，再用圖片當 reference 生成 2 支影片
     - API 不穩定、限速、單筆報錯時，不要回頭重生該筆；保留成功項直接繼續
     - video reference 圖階段若至少 1 張成功，就只對成功的項目繼續生成影片
     - 僅在當前階段全部失敗時才需要再嘗試或標記人工介入
     - 必須使用 `export PYTHONIOENCODING=utf-8` 避免 Windows cp950 編碼錯誤
  7. /viral-score → 僅記錄，不阻擋流程，立即繼續
  8. auto_upload_media.py --type image → 完成後輸出最終報告
```

### 僅在以下情況才停下來詢問用戶
- API 金鑰遺失或無法連線
- Prompt 評估 3 次迭代後仍未達 S 級（標記「需人工介入」）
- 媒體生成當前階段全部失敗（image 4/4 失敗，或 video reference 圖 2/2 失敗，或可執行的 video 生成全失敗）

### 已知技術注意事項
- Windows 環境執行 Python 腳本必須加 `export PYTHONIOENCODING=utf-8`（bash）
- `auto_upload_media.py` 需加 `--type image` 或 `--type video` 參數
- `generate_media_gemini.py --type video` 必須搭配 reference image，不可直接文字生影片
- `publish_to_social.py` 刪除範圍：僅 `Local_Media/{template名稱}/`，不影響其他 Template

## Context Management

When compressing, always preserve: current pipeline phase, quality gate results, and paths of files being worked on.
