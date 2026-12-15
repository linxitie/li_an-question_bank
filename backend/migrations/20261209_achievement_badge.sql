-- achievement_badge：成就↔徽章图关联（P1 徽章生成器接入）
CREATE TABLE IF NOT EXISTS achievement_badge (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  achievement_id INTEGER NOT NULL REFERENCES achievement(achievement_id),
  tier INTEGER NOT NULL DEFAULT 1,
  media_asset_id VARCHAR(32) NOT NULL REFERENCES media_assets(asset_id),
  generator_snapshot_id VARCHAR(64),
  badge_version INTEGER NOT NULL DEFAULT 1,
  source VARCHAR(16) NOT NULL DEFAULT 'workbench',
  status VARCHAR(16) NOT NULL DEFAULT 'active',
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (achievement_id, tier)
);
