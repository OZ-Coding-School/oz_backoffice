from tortoise import BaseDBAsyncClient

RUN_IN_TRANSACTION = True


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
        CREATE TABLE IF NOT EXISTS "discord_guilds" (
    "id" UUID NOT NULL PRIMARY KEY,
    "discord_guild_id" VARCHAR(32) NOT NULL UNIQUE,
    "guild_type" VARCHAR(20) NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL
);
COMMENT ON COLUMN "discord_guilds"."guild_type" IS 'COHORT: COHORT\nALUMNI: ALUMNI\nINTERNSHIP: INTERNSHIP';
        CREATE TABLE IF NOT EXISTS "discord_guild_templates" (
    "id" UUID NOT NULL PRIMARY KEY,
    "name" VARCHAR(50) NOT NULL,
    "description" VARCHAR(300),
    "content" JSONB NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "bootcamp_id" UUID REFERENCES "bootcamps" ("id") ON DELETE RESTRICT,
    CONSTRAINT "uid_discord_gui_bootcam_e8e326" UNIQUE ("bootcamp_id", "name")
);
COMMENT ON TABLE "discord_guild_templates" IS '과정별(bootcamp 있음)·공통(없음) 기수 서버 템플릿. 구성은 content JSON 하나.';
        CREATE TABLE IF NOT EXISTS "discord_guild_template_applications" (
    "id" UUID NOT NULL PRIMARY KEY,
    "template_name" VARCHAR(50) NOT NULL,
    "guild_id" VARCHAR(32) NOT NULL,
    "status" VARCHAR(20) NOT NULL,
    "inputs" JSONB NOT NULL,
    "plan" JSONB NOT NULL,
    "result" JSONB,
    "error_message" VARCHAR(500),
    "created_at" TIMESTAMPTZ NOT NULL,
    "started_at" TIMESTAMPTZ,
    "finished_at" TIMESTAMPTZ,
    "cohort_id" UUID NOT NULL REFERENCES "cohorts" ("id") ON DELETE CASCADE,
    "requested_by_id" UUID REFERENCES "users" ("id") ON DELETE SET NULL,
    "template_id" UUID REFERENCES "discord_guild_templates" ("id") ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS "idx_discord_gui_cohort__7164fd" ON "discord_guild_template_applications" ("cohort_id", "created_at");
COMMENT ON COLUMN "discord_guild_template_applications"."status" IS 'PENDING: PENDING\nIN_PROGRESS: IN_PROGRESS\nSUCCEEDED: SUCCEEDED\nFAILED: FAILED';
COMMENT ON TABLE "discord_guild_template_applications" IS '적용 이력. 템플릿을 지워도 남는다(이름·계획 스냅샷), 기수를 지우면 함께 지운다.';
        CREATE TABLE IF NOT EXISTS "discord_message_templates" (
    "id" UUID NOT NULL PRIMARY KEY,
    "name" VARCHAR(50) NOT NULL,
    "description" VARCHAR(300),
    "category" VARCHAR(30) NOT NULL,
    "body" VARCHAR(2000) NOT NULL,
    "variables" JSONB NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "bootcamp_id" UUID REFERENCES "bootcamps" ("id") ON DELETE RESTRICT,
    "cohort_id" UUID REFERENCES "cohorts" ("id") ON DELETE RESTRICT,
    CONSTRAINT "uid_discord_mes_bootcam_501334" UNIQUE ("bootcamp_id", "name"),
    CONSTRAINT "uid_discord_mes_cohort__a9f586" UNIQUE ("cohort_id", "name")
);
COMMENT ON COLUMN "discord_message_templates"."category" IS 'WEEKLY_SATISFACTION: WEEKLY_SATISFACTION\nLEARNING_SATISFACTION: LEARNING_SATISFACTION\nSCHEDULE_NOTICE: SCHEDULE_NOTICE\nASSIGNMENT_NOTICE: ASSIGNMENT_NOTICE\nETC: ETC';
COMMENT ON TABLE "discord_message_templates" IS '범위: 과정·기수 둘 다 없으면 전체, 하나만 있으면 그 범위 (만든 뒤 바꾸지 않음).';
        CREATE TABLE IF NOT EXISTS "discord_bot_tasks" (
    "id" BIGSERIAL NOT NULL PRIMARY KEY,
    "name" VARCHAR(100) NOT NULL,
    "description" VARCHAR(300),
    "task_type" VARCHAR(30) NOT NULL,
    "target_type" VARCHAR(20) NOT NULL,
    "schedule_type" VARCHAR(10) NOT NULL,
    "cron_expression" VARCHAR(100),
    "once_scheduled_at" TIMESTAMPTZ,
    "result_channel_name" VARCHAR(50),
    "message_body" VARCHAR(2000),
    "target_channel_name" VARCHAR(50),
    "message_variables" JSONB,
    "message_values" JSONB,
    "send_stages" TEXT[],
    "send_until" DATE,
    "send_immediately" BOOL NOT NULL,
    "is_active" BOOL NOT NULL,
    "guild_target_active" BOOL NOT NULL,
    "guild_target_channel_id" VARCHAR(32),
    "guild_result_disabled" BOOL NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "guild_id" UUID REFERENCES "discord_guilds" ("id") ON DELETE RESTRICT,
    "template_id" UUID REFERENCES "discord_message_templates" ("id") ON DELETE SET NULL,
    "template_bootcamp_id" UUID REFERENCES "bootcamps" ("id") ON DELETE RESTRICT,
    "template_cohort_id" UUID REFERENCES "cohorts" ("id") ON DELETE RESTRICT
);
COMMENT ON COLUMN "discord_bot_tasks"."task_type" IS 'ROLE_AUTOMATION: ROLE_AUTOMATION\nRESERVATION_MESSAGE: RESERVATION_MESSAGE';
COMMENT ON COLUMN "discord_bot_tasks"."target_type" IS 'COHORT: COHORT\nALUMNI: ALUMNI\nINTERNSHIP: INTERNSHIP';
COMMENT ON COLUMN "discord_bot_tasks"."schedule_type" IS 'CRON: CRON\nONCE: ONCE';
        CREATE TABLE IF NOT EXISTS "discord_task_targets" (
    "id" BIGSERIAL NOT NULL PRIMARY KEY,
    "is_active" BOOL NOT NULL,
    "message_values" JSONB,
    "target_channel_id" VARCHAR(32),
    "result_disabled" BOOL NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "bot_task_id" BIGINT NOT NULL REFERENCES "discord_bot_tasks" ("id") ON DELETE CASCADE,
    "cohort_id" UUID NOT NULL REFERENCES "cohorts" ("id") ON DELETE RESTRICT,
    CONSTRAINT "uid_discord_tas_bot_tas_30d50b" UNIQUE ("bot_task_id", "cohort_id")
);
CREATE INDEX IF NOT EXISTS "idx_discord_tas_cohort__e63597" ON "discord_task_targets" ("cohort_id");
COMMENT ON TABLE "discord_task_targets" IS '기수 대상·기수별 on/off (원본 cohort_bot_tasks).';
        CREATE TABLE IF NOT EXISTS "discord_bot_executions" (
    "id" UUID NOT NULL PRIMARY KEY,
    "execution_by" VARCHAR(10) NOT NULL,
    "status" VARCHAR(20) NOT NULL,
    "scheduled_at" TIMESTAMPTZ,
    "dry_run" BOOL NOT NULL,
    "notify_nickname" BOOL NOT NULL,
    "message_body" TEXT,
    "result" JSONB,
    "error_message" TEXT,
    "failure_reason" VARCHAR(40),
    "attempt" INT NOT NULL,
    "progress" JSONB,
    "started_at" TIMESTAMPTZ,
    "finished_at" TIMESTAMPTZ,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "bot_task_id" BIGINT NOT NULL REFERENCES "discord_bot_tasks" ("id") ON DELETE CASCADE,
    "cohort_id" UUID REFERENCES "cohorts" ("id") ON DELETE RESTRICT,
    "executed_by_id" UUID REFERENCES "users" ("id") ON DELETE SET NULL,
    "target_id" BIGINT REFERENCES "discord_task_targets" ("id") ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS "idx_discord_bot_status_374a03" ON "discord_bot_executions" ("status", "created_at");
CREATE INDEX IF NOT EXISTS "idx_discord_bot_cohort__b3d04b" ON "discord_bot_executions" ("cohort_id", "created_at");
CREATE INDEX IF NOT EXISTS "idx_discord_bot_bot_tas_fceb79" ON "discord_bot_executions" ("bot_task_id", "created_at");
COMMENT ON COLUMN "discord_bot_executions"."execution_by" IS 'AUTO: AUTO\nUSER: USER';
COMMENT ON COLUMN "discord_bot_executions"."status" IS 'PENDING: PENDING\nIN_PROGRESS: IN_PROGRESS\nCOMPLETED: COMPLETED\nFAILED: FAILED\nCANCELED: CANCELED';
        ALTER TABLE "bootcamps" ADD "crm_base_id" VARCHAR(100);
        ALTER TABLE "bootcamps" ADD "employment_sheet_alias" VARCHAR(50) UNIQUE;
        ALTER TABLE "cohorts" ADD "recruitment_start_date" DATE;
        -- 디스코드 관리 제약 (decisions G1~G10, 원본 oz_discord_admin CHECK)
        ALTER TABLE "discord_guilds"
            ADD CONSTRAINT "check_discord_guild_type" CHECK ("guild_type" IN ('ALUMNI', 'INTERNSHIP'));
        ALTER TABLE "discord_message_templates"
            ADD CONSTRAINT "check_message_template_scope" CHECK (NOT ("bootcamp_id" IS NOT NULL AND "cohort_id" IS NOT NULL)),
            ADD CONSTRAINT "check_message_template_category" CHECK ("category" IN (
                'WEEKLY_SATISFACTION', 'LEARNING_SATISFACTION', 'SCHEDULE_NOTICE', 'ASSIGNMENT_NOTICE', 'ETC'));
        CREATE UNIQUE INDEX IF NOT EXISTS "uid_discord_message_templates_global_name"
            ON "discord_message_templates" ("name") WHERE "bootcamp_id" IS NULL AND "cohort_id" IS NULL;
        CREATE UNIQUE INDEX IF NOT EXISTS "uid_discord_guild_templates_common_name"
            ON "discord_guild_templates" ("name") WHERE "bootcamp_id" IS NULL;
        ALTER TABLE "discord_guild_template_applications"
            ADD CONSTRAINT "check_guild_template_application_status" CHECK (
                "status" IN ('PENDING', 'IN_PROGRESS', 'SUCCEEDED', 'FAILED'));
        ALTER TABLE "discord_bot_tasks"
            ADD CONSTRAINT "check_bot_task_type" CHECK ("task_type" IN ('ROLE_AUTOMATION', 'RESERVATION_MESSAGE')),
            ADD CONSTRAINT "check_bot_task_target_type_value" CHECK ("target_type" IN ('COHORT', 'ALUMNI', 'INTERNSHIP')),
            ADD CONSTRAINT "check_schedule_type" CHECK (
                ("schedule_type" = 'ONCE' AND "once_scheduled_at" IS NOT NULL AND "cron_expression" IS NULL)
                OR ("schedule_type" = 'CRON' AND "cron_expression" IS NOT NULL AND "once_scheduled_at" IS NULL)),
            ADD CONSTRAINT "check_message_source" CHECK (
                ("task_type" = 'ROLE_AUTOMATION' AND "message_body" IS NULL AND "target_channel_name" IS NULL
                    AND "template_id" IS NULL AND "template_bootcamp_id" IS NULL AND "template_cohort_id" IS NULL)
                OR ("task_type" = 'RESERVATION_MESSAGE' AND "message_body" IS NOT NULL AND "target_channel_name" IS NOT NULL)),
            ADD CONSTRAINT "check_task_template_scope" CHECK (
                NOT ("template_bootcamp_id" IS NOT NULL AND "template_cohort_id" IS NOT NULL)),
            ADD CONSTRAINT "check_task_target_type" CHECK ("target_type" = 'COHORT' OR "task_type" = 'ROLE_AUTOMATION'),
            ADD CONSTRAINT "check_task_guild_target" CHECK (("target_type" = 'COHORT') = ("guild_id" IS NULL)),
            ADD CONSTRAINT "check_task_send_stages" CHECK (
                "send_stages" IS NULL OR "send_stages" <@ ARRAY['PREPARING', 'RECRUITING', 'IN_PROGRESS', 'FINISHED']::TEXT[]);
        ALTER TABLE "discord_bot_executions"
            ADD CONSTRAINT "check_execution_status" CHECK (
                "status" IN ('PENDING', 'IN_PROGRESS', 'COMPLETED', 'FAILED', 'CANCELED')),
            ADD CONSTRAINT "check_execution_by" CHECK ("execution_by" IN ('AUTO', 'USER')),
            ADD CONSTRAINT "check_execution_failure_reason" CHECK ("status" = 'FAILED' OR "failure_reason" IS NULL),
            ADD CONSTRAINT "check_execution_attempt" CHECK ("attempt" >= 1),
            ADD CONSTRAINT "check_execution_target" CHECK (("target_id" IS NULL) = ("cohort_id" IS NULL));
        -- 같은 예정 시각의 정기 실행을 두 번 만들지 않는다 (기수 대상 / 서버 대상)
        CREATE UNIQUE INDEX IF NOT EXISTS "uid_discord_executions_target_scheduled"
            ON "discord_bot_executions" ("target_id", "scheduled_at") WHERE "target_id" IS NOT NULL;
        CREATE UNIQUE INDEX IF NOT EXISTS "uid_discord_executions_guild_scheduled"
            ON "discord_bot_executions" ("bot_task_id", "scheduled_at") WHERE "target_id" IS NULL;"""


async def downgrade(db: BaseDBAsyncClient) -> str:
    return """
        DROP INDEX IF EXISTS "uid_bootcamps_employm_fa92e5";
        ALTER TABLE "cohorts" DROP COLUMN "recruitment_start_date";
        ALTER TABLE "bootcamps" DROP COLUMN "crm_base_id";
        ALTER TABLE "bootcamps" DROP COLUMN "employment_sheet_alias";
        DROP TABLE IF EXISTS "discord_bot_executions";
        DROP TABLE IF EXISTS "discord_task_targets";
        DROP TABLE IF EXISTS "discord_bot_tasks";
        DROP TABLE IF EXISTS "discord_message_templates";
        DROP TABLE IF EXISTS "discord_guild_template_applications";
        DROP TABLE IF EXISTS "discord_guild_templates";
        DROP TABLE IF EXISTS "discord_guilds";"""


MODELS_STATE = (
    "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"
)
