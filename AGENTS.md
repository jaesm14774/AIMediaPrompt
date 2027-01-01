# AIMediaPrompt - Project Rules

## Language Rules

- All Chinese output uses **Traditional Chinese (繁體中文)**, checked by OpenCC in `scripts/daily/compose.py`.
- Keep code, CLI commands, flags, and technical identifiers in English.
- Outward social posts follow `daily-post` copy rules: emoji and English prompt template first, short Traditional Chinese where Chinese appears.

## Primary Workflow (Daily Template Pack)

The active production workflow is the **Daily Template Pack** pipeline:

- **Skill entry**: `.claude/skills/daily-post/SKILL.md` (with `rubric.md`, `style-bible.md`, `prompt-craft.md`, `reviewer-brief.md`, `copy-template.json`)
- **Inspiration & rotation**: `.claude/skills/daily-inspiration/skill.md` and `python scripts/inspiration_brief.py`
- **AI radar**: `.claude/skills/ai-radar/SKILL.md`
- **Quick workflow reference**: `.claude/skills/WORKFLOW.md`
- **CLI entry**: `python scripts/daily_post.py` (mechanical rules live in `scripts/daily/manifest.py`, `pack.py`, `compose.py`, `publish.py`, which are the source of truth for thresholds)

## Core Content & Pack Rules

- **Template Pack format**:
  - Image pack: 1 English template (`<lowercase_underscore>` slots, `≤ 3` slots, each fill `≤ 32` chars) + 6-field Signature Card (`series`, `medium`, `palette`, `light`, `framing`, `anchor`, with the latter 5 verbatim in the template) + `≥ 4` fill variants.
  - Video pack (optional, `pack-init --video`, exactly `2` fills, `9:16` start frames, `≥ 40` Flow credits): adds 1 motion template (`pack-motion`, total slots `≤ 3` with 1 to 2 motion-only slots, must include `no speech`). Flow: generate 2 start frames → **Discord frames gate** (`discord send --send <post> --stage frames`; accept, or reject with a mandatory reason; ✅ unlocks video generation) → 1 clip per fill from the same motion template, only fills differ (`video --variant`) → stitched into `media/final.mp4` (`≤ 9.5MB`, with a soundtrack via `compile --music`) → **Discord final review** (reject also needs a reason) → publish. Video packs are judged by the human on Discord.
