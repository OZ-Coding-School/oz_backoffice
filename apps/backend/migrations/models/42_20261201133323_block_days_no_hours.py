from tortoise import BaseDBAsyncClient

RUN_IN_TRANSACTION = True


async def upgrade(db: BaseDBAsyncClient) -> str:
    # 운영시간 폐지, 금지 시간대는 분(24:00까지)·적용 날, 겹침 허용 (A131).
    # 기존 금지 시간대는 같은 시각을 분으로 바꾸고 예전처럼 '평일'로 둔다(형식만 바꿈).
    return """
        ALTER TABLE "cohort_mentoring_block_times" DROP CONSTRAINT IF EXISTS "excl_block_times_overlap";
        ALTER TABLE "cohort_mentoring_block_times" DROP CONSTRAINT IF EXISTS "check_block_time";
        ALTER TABLE "cohort_mentoring_block_times" ADD "start_minute" SMALLINT;
        ALTER TABLE "cohort_mentoring_block_times" ADD "end_minute" SMALLINT;
        ALTER TABLE "cohort_mentoring_block_times" ADD "days" VARCHAR(20);
        UPDATE "cohort_mentoring_block_times" SET
            "start_minute" = EXTRACT(HOUR FROM "start_time") * 60 + EXTRACT(MINUTE FROM "start_time"),
            "end_minute" = EXTRACT(HOUR FROM "end_time") * 60 + EXTRACT(MINUTE FROM "end_time"),
            "days" = 'WEEKDAY';
        ALTER TABLE "cohort_mentoring_block_times"
            ALTER COLUMN "start_minute" SET NOT NULL,
            ALTER COLUMN "end_minute" SET NOT NULL,
            ALTER COLUMN "days" SET NOT NULL,
            DROP COLUMN "start_time",
            DROP COLUMN "end_time",
            ADD CONSTRAINT "check_block_minutes" CHECK (
                "start_minute" >= 0 AND "start_minute" < "end_minute" AND "end_minute" <= 1440
                AND "start_minute" % 30 = 0 AND "end_minute" % 30 = 0),
            ADD CONSTRAINT "check_block_days" CHECK ("days" IN ('EVERYDAY', 'WEEKDAY', 'WEEKEND_HOLIDAY'));
        COMMENT ON COLUMN cohort_mentoring_block_times."days" IS 'EVERYDAY: EVERYDAY\nWEEKDAY: WEEKDAY\nWEEKEND_HOLIDAY: WEEKEND_HOLIDAY';
        ALTER TABLE "cohort_mentoring_settings"
            DROP COLUMN "weekday_open_minute",
            DROP COLUMN "weekday_close_minute",
            DROP COLUMN "weekend_open_minute",
            DROP COLUMN "weekend_close_minute";"""


async def downgrade(db: BaseDBAsyncClient) -> str:
    # 운영시간은 기본값(평일 10:00~19:00, 주말 운영 안 함)으로 돌아온다. 겹치는 금지 시간대가 있으면
    # 겹침 제약을 다시 걸 수 없으니 먼저 정리한다.
    return """
        ALTER TABLE "cohort_mentoring_settings"
            ADD "weekday_open_minute" SMALLINT DEFAULT 600,
            ADD "weekday_close_minute" SMALLINT DEFAULT 1140,
            ADD "weekend_open_minute" SMALLINT,
            ADD "weekend_close_minute" SMALLINT,
            ADD CONSTRAINT "check_settings_weekday_hours" CHECK (
                ("weekday_open_minute" IS NULL AND "weekday_close_minute" IS NULL)
                OR ("weekday_open_minute" IS NOT NULL AND "weekday_close_minute" IS NOT NULL AND "weekday_open_minute" >= 0 AND "weekday_open_minute" < "weekday_close_minute"
                    AND "weekday_close_minute" <= 1440
                    AND "weekday_open_minute" % 30 = 0 AND "weekday_close_minute" % 30 = 0)),
            ADD CONSTRAINT "check_settings_weekend_hours" CHECK (
                ("weekend_open_minute" IS NULL AND "weekend_close_minute" IS NULL)
                OR ("weekend_open_minute" IS NOT NULL AND "weekend_close_minute" IS NOT NULL AND "weekend_open_minute" >= 0 AND "weekend_open_minute" < "weekend_close_minute"
                    AND "weekend_close_minute" <= 1440
                    AND "weekend_open_minute" % 30 = 0 AND "weekend_close_minute" % 30 = 0));
        ALTER TABLE "cohort_mentoring_block_times"
            DROP CONSTRAINT IF EXISTS "check_block_minutes",
            DROP CONSTRAINT IF EXISTS "check_block_days",
            ADD "start_time" TIME,
            ADD "end_time" TIME;
        UPDATE "cohort_mentoring_block_times" SET
            "start_time" = TIME '00:00' + "start_minute" * INTERVAL '1 minute',
            "end_time" = CASE WHEN "end_minute" = 1440 THEN TIME '23:59'
                              ELSE TIME '00:00' + "end_minute" * INTERVAL '1 minute' END;
        ALTER TABLE "cohort_mentoring_block_times"
            ALTER COLUMN "start_time" SET NOT NULL,
            ALTER COLUMN "end_time" SET NOT NULL,
            DROP COLUMN "start_minute",
            DROP COLUMN "end_minute",
            DROP COLUMN "days",
            ADD CONSTRAINT "check_block_time" CHECK ("start_time" < "end_time"),
            ADD CONSTRAINT "excl_block_times_overlap" EXCLUDE USING gist (
                "cohort_id" WITH =,
                daterange("period_start", "period_end", '[]') WITH &&,
                tsrange(DATE '2000-01-01' + "start_time", DATE '2000-01-01' + "end_time") WITH &&
            );"""


MODELS_STATE = (
    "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"
)
