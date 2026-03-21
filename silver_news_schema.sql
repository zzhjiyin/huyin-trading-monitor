CREATE DATABASE IF NOT EXISTS `silver_news` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE `silver_news`;

CREATE TABLE IF NOT EXISTS news_items (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    content_hash CHAR(64) NOT NULL,
    related_asset VARCHAR(32) NOT NULL DEFAULT 'AG0',
    title VARCHAR(1024) NOT NULL,
    summary TEXT NULL,
    url VARCHAR(2048) NOT NULL,
    source VARCHAR(255) NULL,
    region VARCHAR(32) NULL,
    language_code VARCHAR(16) NULL,
    query_text VARCHAR(255) NULL,
    published_at DATETIME NULL,
    fetched_at DATETIME NOT NULL,
    raw_payload JSON NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_news_items_content_hash (content_hash),
    KEY idx_news_items_asset_published (related_asset, published_at),
    KEY idx_news_items_fetched_at (fetched_at),
    KEY idx_news_items_source (source)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS news_scores (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    news_id BIGINT UNSIGNED NOT NULL,
    scored_at DATETIME NOT NULL,
    model_version VARCHAR(64) NOT NULL,
    score DECIMAL(10,3) NOT NULL,
    bias ENUM('bullish','bearish','neutral') NOT NULL,
    confidence ENUM('low','medium','high') NOT NULL,
    recency_weight DECIMAL(10,4) NOT NULL,
    theme_weight DECIMAL(10,4) NOT NULL,
    keyword_hits JSON NULL,
    reason_text TEXT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_news_scores_once (news_id, model_version, scored_at),
    KEY idx_news_scores_scored_at (scored_at),
    KEY idx_news_scores_bias (bias),
    CONSTRAINT fk_news_scores_news_id FOREIGN KEY (news_id) REFERENCES news_items (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS macro_snapshots (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    snapshot_time DATETIME NOT NULL,
    asset VARCHAR(32) NOT NULL,
    model_version VARCHAR(64) NOT NULL,
    macro_score DECIMAL(10,3) NOT NULL,
    macro_bias VARCHAR(32) NOT NULL,
    confidence VARCHAR(16) NOT NULL,
    bullish_count INT NOT NULL DEFAULT 0,
    bearish_count INT NOT NULL DEFAULT 0,
    neutral_count INT NOT NULL DEFAULT 0,
    total_news_count INT NOT NULL DEFAULT 0,
    top_bullish_news_ids JSON NULL,
    top_bearish_news_ids JSON NULL,
    summary_text TEXT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_macro_snapshots_asset_time (asset, snapshot_time),
    KEY idx_macro_snapshots_bias (macro_bias)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
