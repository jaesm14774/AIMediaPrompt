# AIMediaPrompt - Project Rules

## Language Rules

- All Chinese output MUST use **Traditional Chinese (繁體中文)**. Simplified Chinese is strictly forbidden (enforced by OpenCC in `scripts/daily/compose.py`).
- Keep code, CLI commands, flags, and technical identifiers in English.
- For outward social posts, follow `daily-post` copy rules: emoji and English prompt template first, Traditional Chinese where Chinese appears, and no long bilingual explanations.

## Primary Workflow (Daily Template Pack)

The sole active production workflow is the **Daily Template Pack** pipeline:

- **Skill entry**: `.claude/skills/daily-post/SKILL.md` (with `rubric.md`, `style-bible.md`, `prompt-craft.md`, `reviewer-brief.md`, `copy-template.json`)
- **Inspiration & rotation**: `.claude/skills/daily-inspiration/skill.md` and `python scripts/inspiration_brief.py`
- **AI radar**: `.claude/skills/ai-radar/SKILL.md`
- **Quick workflow reference**: `.claude/skills/WORKFLOW.md`
- **CLI entry**: `python scripts/daily_post.py` (mechanical rules live in `scripts/daily/manifest.py`, `pack.py`, `compose.py`, `publish.py`; do not invent conflicting thresholds in prompts)

## Core Content & Pack Rules

- **Template Pack format**:
  - Image pack: 1 English template (`<lowercase_underscore>` slots, `≤ 3` slots, each fill `≤ 32` chars) + 6-field Signature Card (`series`, `medium`, `palette`, `light`, `framing`, `anchor`, with the latter 5 verbatim in the template) + `≥ 4` fill variants.
  - Video pack (optional, requires `9:16` approved images and `≥ 60` Flow credits): adds 1 motion template (`pack-motion`, fixed 4 variants, total slots `≤ 3` with 1 to 2 motion-only slots, must include `no speech`) + 1 clip per variant concatenated into `media/final.mp4` (`≤ 9.5MB`).
- **Mechanical fidelity**: Every variant image/video prompt MUST be rendered verbatim from the public template and public fills (`image --variant`, `video --variant`). `pack-verify` must pass before review and publishing.
- **Original subjects & global appeal**: Demo images use original subjects, not IP characters (avoid copyright and Meta originality risk). Use IP characters only when explicitly requested by the user for a non-monetized run. Avoid on-image text so posts work across languages.
- **Style & layout rotation**: Run `python scripts/inspiration_brief.py` before choosing a topic, and rotate across `data/inspiration/styles.json` (18 styles, 18 layouts) respecting the 7-pack style cooldown.

## Media Generation Rules

- **Image backends**: Use only `gflow` (`--model nano3`, default `3:4`) or local ComfyUI (`--backend krea`, `krea2-turbo`), or Flow web import (`--import-dir`). Keep all variants in a pack on the same backend.
- **Automatic fallback**: If `gflow` produces 0 images (excluding local setup/busy exit 11 and `--ref`), `image` falls back to `krea` and pins the post to Krea. Regenerate any earlier `nano3` variants in that pack with `--backend krea`. Do not switch to `nano2`, `nano21`, or `nano-pro`.
- **Video backend**: Use `gflow` `veo-lite` i2v (10 Flow credits/clip) or `--import-file` on approved start frames. Retired models (`omni-flash`, `veo-fast`, `veo-quality`) are blocked.
- **No blind retries**: Do not auto-retry failed generation calls beyond the single `gflow` → `krea` fallback.

## Quality Gate (`quality-reviewer`)

Delegate reviews to `quality-reviewer` following `.claude/skills/daily-post/reviewer-brief.md` and `rubric.md` (v12):

| Check | Rule | Action on failure |
|-------|------|-------------------|
| Stage A blind read | 480px thumbnails, no title/template/path | Missed joke caps `wow` at `6.5` |
| Pass dimensions | `wow ≥ 7.0`, `want_to_try ≥ 7.5`, `craft ≥ 7.0`, `prompt_fidelity ≥ 7.0` (each required, no averaging) | Reject with actionable `--fixes` (`template` or `fill:<name>`) |
| Hard fails | `anatomy_or_count`, `garbled_text`, `watermark_or_logo`, `off_prompt`, `ip_or_real_person` (visible at mobile size) | Immediate reject; never send hard-failed variants |
| Soft target | `finish ≥ 8.0` (full-size check) | Notes only (📝); never rejects or triggers fixes |

- **Iteration limits**: Max `3` template versions, max `2` image-fill edits per variant, max `2` image batches per variant (Round 1: 4 candidates, Round 2: 2 candidates).
- Record reviewer scores verbatim; never inflate scores. If a variant finishes 2 rounds without passing and has no hard fails, send the best candidate to Discord marked ❓ with the reason for human decision.

## Copy, Privacy & Publishing Gate

- **Copy validation (`compose`)**: Enforces Traditional Chinese (OpenCC), model hashtags in top 3 (`#NanoBanana3`, `#Krea2`, `#Veo3`, `#GeminiOmni`), X weighted limit `≤ 280`, originality rules (no banned clickbait phrases, no English-first openings except emoji-first personal hook, no URLs in groups). Never fabricate `my_take`; avoid engagement-bait CTAs.
- **Discord human approval is the sole publishing gate**:
  - Send composed posts via `daily_post.py discord ensure` and `daily_post.py discord send --send <post>`.
  - Only users in `discord_review_allowed_user_ids` may click ✅ to trigger `publish --mode submit --confirm <digest>`.
  - Agents MUST NOT click approve or run `publish --mode submit` directly.
- **Idempotency & group safety**: Never auto-repost any platform with `published` or `unconfirmed` receipts; never backfill groups for already-published posts. Respect group daily limit (`2`/day) and gap (`DAILY_GROUP_GAP_SECONDS`, default `300`s). Enable `DAILY_GROUP_STAGGER_HOURS` only after scheduling `publish-due`.
- **MySQL records**: every `manifest.save` also writes the post to the `aimediaprompt` database (`scripts/daily/db.py`, `schema.sql`, `docs/database.md`). `post.json` stays the working file that publishing decisions read; never edit rows by hand. Database failures only warn; `python scripts/daily_post.py db sync` repairs any gap. Run it after editing `Daily/`, `Radar/` or `research/` text files outside the CLI.
- **Workspace & secrets**: `Daily/` and `config/daily_groups.json` are git-ignored. Read Discord settings from `MEDIAOVERLOAD_ENV` at runtime only; never copy or print tokens, credentials, or private local paths.

## Key Commands

```powershell
# Windows UTF-8
$env:PYTHONUTF8="1"

# Daily inspiration, style & layout brief
python scripts/inspiration_brief.py

# Template pack lifecycle
python scripts/daily_post.py new <slug> --title "標題"
python scripts/daily_post.py pack-init <post> --template-file template.txt --fills-file fills.json --signature-file signature.json
python scripts/daily_post.py image <post> --variant <name> --backend gflow --model nano3
python scripts/daily_post.py pack-status <post>
python scripts/daily_post.py approve <post> --pack
python scripts/daily_post.py compose <post>
python scripts/daily_post.py pack-verify <post>
python scripts/daily_post.py discord ensure
python scripts/daily_post.py discord send --send <post>

# Unit tests
pytest -q
```

## Context Management

When compacting conversation context, always preserve: active `Daily/<date-slug>` workspace path, current workflow stage, chosen style/layout IDs, active image backend/model, review or Discord rejection notes, and paths of files being modified.
