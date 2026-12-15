from tortoise import BaseDBAsyncClient

RUN_IN_TRANSACTION = True


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
        -- 출결 기록 재구성 (decisions T53·T54): 일자 행은 HRD만, 휴식 구간은 수강생·날짜를 직접,
        -- 확인 항목 대신 히스토리, 수강생 ZEP 현재 상태. 기존 기록 행은 지운다(A62: 데이터를 옮기지 않음)
        DROP TABLE IF EXISTS "attendance_issues";
        DELETE FROM "attendance_breaks";
        DELETE FROM "attendance_days";
        ALTER TABLE "attendance_breaks"
            DROP CONSTRAINT IF EXISTS "check_attendance_breaks",
            DROP CONSTRAINT IF EXISTS "uid_attendance_breaks_day_id";
        DROP INDEX IF EXISTS "uid_attendance_breaks_open";
        DROP INDEX IF EXISTS "idx_attendance__day_id_0a6e68";
        ALTER TABLE "attendance_breaks" DROP COLUMN "day_id";
        ALTER TABLE "attendance_breaks" DROP COLUMN "over_daily";
        ALTER TABLE "attendance_breaks" ADD "counted_as_break" BOOL NOT NULL DEFAULT False;
        ALTER TABLE "attendance_breaks" ADD "attend_date" DATE NOT NULL;
        ALTER TABLE "attendance_breaks" ADD "student_id" UUID NOT NULL;
        ALTER TABLE "attendance_breaks" ADD "cohort_id" UUID NOT NULL;
        ALTER TABLE "attendance_breaks" ADD CONSTRAINT "fk_attendan_students_528d2de8" FOREIGN KEY ("student_id") REFERENCES "students" ("id") ON DELETE RESTRICT;
        ALTER TABLE "attendance_breaks" ADD CONSTRAINT "fk_attendan_cohorts_693e9102" FOREIGN KEY ("cohort_id") REFERENCES "cohorts" ("id") ON DELETE RESTRICT;
        CREATE UNIQUE INDEX IF NOT EXISTS "uid_attendance__student_594d9e" ON "attendance_breaks" ("student_id", "kind", "started_at");
        CREATE INDEX IF NOT EXISTS "idx_attendance__student_d785d3" ON "attendance_breaks" ("student_id", "attend_date");
        CREATE INDEX IF NOT EXISTS "idx_attendance__cohort__faa496" ON "attendance_breaks" ("cohort_id", "attend_date");
        ALTER TABLE "attendance_breaks"
            ADD CONSTRAINT "check_attendance_breaks" CHECK (
                "kind" IN ('CAMERA_OFF', 'ZEP_EXIT')
                AND ("ended_at" IS NULL OR "ended_at" >= "started_at")
                AND "minutes" >= 0
                AND ("over_limit_seq" IS NULL OR ("kind" = 'CAMERA_OFF' AND "over_limit_seq" >= 1))
                AND ("counted_as_break" = FALSE OR "kind" = 'ZEP_EXIT')),
            -- 히스토리가 같은 수강생·같은 날의 구간만 가리키게 하는 복합 FK 대상
            ADD CONSTRAINT "uid_attendance_breaks_day_id" UNIQUE ("student_id", "attend_date", "id");
        -- 진행 중인 휴식·ZEP 퇴실 구간은 수강생마다 종류별 하나
        CREATE UNIQUE INDEX IF NOT EXISTS "uid_attendance_breaks_open" ON "attendance_breaks" ("student_id", "kind")
            WHERE "ended_at" IS NULL;
        ALTER TABLE "attendance_days" DROP CONSTRAINT IF EXISTS "check_attendance_days_breaks";
        ALTER TABLE "attendance_days" DROP CONSTRAINT IF EXISTS "check_attendance_days_final";
        ALTER TABLE "attendance_days" DROP COLUMN "zep_camera_on_at";
        ALTER TABLE "attendance_days" DROP COLUMN "finalized_at";
        ALTER TABLE "attendance_days" DROP COLUMN "handled_break_minutes";
        ALTER TABLE "attendance_days" DROP COLUMN "final_statuses";
        ALTER TABLE "attendance_days" DROP COLUMN "reasons";
        ALTER TABLE "attendance_days" DROP COLUMN "daily_break_allowance_minutes";
        ALTER TABLE "attendance_days" DROP COLUMN "zep_first_entry_at";
        ALTER TABLE "attendance_days" DROP COLUMN "break_minutes";
        CREATE TABLE IF NOT EXISTS "attendance_histories" (
    "id" UUID NOT NULL PRIMARY KEY,
    "attend_date" DATE NOT NULL,
    "type" VARCHAR(30) NOT NULL,
    "occurred_at" TIMESTAMPTZ NOT NULL,
    "message_ts" VARCHAR(32),
    "message_text" TEXT,
    "needs_check" BOOL NOT NULL,
    "check_status" VARCHAR(20),
    "check_result" VARCHAR(30),
    "checked_at" TIMESTAMPTZ,
    "memo" TEXT,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "attendance_break_id" UUID REFERENCES "attendance_breaks" ("id") ON DELETE RESTRICT,
    "checked_by_id" UUID REFERENCES "users" ("id") ON DELETE SET NULL,
    "cohort_id" UUID NOT NULL REFERENCES "cohorts" ("id") ON DELETE RESTRICT,
    "student_id" UUID NOT NULL REFERENCES "students" ("id") ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS "idx_attendance__student_7b838a" ON "attendance_histories" ("student_id", "attend_date");
CREATE INDEX IF NOT EXISTS "idx_attendance__cohort__785e52" ON "attendance_histories" ("cohort_id", "attend_date");
CREATE INDEX IF NOT EXISTS "idx_attendance__cohort__d240f4" ON "attendance_histories" ("cohort_id", "check_status");
COMMENT ON COLUMN "attendance_histories"."type" IS 'FIRST_ENTRY: FIRST_ENTRY\nEXIT: EXIT\nREENTRY: REENTRY\nZEP_LATE_ENTRY: ZEP_LATE_ENTRY\nBREAK_OVER_LIMIT: BREAK_OVER_LIMIT\nDAILY_BREAK_EXCEEDED: DAILY_BREAK_EXCEEDED\nEARLY_EXIT: EARLY_EXIT\nLATE_CHECKOUT: LATE_CHECKOUT\nNO_CHECKOUT: NO_CHECKOUT\nNO_PARTICIPATION: NO_PARTICIPATION';
COMMENT ON COLUMN "attendance_histories"."check_status" IS 'PENDING: PENDING\nDONE: DONE';
COMMENT ON COLUMN "attendance_histories"."check_result" IS 'NO_CORRECTION: NO_CORRECTION\nCORRECTION_REQUESTED: CORRECTION_REQUESTED';
        ALTER TABLE "attendance_histories"
            ADD CONSTRAINT "fk_attendance_histories_day_break"
                FOREIGN KEY ("student_id", "attend_date", "attendance_break_id")
                REFERENCES "attendance_breaks" ("student_id", "attend_date", "id") ON DELETE RESTRICT,
            ADD CONSTRAINT "check_attendance_histories_values" CHECK (
                "type" IN ('FIRST_ENTRY', 'EXIT', 'REENTRY', 'ZEP_LATE_ENTRY', 'BREAK_OVER_LIMIT',
                    'DAILY_BREAK_EXCEEDED', 'EARLY_EXIT', 'LATE_CHECKOUT', 'NO_CHECKOUT', 'NO_PARTICIPATION')
                AND ("check_status" IS NULL OR "check_status" IN ('PENDING', 'DONE'))
                AND ("check_result" IS NULL OR "check_result" IN ('NO_CORRECTION', 'CORRECTION_REQUESTED'))),
            -- 확인 필요면 확인 상태가 있고, 확인 완료면 결과·확인 시각이 모두 있다
            -- (확인한 사람은 계정 삭제로 NULL이 될 수 있음)
            ADD CONSTRAINT "check_attendance_histories_check" CHECK (
                "needs_check" = ("check_status" IS NOT NULL)
                AND COALESCE("check_status" = 'DONE', FALSE) = ("check_result" IS NOT NULL AND "checked_at" IS NOT NULL)
                AND ("checked_by_id" IS NULL OR "checked_at" IS NOT NULL));
        -- 하루 한 번만 만드는 유형 (다시 처리해도 중복이 생기지 않게)
        CREATE UNIQUE INDEX IF NOT EXISTS "uid_attendance_histories_once" ON "attendance_histories"
            ("student_id", "attend_date", "type")
            WHERE "type" IN ('FIRST_ENTRY', 'ZEP_LATE_ENTRY', 'DAILY_BREAK_EXCEEDED', 'EARLY_EXIT',
                'LATE_CHECKOUT', 'NO_CHECKOUT', 'NO_PARTICIPATION');
        -- 1회 휴식 제한 초과는 휴식 구간마다 하나
        CREATE UNIQUE INDEX IF NOT EXISTS "uid_attendance_histories_break_over" ON "attendance_histories"
            ("attendance_break_id") WHERE "type" = 'BREAK_OVER_LIMIT';
        -- 퇴실·재입실은 근거 메시지마다 하나
        CREATE UNIQUE INDEX IF NOT EXISTS "uid_attendance_histories_message" ON "attendance_histories"
            ("student_id", "type", "message_ts") WHERE "type" IN ('EXIT', 'REENTRY');
        CREATE TABLE IF NOT EXISTS "attendance_presences" (
    "id" UUID NOT NULL PRIMARY KEY,
    "online" BOOL NOT NULL,
    "online_changed_at" TIMESTAMPTZ,
    "online_message_ts" VARCHAR(32),
    "online_message_text" TEXT,
    "camera_on" BOOL NOT NULL,
    "camera_changed_at" TIMESTAMPTZ,
    "camera_message_ts" VARCHAR(32),
    "camera_message_text" TEXT,
    "ready_at" TIMESTAMPTZ,
    "last_event_at" TIMESTAMPTZ,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "cohort_id" UUID NOT NULL REFERENCES "cohorts" ("id") ON DELETE RESTRICT,
    "student_id" UUID NOT NULL UNIQUE REFERENCES "students" ("id") ON DELETE CASCADE
);
        -- 카메라는 접속한 동안만 켜져 있다
        ALTER TABLE "attendance_presences"
            ADD CONSTRAINT "check_attendance_presences" CHECK ("camera_on" = FALSE OR "online");"""


async def downgrade(db: BaseDBAsyncClient) -> str:
    return """
        DROP TABLE IF EXISTS "attendance_presences";
        DROP TABLE IF EXISTS "attendance_histories";
        DELETE FROM "attendance_breaks";
        DELETE FROM "attendance_days";
        DROP INDEX IF EXISTS "uid_attendance_breaks_open";
        ALTER TABLE "attendance_breaks"
            DROP CONSTRAINT IF EXISTS "check_attendance_breaks",
            DROP CONSTRAINT IF EXISTS "uid_attendance_breaks_day_id";
        DROP INDEX IF EXISTS "idx_attendance__cohort__faa496";
        DROP INDEX IF EXISTS "idx_attendance__student_d785d3";
        DROP INDEX IF EXISTS "uid_attendance__student_594d9e";
        ALTER TABLE "attendance_breaks" DROP CONSTRAINT IF EXISTS "fk_attendan_cohorts_693e9102";
        ALTER TABLE "attendance_breaks" DROP CONSTRAINT IF EXISTS "fk_attendan_students_528d2de8";
        ALTER TABLE "attendance_breaks" DROP COLUMN "counted_as_break";
        ALTER TABLE "attendance_breaks" DROP COLUMN "attend_date";
        ALTER TABLE "attendance_breaks" DROP COLUMN "student_id";
        ALTER TABLE "attendance_breaks" DROP COLUMN "cohort_id";
        ALTER TABLE "attendance_breaks" ADD "day_id" UUID NOT NULL REFERENCES "attendance_days" ("id") ON DELETE RESTRICT;
        ALTER TABLE "attendance_breaks" ADD "over_daily" BOOL NOT NULL DEFAULT False;
        CREATE INDEX IF NOT EXISTS "idx_attendance__day_id_0a6e68" ON "attendance_breaks" ("day_id", "started_at");
        ALTER TABLE "attendance_days" ADD "zep_first_entry_at" TIMESTAMPTZ;
        ALTER TABLE "attendance_days" ADD "zep_camera_on_at" TIMESTAMPTZ;
        ALTER TABLE "attendance_days" ADD "daily_break_allowance_minutes" SMALLINT;
        ALTER TABLE "attendance_days" ADD "break_minutes" SMALLINT NOT NULL DEFAULT 0;
        ALTER TABLE "attendance_days" ADD "handled_break_minutes" SMALLINT NOT NULL DEFAULT 0;
        ALTER TABLE "attendance_days" ADD "final_statuses" VARCHAR(20)[] NOT NULL DEFAULT '{}';
        ALTER TABLE "attendance_days" ADD "reasons" VARCHAR(40)[] NOT NULL DEFAULT '{}';
        ALTER TABLE "attendance_days" ADD "finalized_at" TIMESTAMPTZ;
        ALTER TABLE "attendance_days"
            ADD CONSTRAINT "check_attendance_days_breaks" CHECK (
                "break_minutes" >= 0 AND "handled_break_minutes" >= 0
                AND ("daily_break_allowance_minutes" IS NULL OR "daily_break_allowance_minutes" >= 0)),
            ADD CONSTRAINT "check_attendance_days_final" CHECK (
                "final_statuses" <@ ARRAY['PRESENT', 'OUTING', 'LATE', 'EARLY_LEAVE', 'ABSENT', 'VACATION',
                    'CHECK_REQUIRED']::varchar(20)[]
                AND cardinality("reasons") <= 20);
        ALTER TABLE "attendance_breaks"
            ADD CONSTRAINT "check_attendance_breaks" CHECK (
                "kind" IN ('CAMERA_OFF', 'ZEP_EXIT')
                AND ("ended_at" IS NULL OR "ended_at" >= "started_at")
                AND "minutes" >= 0
                AND ("over_limit_seq" IS NULL OR ("kind" = 'CAMERA_OFF' AND "over_limit_seq" >= 1))
                AND ("over_daily" = FALSE OR "kind" = 'CAMERA_OFF')),
            ADD CONSTRAINT "uid_attendance_breaks_day_id" UNIQUE ("day_id", "id");
        CREATE UNIQUE INDEX IF NOT EXISTS "uid_attendance_breaks_open" ON "attendance_breaks" ("day_id", "kind")
            WHERE "ended_at" IS NULL;
        CREATE TABLE IF NOT EXISTS "attendance_issues" (
    "id" UUID NOT NULL PRIMARY KEY,
    "type" VARCHAR(30) NOT NULL,
    "status" VARCHAR(20) NOT NULL,
    "result" VARCHAR(20),
    "reason" VARCHAR(20),
    "memo" TEXT,
    "handled_break_minutes" SMALLINT NOT NULL,
    "resolved_at" TIMESTAMPTZ,
    "hrd_reflected_at" TIMESTAMPTZ,
    "hrd_recheck_result" VARCHAR(10),
    "hrd_rechecked_at" TIMESTAMPTZ,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "attendance_break_id" UUID REFERENCES "attendance_breaks" ("id") ON DELETE RESTRICT,
    "day_id" UUID NOT NULL REFERENCES "attendance_days" ("id") ON DELETE RESTRICT,
    "hrd_reflected_by_id" UUID REFERENCES "users" ("id") ON DELETE SET NULL,
    "resolved_by_id" UUID REFERENCES "users" ("id") ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS "idx_attendance__day_id_6124fe" ON "attendance_issues" ("day_id", "status");
CREATE INDEX IF NOT EXISTS "idx_attendance__status_6926a1" ON "attendance_issues" ("status", "created_at");
        ALTER TABLE "attendance_issues"
            ADD CONSTRAINT "fk_attendance_issues_day_break" FOREIGN KEY ("day_id", "attendance_break_id")
                REFERENCES "attendance_breaks" ("day_id", "id") ON DELETE RESTRICT,
            ADD CONSTRAINT "check_attendance_issues_values" CHECK (
                "type" IN ('ZEP_LATE_ENTRY', 'BREAK_WARNING', 'BREAK_OUTING_REQUIRED', 'DAILY_BREAK_EXCEEDED',
                    'ZEP_REENTRY', 'EARLY_EXIT', 'LATE_CHECKOUT', 'NO_CHECKOUT', 'NO_PARTICIPATION')
                AND "status" IN ('OPEN', 'RESOLVED')
                AND ("result" IS NULL
                    OR "result" IN ('OUTING', 'LATE', 'EARLY_LEAVE', 'ABSENT', 'BREAK', 'NOT_APPLICABLE'))
                AND ("reason" IS NULL OR "reason" IN ('NETWORK', 'ZEP_ERROR', 'DEVICE', 'POWER_OUTAGE',
                    'HRD_OUTAGE', 'PRE_SHARED', 'OTHER'))
                AND ("hrd_recheck_result" IS NULL OR "hrd_recheck_result" IN ('MATCH', 'MISMATCH'))),
            ADD CONSTRAINT "check_attendance_issues_resolution" CHECK (
                ("status" = 'RESOLVED') = ("result" IS NOT NULL AND "reason" IS NOT NULL AND "resolved_at" IS NOT NULL)
                AND ("reason" IS DISTINCT FROM 'OTHER' OR length(btrim("memo")) > 0)
                AND "handled_break_minutes" >= 0
                AND ("handled_break_minutes" = 0 OR "result" = 'BREAK')),
            ADD CONSTRAINT "check_attendance_issues_hrd" CHECK (
                ("hrd_reflected_at" IS NULL OR "status" = 'RESOLVED')
                AND ("hrd_reflected_by_id" IS NULL OR "hrd_reflected_at" IS NOT NULL)
                AND ("hrd_recheck_result" IS NULL OR "hrd_reflected_at" IS NOT NULL)
                AND ("hrd_recheck_result" IS NULL) = ("hrd_rechecked_at" IS NULL));
        CREATE UNIQUE INDEX IF NOT EXISTS "uid_attendance_issues_source" ON "attendance_issues"
            ("day_id", "type", "attendance_break_id") NULLS NOT DISTINCT;"""


MODELS_STATE = (
    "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"
)
