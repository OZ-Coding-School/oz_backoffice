from tortoise import BaseDBAsyncClient

RUN_IN_TRANSACTION = True


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
        CREATE TABLE IF NOT EXISTS "attendance_cohort_states" (
    "id" UUID NOT NULL PRIMARY KEY,
    "generation" VARCHAR(36) NOT NULL,
    "log_version" INT NOT NULL,
    "processed_at" TIMESTAMPTZ,
    "caught_up" BOOL NOT NULL,
    "checkpoint" JSONB,
    "dashboard" JSONB,
    "pending_alerts" JSONB NOT NULL,
    "cooldowns" JSONB NOT NULL,
    "daily_counters" JSONB NOT NULL,
    "observed_names" JSONB NOT NULL,
    "unregistered_names" JSONB NOT NULL,
    "alert_audit" JSONB,
    "summary_snapshot" JSONB,
    "history" JSONB NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "cohort_id" UUID NOT NULL UNIQUE REFERENCES "cohorts" ("id") ON DELETE CASCADE
);
        CREATE TABLE IF NOT EXISTS "attendance_daily_reports" (
    "id" UUID NOT NULL PRIMARY KEY,
    "report_date" DATE NOT NULL,
    "report" JSONB NOT NULL,
    "generation" VARCHAR(36) NOT NULL,
    "revision" INT NOT NULL,
    "log_version" INT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "cohort_id" UUID NOT NULL REFERENCES "cohorts" ("id") ON DELETE RESTRICT,
    CONSTRAINT "uid_attendance__cohort__8039e1" UNIQUE ("cohort_id", "report_date")
);
        CREATE TABLE IF NOT EXISTS "attendance_deliveries" (
    "id" VARCHAR(64) NOT NULL PRIMARY KEY,
    "kind" VARCHAR(20) NOT NULL,
    "channel" VARCHAR(10) NOT NULL,
    "delivery_revision" INT NOT NULL,
    "message" JSONB NOT NULL,
    "status" VARCHAR(20) NOT NULL,
    "due_at" TIMESTAMPTZ NOT NULL,
    "attempts" SMALLINT NOT NULL,
    "lease_until" TIMESTAMPTZ,
    "sending_at" TIMESTAMPTZ,
    "error" TEXT,
    "provider_message_id" VARCHAR(64),
    "provider_channel_id" VARCHAR(32),
    "message_url" VARCHAR(500),
    "transitions" JSONB NOT NULL,
    "slack_confirmation" JSONB,
    "recovery_confirmation" JSONB,
    "guidance_completion" JSONB,
    "guidance_update" JSONB,
    "edit_lease_until" TIMESTAMPTZ,
    "manual_retries" SMALLINT NOT NULL,
    "reviewed_at" TIMESTAMPTZ,
    "review_decision" VARCHAR(20),
    "created_at" TIMESTAMPTZ NOT NULL,
    "cohort_id" UUID NOT NULL REFERENCES "cohorts" ("id") ON DELETE RESTRICT,
    "reviewed_by_id" UUID REFERENCES "users" ("id") ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS "idx_attendance__status_905379" ON "attendance_deliveries" ("status", "due_at");
CREATE INDEX IF NOT EXISTS "idx_attendance__status_b6216d" ON "attendance_deliveries" ("status", "lease_until");
CREATE INDEX IF NOT EXISTS "idx_attendance__cohort__f5b208" ON "attendance_deliveries" ("cohort_id", "created_at");
CREATE INDEX IF NOT EXISTS "idx_attendance__cohort__7e0270" ON "attendance_deliveries" ("cohort_id", "status", "created_at");
COMMENT ON COLUMN "attendance_deliveries"."kind" IS 'ALERT: ALERT\nDAILY_SUMMARY: DAILY_SUMMARY';
COMMENT ON COLUMN "attendance_deliveries"."channel" IS 'SLACK: SLACK\nDISCORD: DISCORD';
COMMENT ON COLUMN "attendance_deliveries"."status" IS 'PENDING: PENDING\nSENDING: SENDING\nSENT: SENT\nFAILED: FAILED\nUNCERTAIN: UNCERTAIN\nCANCELLED: CANCELLED';
        CREATE TABLE IF NOT EXISTS "attendance_inbox_events" (
    "event_key" VARCHAR(64) NOT NULL PRIMARY KEY,
    "generation" VARCHAR(36) NOT NULL,
    "channel_id" VARCHAR(32) NOT NULL,
    "ts" VARCHAR(32) NOT NULL,
    "text" TEXT NOT NULL,
    "is_notice" BOOL NOT NULL,
    "deleted" BOOL NOT NULL,
    "version" INT NOT NULL,
    "order_key" VARCHAR(120) NOT NULL,
    "received_at" TIMESTAMPTZ NOT NULL,
    "cohort_id" UUID NOT NULL REFERENCES "cohorts" ("id") ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS "idx_attendance__cohort__2cd374" ON "attendance_inbox_events" ("cohort_id", "generation", "order_key");
CREATE INDEX IF NOT EXISTS "idx_attendance__receive_8ae2c6" ON "attendance_inbox_events" ("received_at");
        CREATE TABLE IF NOT EXISTS "attendance_settings" (
    "id" UUID NOT NULL PRIMARY KEY,
    "status" VARCHAR(20) NOT NULL,
    "monitoring_enabled" BOOL NOT NULL,
    "notifications_enabled" BOOL NOT NULL,
    "notify_slack" BOOL NOT NULL,
    "notify_discord" BOOL NOT NULL,
    "activated_at" TIMESTAMPTZ,
    "zep_channel_ids" TEXT[] NOT NULL,
    "notice_channel_ids" TEXT[] NOT NULL,
    "class_days" SMALLINT[] NOT NULL,
    "class_start_minute" SMALLINT NOT NULL,
    "class_end_minute" SMALLINT NOT NULL,
    "lunch_start_minute" SMALLINT NOT NULL,
    "lunch_end_minute" SMALLINT NOT NULL,
    "tracking_delay_minutes" SMALLINT NOT NULL,
    "camera_on_confirm_minutes" SMALLINT NOT NULL,
    "closed_days" DATE[] NOT NULL,
    "ignored_zep_nicknames" TEXT[] NOT NULL,
    "discord_mode" VARCHAR(10) NOT NULL,
    "discord_channel_id" VARCHAR(32),
    "fallback_to_channel" BOOL NOT NULL,
    "cooldown_minutes" SMALLINT NOT NULL,
    "notify_absence" BOOL NOT NULL,
    "notify_camera_off" BOOL NOT NULL,
    "absence_message" TEXT NOT NULL,
    "camera_off_message" TEXT NOT NULL,
    "revision" INT NOT NULL,
    "delivery_revision" INT NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "cohort_id" UUID NOT NULL UNIQUE REFERENCES "cohorts" ("id") ON DELETE RESTRICT
);
COMMENT ON COLUMN "attendance_settings"."status" IS 'DRAFT: DRAFT\nRUNNING: RUNNING\nPAUSED: PAUSED\nCOMPLETED: COMPLETED\nARCHIVED: ARCHIVED';
COMMENT ON COLUMN "attendance_settings"."discord_mode" IS 'OFF: OFF\nDM: DM\nCHANNEL: CHANNEL';
        ALTER TABLE "employees" ADD "slack_member_id" VARCHAR(32) UNIQUE;
        ALTER TABLE "students" ADD "attendance_paused_until" DATE;
        ALTER TABLE "students" ADD "attendance_paused_from" DATE;
        ALTER TABLE "students" ADD "discord_user_id" VARCHAR(32);
        ALTER TABLE "students" ADD "attendance_pause_reason" VARCHAR(200);
        ALTER TABLE "students" ADD "zep_nickname" VARCHAR(100);
        CREATE UNIQUE INDEX IF NOT EXISTS "uid_students_cohort__27013c" ON "students" ("cohort_id", "zep_nickname");
        CREATE UNIQUE INDEX IF NOT EXISTS "uid_students_cohort__3bc2e4" ON "students" ("cohort_id", "discord_user_id");
        -- 출결 감시 제약 (decisions T1~T14). 기존 행은 새 칸이 NULL이라 영향 없다
        ALTER TABLE "students" ADD CONSTRAINT "check_students_attendance_pause" CHECK (
            ("attendance_paused_from" IS NULL AND "attendance_paused_until" IS NULL AND "attendance_pause_reason" IS NULL)
            OR ("attendance_paused_from" IS NOT NULL
                AND ("attendance_paused_until" IS NULL OR "attendance_paused_until" >= "attendance_paused_from")));
        ALTER TABLE "attendance_settings"
            ADD CONSTRAINT "check_attendance_status" CHECK ("status" IN ('DRAFT', 'RUNNING', 'PAUSED', 'COMPLETED', 'ARCHIVED')),
            ADD CONSTRAINT "check_attendance_discord_mode" CHECK ("discord_mode" IN ('OFF', 'DM', 'CHANNEL')),
            ADD CONSTRAINT "check_attendance_channels" CHECK (
                cardinality("zep_channel_ids") <= 5 AND cardinality("notice_channel_ids") <= 5),
            ADD CONSTRAINT "check_attendance_ignored_nicknames" CHECK (cardinality("ignored_zep_nicknames") <= 300),
            ADD CONSTRAINT "check_attendance_class_days" CHECK (
                cardinality("class_days") BETWEEN 1 AND 7 AND "class_days" <@ ARRAY[1, 2, 3, 4, 5, 6, 7]::SMALLINT[]),
            ADD CONSTRAINT "check_attendance_class_time" CHECK (
                "class_start_minute" >= 0 AND "class_start_minute" < "class_end_minute" AND "class_end_minute" <= 1440),
            ADD CONSTRAINT "check_attendance_lunch_time" CHECK (
                "lunch_start_minute" >= 0 AND "lunch_start_minute" < "lunch_end_minute" AND "lunch_end_minute" <= 1440),
            ADD CONSTRAINT "check_attendance_minutes" CHECK (
                "tracking_delay_minutes" >= 0 AND "camera_on_confirm_minutes" >= 0 AND "cooldown_minutes" >= 0),
            ADD CONSTRAINT "check_attendance_revisions" CHECK ("revision" >= 0 AND "delivery_revision" >= 0);
        -- Slack 웹훅이 채널로 기수를 찾는다 (ZEP 채널은 한 기수만: 저장 때 기수 행 잠금 안에서 겹침 검사)
        CREATE INDEX IF NOT EXISTS "idx_attendance_settings_zep_channels" ON "attendance_settings" USING gin ("zep_channel_ids");
        CREATE INDEX IF NOT EXISTS "idx_attendance_settings_notice_channels" ON "attendance_settings" USING gin ("notice_channel_ids");
        ALTER TABLE "attendance_deliveries"
            ADD CONSTRAINT "check_attendance_delivery_kind" CHECK ("kind" IN ('ALERT', 'DAILY_SUMMARY')),
            ADD CONSTRAINT "check_attendance_delivery_channel" CHECK ("channel" IN ('SLACK', 'DISCORD')),
            ADD CONSTRAINT "check_attendance_delivery_status" CHECK (
                "status" IN ('PENDING', 'SENDING', 'SENT', 'FAILED', 'UNCERTAIN', 'CANCELLED')),
            ADD CONSTRAINT "check_attendance_delivery_review" CHECK (
                "review_decision" IS NULL OR "review_decision" IN ('DELIVERED', 'NOT_DELIVERED')),
            ADD CONSTRAINT "check_attendance_delivery_counts" CHECK (
                "attempts" >= 0 AND "manual_retries" BETWEEN 0 AND 3);"""


async def downgrade(db: BaseDBAsyncClient) -> str:
    return """
        ALTER TABLE "students" DROP CONSTRAINT IF EXISTS "check_students_attendance_pause";
        DROP INDEX IF EXISTS "uid_employees_slack_m_7c65a0";
        DROP INDEX IF EXISTS "uid_students_cohort__3bc2e4";
        DROP INDEX IF EXISTS "uid_students_cohort__27013c";
        ALTER TABLE "students" DROP COLUMN "attendance_paused_until";
        ALTER TABLE "students" DROP COLUMN "attendance_paused_from";
        ALTER TABLE "students" DROP COLUMN "discord_user_id";
        ALTER TABLE "students" DROP COLUMN "attendance_pause_reason";
        ALTER TABLE "students" DROP COLUMN "zep_nickname";
        ALTER TABLE "employees" DROP COLUMN "slack_member_id";
        DROP TABLE IF EXISTS "attendance_deliveries";
        DROP TABLE IF EXISTS "attendance_inbox_events";
        DROP TABLE IF EXISTS "attendance_settings";
        DROP TABLE IF EXISTS "attendance_cohort_states";
        DROP TABLE IF EXISTS "attendance_daily_reports";"""


MODELS_STATE = (
    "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"
    "GT2X/+DwOpLvY="
)
