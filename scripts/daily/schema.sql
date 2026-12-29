-- AIMediaPrompt 每日流程的資料表（MySQL 8.0.19 以上）。由 scripts/daily/db.py 在第一次連線時建立。
-- 時間一律是 UTC。CREATE TABLE IF NOT EXISTS 不會替既有資料表加欄位：改欄位要另外 ALTER TABLE。
-- 說明與常用查詢見 docs/database.md。

CREATE TABLE IF NOT EXISTS posts (
  post_id VARCHAR(191) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL PRIMARY KEY COMMENT 'Daily/ 底下的資料夾名稱',
  post_date DATE NULL COMMENT '資料夾名稱開頭的日期（本機日期）',
  title VARCHAR(512) NOT NULL DEFAULT '',
  kind VARCHAR(16) NOT NULL DEFAULT 'single' COMMENT 'image 圖片包、video 影片包、single 單一 prompt',
  status VARCHAR(32) NOT NULL DEFAULT 'new' COMMENT 'new、generating、approved、composed，送審後同 review.status',
  frames_status VARCHAR(32) NULL COMMENT '影片包首幀驗證的狀態',
  series VARCHAR(255) NULL COMMENT '特色卡：系列',
  medium TEXT NULL COMMENT '特色卡：媒材',
  palette TEXT NULL COMMENT '特色卡：配色',
  light TEXT NULL COMMENT '特色卡：光線',
  framing TEXT NULL COMMENT '特色卡：構圖',
  anchor TEXT NULL COMMENT '特色卡：固定元素',
  image_backend VARCHAR(32) NULL COMMENT '備援後固定使用的後端',
  master_prompt MEDIUMTEXT NULL,
  images_spent INT NOT NULL DEFAULT 0,
  videos_spent INT NOT NULL DEFAULT 0,
  max_images INT NULL,
  max_videos INT NULL,
  created_at DATETIME(6) NULL,
  synced_at DATETIME(6) NOT NULL COMMENT '最後一次寫進資料庫的時間',
  source_sha256 CHAR(64) NOT NULL DEFAULT '' COMMENT 'post.json 與文案檔的指紋，用來找出沒同步的貼文',
  doc LONGTEXT NOT NULL COMMENT 'post.json 原文；不用 JSON 型別，因為它會重排 key',
  INDEX ix_posts_date (post_date),
  INDEX ix_posts_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='每則貼文一列';

CREATE TABLE IF NOT EXISTS pack_templates (
  post_id VARCHAR(191) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  kind VARCHAR(16) NOT NULL COMMENT 'image 圖片模板、motion 影片動作模板',
  ordinal INT NOT NULL,
  version_id VARCHAR(32) NOT NULL,
  template MEDIUMTEXT NOT NULL,
  PRIMARY KEY (post_id, kind, ordinal),
  CONSTRAINT fk_pack_templates_post FOREIGN KEY (post_id) REFERENCES posts(post_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='模板的每個版本';

CREATE TABLE IF NOT EXISTS pack_fills (
  post_id VARCHAR(191) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  ordinal INT NOT NULL,
  name VARCHAR(191) NOT NULL COMMENT '變體名稱',
  label VARCHAR(255) NULL,
  slot_values JSON NOT NULL COMMENT '圖片模板的填空',
  motion_values JSON NULL COMMENT '影片專屬空格的填空',
  edits JSON NULL COMMENT '改過的填空紀錄',
  PRIMARY KEY (post_id, ordinal),
  INDEX ix_pack_fills_name (post_id, name),
  CONSTRAINT fk_pack_fills_post FOREIGN KEY (post_id) REFERENCES posts(post_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='每個變體的填空';

CREATE TABLE IF NOT EXISTS rounds (
  post_id VARCHAR(191) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  round_id VARCHAR(16) NOT NULL,
  kind VARCHAR(16) NOT NULL COMMENT 'image 或 video',
  variant VARCHAR(191) NULL,
  template_version VARCHAR(32) NULL,
  motion_version VARCHAR(32) NULL,
  prompt MEDIUMTEXT NOT NULL,
  model VARCHAR(64) NOT NULL DEFAULT '',
  aspect VARCHAR(16) NOT NULL DEFAULT '',
  reference TEXT NULL COMMENT '參考圖或起始圖，相對於貼文資料夾',
  passed TINYINT(1) NULL COMMENT 'NULL 表示還沒審完或不經 AI 審核',
  created_at DATETIME(6) NULL,
  PRIMARY KEY (post_id, round_id),
  INDEX ix_rounds_created_at (created_at),
  INDEX ix_rounds_model (model),
  CONSTRAINT fk_rounds_post FOREIGN KEY (post_id) REFERENCES posts(post_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='每一次成功的生成';

CREATE TABLE IF NOT EXISTS samples (
  post_id VARCHAR(191) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  round_id VARCHAR(16) NOT NULL,
  ordinal INT NOT NULL,
  file VARCHAR(512) NOT NULL COMMENT '相對於貼文資料夾；媒體本身留在硬碟',
  verdict VARCHAR(16) NULL COMMENT 'AI 審核結果 pass 或 reject，NULL 表示沒審',
  mean_score DECIMAL(5,2) NULL,
  wow DECIMAL(4,2) NULL,
  want_to_try DECIMAL(4,2) NULL,
  craft DECIMAL(4,2) NULL,
  prompt_fidelity DECIMAL(4,2) NULL,
  finish DECIMAL(4,2) NULL,
  scores JSON NULL COMMENT '原始分數，含舊版 rubric 的維度',
  hard_fails JSON NULL,
  reasons JSON NULL,
  fixes JSON NULL,
  notes TEXT NULL,
  reviewer VARCHAR(255) NULL,
  reviewed_at DATETIME(6) NULL,
  user_override JSON NULL COMMENT '使用者指名放行的紀錄',
  PRIMARY KEY (post_id, round_id, ordinal),
  INDEX ix_samples_verdict (verdict),
  CONSTRAINT fk_samples_round FOREIGN KEY (post_id, round_id) REFERENCES rounds(post_id, round_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='每張圖或每支片，連同 AI 審核';

CREATE TABLE IF NOT EXISTS discord_reviews (
  id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  post_id VARCHAR(191) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  stage VARCHAR(16) NOT NULL COMMENT 'final 終審、frames 首幀驗證',
  message_id VARCHAR(32) NOT NULL DEFAULT '' COMMENT '舊紀錄可能沒有',
  channel_id VARCHAR(32) NULL,
  digest VARCHAR(64) NULL,
  status VARCHAR(32) NOT NULL,
  reviewer_id VARCHAR(32) NULL COMMENT 'Discord 使用者 id',
  reason TEXT NULL COMMENT '退回原因',
  error TEXT NULL,
  sent_at DATETIME(6) NULL,
  accepted_at DATETIME(6) NULL,
  decided_at DATETIME(6) NULL,
  raw JSON NOT NULL,
  UNIQUE KEY uq_discord_reviews_message (post_id, stage, message_id),
  INDEX ix_discord_reviews_status (status),
  CONSTRAINT fk_discord_reviews_post FOREIGN KEY (post_id) REFERENCES posts(post_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='人工審核；重新送審會多一列，舊的保留';

CREATE TABLE IF NOT EXISTS captions (
  post_id VARCHAR(191) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  platform VARCHAR(64) NOT NULL,
  caption MEDIUMTEXT NULL COMMENT '文案檔不在時為 NULL',
  media JSON NOT NULL COMMENT '依發布順序，相對於貼文資料夾',
  weight INT NULL COMMENT 'X 的加權字數',
  PRIMARY KEY (post_id, platform),
  CONSTRAINT fk_captions_post FOREIGN KEY (post_id) REFERENCES posts(post_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='各平台的完整文案與媒體';

CREATE TABLE IF NOT EXISTS publications (
  id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  post_id VARCHAR(191) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  platform VARCHAR(64) NOT NULL,
  status VARCHAR(32) NOT NULL COMMENT 'published、unconfirmed、failed',
  verified TINYINT(1) NULL,
  visibility VARCHAR(64) NULL,
  external_id TEXT NULL,
  url TEXT NULL,
  error TEXT NULL,
  published_at DATETIME(6) NOT NULL COMMENT '送出的時間，失敗也算',
  raw JSON NOT NULL COMMENT '完整收據',
  UNIQUE KEY uq_publications_attempt (post_id, platform, published_at),
  INDEX ix_publications_published_at (published_at),
  INDEX ix_publications_platform (platform, published_at),
  CONSTRAINT fk_publications_post FOREIGN KEY (post_id) REFERENCES posts(post_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='發布收據，只增不刪（等同 ledger.jsonl）';

CREATE TABLE IF NOT EXISTS social_groups (
  platform VARCHAR(64) NOT NULL PRIMARY KEY COMMENT '平台鍵 fbgroup_<id>',
  group_id VARCHAR(32) NOT NULL,
  name VARCHAR(255) NOT NULL,
  short_name VARCHAR(255) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='社團名稱對照';

CREATE TABLE IF NOT EXISTS documents (
  path VARCHAR(512) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL PRIMARY KEY COMMENT '相對於專案根目錄',
  kind VARCHAR(32) NOT NULL COMMENT 'radar、brief、inbox、note、post_input',
  post_id VARCHAR(191) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NULL COMMENT 'post_input 所屬的貼文',
  sha256 CHAR(64) NOT NULL,
  content LONGTEXT NOT NULL,
  modified_at DATETIME(6) NOT NULL,
  synced_at DATETIME(6) NOT NULL,
  INDEX ix_documents_kind (kind, modified_at),
  INDEX ix_documents_post (post_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='文字檔全文：情報、簡報、筆記、貼文輸入檔';

CREATE TABLE IF NOT EXISTS radar_entries (
  entry_date DATE NOT NULL,
  ordinal INT NOT NULL,
  category TEXT NULL COMMENT '類別',
  content TEXT NOT NULL COMMENT '內容',
  usefulness TEXT NULL COMMENT '對我們的用處',
  status TEXT NULL COMMENT '官方、實測、轉述',
  source TEXT NULL COMMENT '來源',
  raw JSON NOT NULL COMMENT '整列，含未來新增的欄位',
  PRIMARY KEY (entry_date, ordinal)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Radar/log.md 的每一列；檔案刪掉整天的段落時保留';

CREATE TABLE IF NOT EXISTS runs (
  run_id CHAR(32) NOT NULL PRIMARY KEY,
  command VARCHAR(64) NOT NULL,
  post_id VARCHAR(191) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NULL COMMENT '指令指定的貼文；new 或打錯時可能不在 posts',
  argv JSON NOT NULL,
  status VARCHAR(16) NOT NULL COMMENT 'running、success、failed；中斷的會停在 running',
  exit_code INT NULL,
  error TEXT NULL,
  started_at DATETIME(6) NOT NULL,
  finished_at DATETIME(6) NULL,
  INDEX ix_runs_started_at (started_at),
  INDEX ix_runs_post (post_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='daily_post.py 每次執行，含失敗的生成';

-- 模板庫：給其他專案（MediaOverload 的 media_prompt）讀的介面，只有使用者接受過的模板。改欄位要連同讀取端一起改。
CREATE TABLE IF NOT EXISTS prompt_templates (
  template_id VARCHAR(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL PRIMARY KEY COMMENT 'Daily/<貼文> 或 Prompt/<頁面>',
  source VARCHAR(16) NOT NULL COMMENT 'pack 每日模板包、legacy 舊頁面',
  title VARCHAR(512) NOT NULL DEFAULT '',
  is_film TINYINT(1) NOT NULL DEFAULT 0 COMMENT '1 表示模板寫的是一段影片，不是一張圖',
  template MEDIUMTEXT NOT NULL COMMENT '空格寫成 <名稱>，其餘是固定文字',
  slots JSON NOT NULL COMMENT '[{name, hint}]，依出現順序',
  examples JSON NOT NULL COMMENT '[{空格名稱: 填空}]，發過的填法',
  motion_template MEDIUMTEXT NULL COMMENT '圖片動起來的模板，可能有自己的空格',
  accepted_at DATETIME(6) NOT NULL COMMENT '使用者接受的時間，舊頁面是第一次匯入的時間',
  updated_at DATETIME(6) NOT NULL,
  INDEX ix_prompt_templates_source (source, accepted_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='使用者接受過的模板，一列一個';

CREATE TABLE IF NOT EXISTS prompt_template_pictures (
  template_id VARCHAR(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  file VARCHAR(191) NOT NULL COMMENT '原檔名',
  fills JSON NOT NULL COMMENT '{空格名稱: 填空}，這張圖用的填法',
  width INT NOT NULL,
  height INT NOT NULL,
  image MEDIUMBLOB NOT NULL COMMENT 'JPEG，長邊最多 1536',
  PRIMARY KEY (template_id, file),
  CONSTRAINT fk_template_pictures FOREIGN KEY (template_id) REFERENCES prompt_templates(template_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='模板核准過的圖，存內容不存路徑';
