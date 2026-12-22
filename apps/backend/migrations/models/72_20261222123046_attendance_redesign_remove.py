from tortoise import BaseDBAsyncClient

RUN_IN_TRANSACTION = True


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
        -- 출결 재설계 R-1 (decisions T80~T82): 아침 요약·처리/정정 DM 발송 행, 출결 정정 기록,
        -- 지각 유예·퇴실 마감 설정 칸을 없앤다.
        DELETE FROM "attendance_deliveries" WHERE "kind" = 'DAILY_SUMMARY';
        DELETE FROM "attendance_deliveries"
            WHERE "kind" = 'STUDENT_DM'
              AND "message"->>'kind' IN ('BREAK_TREATED', 'BREAK_WARNED', 'WARNING_CANCELED',
                                         'NO_CORRECTION', 'CORRECTION_CREATED', 'CORRECTION_CHANGED');
        ALTER TABLE "attendance_deliveries" DROP CONSTRAINT IF EXISTS "check_attendance_delivery_kind";
        ALTER TABLE "attendance_deliveries" ADD CONSTRAINT "check_attendance_delivery_kind"
            CHECK ("kind" IN ('HISTORY_ALERT', 'STUDENT_DM'));
        COMMENT ON COLUMN "attendance_deliveries"."kind" IS 'HISTORY_ALERT: HISTORY_ALERT\nSTUDENT_DM: STUDENT_DM';
        ALTER TABLE "attendance_settings" DROP CONSTRAINT IF EXISTS "check_attendance_checkout_deadline";
        ALTER TABLE "attendance_settings" DROP CONSTRAINT IF EXISTS "check_attendance_class_time";
        ALTER TABLE "attendance_settings" DROP COLUMN "checkout_deadline_minutes";
        ALTER TABLE "attendance_settings" DROP COLUMN "late_grace_minutes";
        ALTER TABLE "attendance_settings" ADD CONSTRAINT "check_attendance_class_time" CHECK (
            "entry_minute" >= 0 AND "entry_minute" + 10 < "exit_minute" AND "exit_minute" <= 1440);
        DROP TABLE IF EXISTS "attendance_correction_histories";
        DROP TABLE IF EXISTS "attendance_corrections";"""


async def downgrade(db: BaseDBAsyncClient) -> str:
    return """
        ALTER TABLE "attendance_deliveries" DROP CONSTRAINT IF EXISTS "check_attendance_delivery_kind";
        ALTER TABLE "attendance_deliveries" ADD CONSTRAINT "check_attendance_delivery_kind"
            CHECK ("kind" IN ('HISTORY_ALERT', 'DAILY_SUMMARY', 'STUDENT_DM'));
        COMMENT ON COLUMN "attendance_deliveries"."kind" IS 'HISTORY_ALERT: HISTORY_ALERT\nDAILY_SUMMARY: DAILY_SUMMARY\nSTUDENT_DM: STUDENT_DM';
        ALTER TABLE "attendance_settings" DROP CONSTRAINT IF EXISTS "check_attendance_class_time";
        ALTER TABLE "attendance_settings" ADD "checkout_deadline_minutes" SMALLINT NOT NULL DEFAULT 60;
        ALTER TABLE "attendance_settings" ADD "late_grace_minutes" SMALLINT NOT NULL DEFAULT 0;
        ALTER TABLE "attendance_settings" ADD CONSTRAINT "check_attendance_class_time" CHECK (
            "entry_minute" >= 0 AND "late_grace_minutes" >= 0
            AND "entry_minute" + "late_grace_minutes" < "exit_minute" AND "exit_minute" <= 1440);
        ALTER TABLE "attendance_settings" ADD CONSTRAINT "check_attendance_checkout_deadline" CHECK (
            "checkout_deadline_minutes" >= 0 AND "exit_minute" + "checkout_deadline_minutes" <= 1440);
        CREATE TABLE IF NOT EXISTS "attendance_corrections" (
            "id" UUID NOT NULL PRIMARY KEY,
            "attend_date" DATE NOT NULL,
            "status" VARCHAR(20) NOT NULL,
            "reason" TEXT NOT NULL,
            "requested_at" TIMESTAMPTZ NOT NULL,
            "reflected_at" TIMESTAMPTZ,
            "reflected_hrd_status_code" VARCHAR(2),
            "reflected_hrd_entry_minute" SMALLINT,
            "reflected_hrd_exit_minute" SMALLINT,
            "closed_at" TIMESTAMPTZ,
            "created_at" TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            "updated_at" TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            "canceled_by_id" UUID REFERENCES "users" ("id") ON DELETE SET NULL,
            "cohort_id" UUID NOT NULL REFERENCES "cohorts" ("id") ON DELETE RESTRICT,
            "requested_by_id" UUID REFERENCES "users" ("id") ON DELETE SET NULL,
            "student_id" UUID NOT NULL REFERENCES "students" ("id") ON DELETE RESTRICT,
            "requested_codes" VARCHAR(2)[] NOT NULL
        );
        CREATE INDEX IF NOT EXISTS "idx_attendance__cohort__a691d9" ON "attendance_corrections" ("cohort_id", "status");
        CREATE INDEX IF NOT EXISTS "idx_attendance__cohort__ef2738" ON "attendance_corrections" ("cohort_id", "attend_date");
        CREATE INDEX IF NOT EXISTS "idx_attendance__student_a8a7f5" ON "attendance_corrections" ("student_id", "attend_date");
        CREATE UNIQUE INDEX IF NOT EXISTS "uid_attendance_corrections_pending"
            ON "attendance_corrections" ("student_id", "attend_date") WHERE "status" = 'PENDING';
        COMMENT ON TABLE "attendance_corrections" IS '출결 정정 기록 (T56·T57). 근거 히스토리는 `attendance_correction_histories`.';
        COMMENT ON COLUMN "attendance_corrections"."status" IS 'PENDING: PENDING\nREFLECTED: REFLECTED\nNOT_REFLECTED: NOT_REFLECTED\nCANCELED: CANCELED';
        ALTER TABLE "attendance_corrections" ADD CONSTRAINT "check_attendance_corrections_values" CHECK (
            "status" IN ('PENDING', 'REFLECTED', 'NOT_REFLECTED', 'CANCELED')
            AND cardinality("requested_codes") >= 1
            AND "requested_codes" <@ ARRAY['01', '02', '03', '04', '05']::VARCHAR(2)[]
            AND (cardinality("requested_codes") = 1
                OR NOT ("requested_codes" && ARRAY['01', '02']::VARCHAR(2)[]))
            AND length(btrim("reason")) > 0);
        ALTER TABLE "attendance_corrections" ADD CONSTRAINT "check_attendance_corrections_status" CHECK (
            ("reflected_at" IS NOT NULL) = ("status" = 'REFLECTED')
            AND ("reflected_hrd_status_code" IS NULL OR "status" = 'REFLECTED')
            AND ("reflected_hrd_entry_minute" IS NULL OR "status" = 'REFLECTED')
            AND ("reflected_hrd_exit_minute" IS NULL OR "status" = 'REFLECTED')
            AND ("closed_at" IS NOT NULL) = ("status" IN ('NOT_REFLECTED', 'CANCELED'))
            AND ("canceled_by_id" IS NULL OR "status" = 'CANCELED'));
        CREATE TABLE IF NOT EXISTS "attendance_correction_histories" (
            "id" UUID NOT NULL PRIMARY KEY,
            "created_at" TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            "correction_id" UUID NOT NULL REFERENCES "attendance_corrections" ("id") ON DELETE CASCADE,
            "history_id" UUID NOT NULL REFERENCES "attendance_histories" ("id") ON DELETE RESTRICT,
            CONSTRAINT "uid_attendance__correct_685416" UNIQUE ("correction_id", "history_id")
        );
        CREATE INDEX IF NOT EXISTS "idx_attendance__history_53fd7b" ON "attendance_correction_histories" ("history_id");
        COMMENT ON TABLE "attendance_correction_histories" IS '정정 기록의 근거 히스토리 (취소된 정정의 근거도 남는다).';"""


MODELS_STATE = (
    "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"
    "UQ=="
)
