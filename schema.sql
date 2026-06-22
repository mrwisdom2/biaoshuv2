-- ============================================================
-- 智能化标书评审系统 V2.0 - 数据库建表脚本
-- ============================================================
-- 执行: mysql -u root -p windey_bid_center < schema.sql

SET NAMES utf8mb4;
SET FOREIGN_KEY_CHECKS = 0;

-- ────────────────────────────────────────────────────────────
-- V1 技术评审规则表
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS `standard_rule` (
    `id` BIGINT NOT NULL AUTO_INCREMENT COMMENT '主键',
    `rule_id` VARCHAR(100) NOT NULL COMMENT '业务规则ID',
    `rule_content` TEXT COMMENT '历史错误示例 / 规则内容',
    `standard_opinion` TEXT COMMENT '标准审查意见',
    `rectification_guidance` TEXT COMMENT '整改指导意见',
    `keywords` VARCHAR(500) DEFAULT '' COMMENT '关键词，逗号分隔',
    `synonyms` VARCHAR(500) DEFAULT '' COMMENT '同义词，逗号分隔',
    `category` VARCHAR(100) DEFAULT '' COMMENT '规则分类',
    `is_active` TINYINT NOT NULL DEFAULT 1 COMMENT '是否启用: 1=启用, 0=禁用',
    `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_rule_id` (`rule_id`),
    KEY `idx_active` (`is_active`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='V1 技术评审规则表';


-- ────────────────────────────────────────────────────────────
-- V2 商务/合同评审规则表
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS `standard_rule_v2` (
    `id` BIGINT NOT NULL AUTO_INCREMENT COMMENT '主键',
    `rule_id` VARCHAR(100) NOT NULL COMMENT '业务规则ID',
    `rule_content` TEXT COMMENT '历史错误 (业主苛刻条款示例)',
    `standard_opinion` TEXT COMMENT '标准审查意见 / 错误原因分析',
    `rectification_guidance` TEXT COMMENT '整改指导 / 期望条款 / 修改建议 (统一字段)',
    `keywords` VARCHAR(500) DEFAULT '' COMMENT '关键词，逗号分隔',
    `synonyms` VARCHAR(500) DEFAULT '' COMMENT '同义词，逗号分隔',
    `category` VARCHAR(100) DEFAULT '' COMMENT '系统分类',
    `is_active` TINYINT NOT NULL DEFAULT 1 COMMENT '是否启用: 1=启用, 0=禁用',
    `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_rule_id` (`rule_id`),
    KEY `idx_active` (`is_active`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='V2 商务/合同评审规则表 (与 V1 结构统一)';


-- ────────────────────────────────────────────────────────────
-- 文档表
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS `document` (
    `id` BIGINT NOT NULL AUTO_INCREMENT COMMENT '主键',
    `document_id` VARCHAR(255) NOT NULL COMMENT '业务文档ID',
    `file_name` VARCHAR(500) DEFAULT '' COMMENT '文件名',
    `oss_key` VARCHAR(1000) DEFAULT '' COMMENT 'OSS 文件路径',
    `file_type` VARCHAR(50) DEFAULT 'docx' COMMENT '文件类型',
    `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_document_id` (`document_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='文档表';


-- ────────────────────────────────────────────────────────────
-- 评审任务表
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS `review_task` (
    `id` BIGINT NOT NULL AUTO_INCREMENT COMMENT '主键',
    `task_id` VARCHAR(36) NOT NULL COMMENT 'UUID 任务ID',
    `document_id` VARCHAR(255) NOT NULL COMMENT '关联文档ID',
    `lib_type` VARCHAR(50) NOT NULL COMMENT '规则库类型',
    `status` VARCHAR(20) NOT NULL DEFAULT 'pending' COMMENT '状态: pending/processing/retrieving/generating/completed/failed',
    `result_oss_key` VARCHAR(1000) DEFAULT '' COMMENT '结果文件 OSS 路径',
    `result_json_key` VARCHAR(1000) DEFAULT '' COMMENT 'JSON结果 OSS 路径',
    `stats_json` JSON COMMENT 'Pipeline 统计数据',
    `error_message` TEXT COMMENT '错误信息',
    `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_task_id` (`task_id`),
    KEY `idx_status` (`status`),
    KEY `idx_document_id` (`document_id`),
    KEY `idx_created_at` (`created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='评审任务表';


-- ────────────────────────────────────────────────────────────
-- 异步任务表
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS `async_task` (
    `id` BIGINT NOT NULL AUTO_INCREMENT COMMENT '主键',
    `task_id` VARCHAR(64) NOT NULL COMMENT 'UUID 任务ID',
    `task_type` VARCHAR(32) NOT NULL COMMENT '任务类型: rule_sync/rule_full_sync/rule_add/rule_update/rule_delete/rule_hard_delete/consistency_repair',
    `status` VARCHAR(16) NOT NULL DEFAULT 'pending' COMMENT '状态: pending/processing/completed/failed',
    `progress` INT NOT NULL DEFAULT 0 COMMENT '已处理数量',
    `total` INT NOT NULL DEFAULT 0 COMMENT '总数量',
    `params` JSON COMMENT '任务参数（原始请求体）',
    `result` JSON COMMENT '任务结果',
    `error_message` TEXT COMMENT '失败原因',
    `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_task_id` (`task_id`),
    KEY `idx_status` (`status`),
    KEY `idx_task_type` (`task_type`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='异步任务表';


SET FOREIGN_KEY_CHECKS = 1;