- **Mechanical fidelity**: Every variant image/video prompt MUST be rendered verbatim from the public template and public fills (`image --variant`, `video --variant`). `pack-verify` must pass before review and publishing.
- **Original subjects & global appeal**: Demo images use original subjects (copyright and Meta originality). IP characters are for non-monetized runs the user explicitly requests. Images tell the whole story visually so posts work across languages.
- **Style & layout rotation**: Run `python scripts/inspiration_brief.py` before choosing a topic, and rotate across `data/inspiration/styles.json` (the brief lists today's styles and layouts) respecting the 7-pack style cooldown.

## Media Generation Rules

- **Image backends**: Use only `gflow` (`--model nano3`, default `3:4`) or local ComfyUI (`--backend krea`, `krea2-turbo`), or Flow web import (`--import-dir`). A pack uses one backend for all variants.
- **Automatic fallback**: If `gflow` produces 0 images (excluding local setup/busy exit 11 and `--ref`), `image` falls back to `krea` and pins the post to Krea. Regenerate any earlier `nano3` variants in that pack with `--backend krea`. The image models in use are exactly `nano3` and `krea2-turbo`.
- **Video backend**: Use `gflow` `veo-lite` i2v (10 Flow credits/clip) or `--import-file` on approved start frames; that is the only video model in use.
- **One attempt per call**: the single automatic recovery is the `gflow` → `krea` fallback; report other failures.

## Quality Gate (`quality-reviewer`)

Delegate reviews to `quality-reviewer` following `.claude/skills/daily-post/reviewer-brief.md` and `rubric.md` (v14, single current version; `lessons.md` and `history.md` are records, not rules):

| Check | Rule | Action on failure |
|-------|------|-------------------|
| Stage A blind read | 480px thumbnails, no title/template/path | Missed joke caps `wow` at `6.5` |
| Pass dimensions | `wow ≥ 7.0`, `want_to_try ≥ 7.5`, `craft ≥ 7.0`, `prompt_fidelity ≥ 7.0` (each required, no averaging) | Reject with actionable `--fixes` (`template` or `fill:<name>`) |
| Hard fails | `anatomy_or_count`, `garbled_text`, `watermark_or_logo`, `off_prompt`, `ip_or_real_person` (visible at mobile size) | Immediate reject; only clean variants are sent |
| Soft target | `finish ≥ 8.0` (full-size check) | Notes only (📝) |

- **Iteration limits**: each variant gets 1 image; AI reviews it at most **once**, then at most **one** regeneration that goes straight to the human. Batches are counted across template versions, including after `pack-version`. Max `3` template versions, max `2` image-fill edits per variant. A human rejection with a reason on the frames gate grants one extra batch.
- Record reviewer scores verbatim. After the regeneration, pick the image with `pack-pick` and send it to Discord marked ❓ with the reason for human decision. Humans judge better than AI, so the human decides from there.
- Every Discord rejection (frames gate or final) must carry a reason (`decide()` enforces it).

## Copy, Privacy & Publishing Gate

- **Copy validation (`compose`)**: Enforces Traditional Chinese (OpenCC), model hashtags in top 3 (`#NanoBanana3`, `#Krea2`, `#Veo3`, `#GeminiOmni`), X weighted limit `≤ 280`, originality rules (plain fresh wording, Chinese or emoji first with a short English reaction allowed after an emoji-led personal hook, group copy free of URLs). `my_take` holds only the user's own words; engagement comes from the content itself.
- **Discord human approval is the sole publishing gate**:
  - Send composed posts via `daily_post.py discord ensure` and `daily_post.py discord send --send <post>`.
  - A user in `discord_review_allowed_user_ids` clicks ✅ to trigger `publish --mode submit --confirm <digest>`.
  - The agent's work ends at sending the post for review; the person presses ✅ themselves, `publish --mode submit` runs only from that button's callback (with group stagger enabled, `publish-due` sends the same approved content to groups), and that is the only route for posting.
- **Group rotation & originality**: Each pack goes to only `DAILY_GROUPS_PER_PACK` groups (default `2`, `0` = all), chosen deterministically at `compose` (least recently posted first) and stored in `post.json` (`group_rotation`); that selection is the default for the pack. The one exception is the reviewer's own 🌟 button on the Discord final review, which sends that pack to every configured group (non-rotated ones wait in `composed_extra`; offered only before anything has been published). Image-pack group posts replace the profile Prompt Card with a code-drawn formula card (`card/group_card.png`).
- **Profile post only when a group requires it**: a pack goes to `facebook_profile` only if one of the groups it is going to has `"requires_profile": true` in `config/daily_groups.json` (group rules that demand it); every other pack goes to groups and X only. `compose` always writes `out/facebook.txt`, because group text is built from it.
- **Idempotency & group safety**: A platform with a `published` or `unconfirmed` receipt is finished; published posts keep the groups they were given. Respect group daily limit (`2`/day) and gap (`DAILY_GROUP_GAP_SECONDS`, default `300`s). Enable `DAILY_GROUP_STAGGER_HOURS` only after scheduling `publish-due`.
- **MySQL records**: every `manifest.save` also writes the post to the `aimediaprompt` database (`scripts/daily/db.py`, `schema.sql`, `docs/database.md`). `post.json` stays the working file that publishing decisions read; change database rows only through the CLI. Database failures only warn; `python scripts/daily_post.py db sync` repairs any gap. Run it after editing `Daily/`, `Radar/` or `research/` text files outside the CLI. Accepting a pack on Discord also stores its template and approved pictures in `prompt_templates` / `prompt_template_pictures`, the tables MediaOverload reads (`scripts/daily/templates.py`); changing their columns means changing MediaOverload too.
- **Workspace & secrets**: `Daily/` and `config/daily_groups.json` are git-ignored. Load Discord settings from `MEDIAOVERLOAD_ENV` at runtime only; command output, logs, posts and reports carry variable names only.

## Key Commands

```powershell
# Windows UTF-8
$env:PYTHONUTF8="1"

# Daily inspiration, style & layout brief
python scripts/inspiration_brief.py

# Unfinished work (run before starting a new topic)
python scripts/daily_post.py todo
python scripts/daily_post.py todo --drop <post> --reason "原因"  # give up a pack that cannot be made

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
