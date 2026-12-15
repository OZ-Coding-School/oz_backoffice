from tortoise import BaseDBAsyncClient

RUN_IN_TRANSACTION = True


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
        -- 출결 기록 재설계 (decisions T39~T43): zep_daily_logs 대신 일자·휴식·확인 항목.
        -- 발송 큐의 판정 기록 연결 칸은 지우고 새 연결 칸은 알림 PR(AT-13)에서 더한다
        DROP INDEX IF EXISTS "idx_attendance__zep_dai_d5b3e2";
        ALTER TABLE "attendance_deliveries" DROP CONSTRAINT IF EXISTS "fk_attendan_zep_dail_54da08fa";
        CREATE TABLE IF NOT EXISTS "attendance_days" (
    "id" UUID NOT NULL PRIMARY KEY,
    "attend_date" DATE NOT NULL,
    "hrd_entry_minute" SMALLINT,
    "hrd_exit_minute" SMALLINT,
    "hrd_status_code" VARCHAR(2),
    "hrd_status_name" VARCHAR(20),
    "hrd_first_fetched_at" TIMESTAMPTZ,
    "hrd_fetched_at" TIMESTAMPTZ,
    "hrd_rechecked_at" TIMESTAMPTZ,
    "zep_first_entry_at" TIMESTAMPTZ,
    "zep_camera_on_at" TIMESTAMPTZ,
    "daily_break_allowance_minutes" SMALLINT,
    "break_minutes" SMALLINT NOT NULL,
    "handled_break_minutes" SMALLINT NOT NULL,
    "final_statuses" VARCHAR(20)[] NOT NULL,
    "reasons" VARCHAR(40)[] NOT NULL,
    "finalized_at" TIMESTAMPTZ,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "cohort_id" UUID NOT NULL REFERENCES "cohorts" ("id") ON DELETE RESTRICT,
    "student_id" UUID NOT NULL REFERENCES "students" ("id") ON DELETE RESTRICT,
    CONSTRAINT "uid_attendance__student_1a2366" UNIQUE ("student_id", "attend_date")
);
CREATE INDEX IF NOT EXISTS "idx_attendance__cohort__241fdf" ON "attendance_days" ("cohort_id", "attend_date");
        CREATE TABLE IF NOT EXISTS "attendance_breaks" (
    "id" UUID NOT NULL PRIMARY KEY,
    "kind" VARCHAR(20) NOT NULL,
    "started_at" TIMESTAMPTZ NOT NULL,
    "ended_at" TIMESTAMPTZ,
    "minutes" SMALLINT NOT NULL,
    "start_message_ts" VARCHAR(32),
    "start_message_text" TEXT,
    "end_message_ts" VARCHAR(32),
    "end_message_text" TEXT,
    "over_limit_seq" SMALLINT,
    "over_daily" BOOL NOT NULL,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "day_id" UUID NOT NULL REFERENCES "attendance_days" ("id") ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS "idx_attendance__day_id_0a6e68" ON "attendance_breaks" ("day_id", "started_at");
COMMENT ON COLUMN "attendance_breaks"."kind" IS 'CAMERA_OFF: CAMERA_OFF\nZEP_EXIT: ZEP_EXIT';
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
COMMENT ON COLUMN "attendance_issues"."type" IS 'ZEP_LATE_ENTRY: ZEP_LATE_ENTRY\nBREAK_WARNING: BREAK_WARNING\nBREAK_OUTING_REQUIRED: BREAK_OUTING_REQUIRED\nDAILY_BREAK_EXCEEDED: DAILY_BREAK_EXCEEDED\nZEP_REENTRY: ZEP_REENTRY\nEARLY_EXIT: EARLY_EXIT\nLATE_CHECKOUT: LATE_CHECKOUT\nNO_CHECKOUT: NO_CHECKOUT\nNO_PARTICIPATION: NO_PARTICIPATION';
COMMENT ON COLUMN "attendance_issues"."status" IS 'OPEN: OPEN\nRESOLVED: RESOLVED';
COMMENT ON COLUMN "attendance_issues"."result" IS 'OUTING: OUTING\nLATE: LATE\nEARLY_LEAVE: EARLY_LEAVE\nABSENT: ABSENT\nBREAK: BREAK\nNOT_APPLICABLE: NOT_APPLICABLE';
COMMENT ON COLUMN "attendance_issues"."reason" IS 'NETWORK: NETWORK\nZEP_ERROR: ZEP_ERROR\nDEVICE: DEVICE\nPOWER_OUTAGE: POWER_OUTAGE\nHRD_OUTAGE: HRD_OUTAGE\nPRE_SHARED: PRE_SHARED\nOTHER: OTHER';
COMMENT ON COLUMN "attendance_issues"."hrd_recheck_result" IS 'MATCH: MATCH\nMISMATCH: MISMATCH';
        ALTER TABLE "attendance_deliveries" DROP COLUMN "zep_daily_log_id";
        DROP TABLE IF EXISTS "zep_daily_logs";
        ALTER TABLE "attendance_days"
            ADD CONSTRAINT "check_attendance_days_hrd" CHECK (
                ("hrd_entry_minute" IS NULL OR "hrd_entry_minute" BETWEEN 0 AND 1439)
                AND ("hrd_exit_minute" IS NULL OR "hrd_exit_minute" BETWEEN 0 AND 1439)
                AND ("hrd_first_fetched_at" IS NULL) = ("hrd_fetched_at" IS NULL)),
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
            -- 확인 항목이 같은 날의 휴식만 가리키게 하는 복합 FK 대상
            ADD CONSTRAINT "uid_attendance_breaks_day_id" UNIQUE ("day_id", "id");
        -- 진행 중인 휴식·ZEP 퇴실 구간은 날마다 종류별 하나
        CREATE UNIQUE INDEX IF NOT EXISTS "uid_attendance_breaks_open" ON "attendance_breaks" ("day_id", "kind")
            WHERE "ended_at" IS NULL;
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
            -- 처리 완료면 결과·사유·처리 시각이 모두 있고, 기타는 메모 필수, 휴식 처리 분은 '휴식 처리'만
            ADD CONSTRAINT "check_attendance_issues_resolution" CHECK (
                ("status" = 'RESOLVED') = ("result" IS NOT NULL AND "reason" IS NOT NULL AND "resolved_at" IS NOT NULL)
                AND ("reason" IS DISTINCT FROM 'OTHER' OR length(btrim("memo")) > 0)
                AND "handled_break_minutes" >= 0
                AND ("handled_break_minutes" = 0 OR "result" = 'BREAK')),
            -- HRD 반영 체크는 처리 완료 뒤, 재조회 결과는 체크한 뒤 (체크한 사람은 계정 삭제로 NULL이 될 수 있음)
            ADD CONSTRAINT "check_attendance_issues_hrd" CHECK (
                ("hrd_reflected_at" IS NULL OR "status" = 'RESOLVED')
                AND ("hrd_reflected_by_id" IS NULL OR "hrd_reflected_at" IS NOT NULL)
                AND ("hrd_recheck_result" IS NULL OR "hrd_reflected_at" IS NOT NULL)
                AND ("hrd_recheck_result" IS NULL) = ("hrd_rechecked_at" IS NULL));
        -- 같은 날·같은 근거의 같은 유형은 하나 (판정 작업을 다시 돌려도 중복이 생기지 않게)
        CREATE UNIQUE INDEX IF NOT EXISTS "uid_attendance_issues_source" ON "attendance_issues"
            ("day_id", "type", "attendance_break_id") NULLS NOT DISTINCT;"""


async def downgrade(db: BaseDBAsyncClient) -> str:
    return """
        DROP TABLE IF EXISTS "attendance_issues";
        DROP TABLE IF EXISTS "attendance_breaks";
        DROP TABLE IF EXISTS "attendance_days";
        CREATE TABLE IF NOT EXISTS "zep_daily_logs" (
    "id" UUID NOT NULL PRIMARY KEY,
    "log_date" DATE NOT NULL,
    "event_type" VARCHAR(20) NOT NULL,
    "category" VARCHAR(30) NOT NULL,
    "status" VARCHAR(20) NOT NULL,
    "judged_status" VARCHAR(20) NOT NULL,
    "started_at" TIMESTAMPTZ NOT NULL,
    "ended_at" TIMESTAMPTZ,
    "break_minutes" SMALLINT,
    "daily_break_minutes" SMALLINT,
    "ongoing" BOOL NOT NULL,
    "start_message_ts" VARCHAR(32),
    "start_message_text" TEXT,
    "end_message_ts" VARCHAR(32),
    "end_message_text" TEXT,
    "resolution_reason" VARCHAR(20),
    "resolution_memo" TEXT,
    "resolved_at" TIMESTAMPTZ,
    "created_at" TIMESTAMPTZ NOT NULL,
    "updated_at" TIMESTAMPTZ NOT NULL,
    "cohort_id" UUID NOT NULL REFERENCES "cohorts" ("id") ON DELETE RESTRICT,
    "resolved_by_id" UUID REFERENCES "users" ("id") ON DELETE SET NULL,
    "student_id" UUID NOT NULL REFERENCES "students" ("id") ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS "idx_zep_daily_l_cohort__cd7e48" ON "zep_daily_logs" ("cohort_id", "log_date", "status");
CREATE INDEX IF NOT EXISTS "idx_zep_daily_l_student_d99997" ON "zep_daily_logs" ("student_id", "log_date");
COMMENT ON COLUMN "zep_daily_logs"."event_type" IS 'ATTENDANCE: ATTENDANCE\nCAMERA: CAMERA';
COMMENT ON COLUMN "zep_daily_logs"."category" IS 'NORMAL_ENTRY: NORMAL_ENTRY\nLATE_ENTRY: LATE_ENTRY\nNO_ENTRY: NO_ENTRY\nNORMAL_EXIT: NORMAL_EXIT\nEARLY_EXIT: EARLY_EXIT\nNORMAL_BREAK: NORMAL_BREAK\nBREAK_OVER_LIMIT: BREAK_OVER_LIMIT\nDAILY_BREAK_OVER_LIMIT: DAILY_BREAK_OVER_LIMIT';
COMMENT ON COLUMN "zep_daily_logs"."status" IS 'NORMAL: NORMAL\nCHECK_REQUIRED: CHECK_REQUIRED\nACTION_REQUIRED: ACTION_REQUIRED\nRESOLVED: RESOLVED';
COMMENT ON COLUMN "zep_daily_logs"."judged_status" IS 'NORMAL: NORMAL\nCHECK_REQUIRED: CHECK_REQUIRED\nACTION_REQUIRED: ACTION_REQUIRED\nRESOLVED: RESOLVED';
COMMENT ON COLUMN "zep_daily_logs"."resolution_reason" IS 'NETWORK: NETWORK\nPRE_APPROVED: PRE_APPROVED\nOUTING_ADMIN: OUTING_ADMIN\nBREAK_HANDLED: BREAK_HANDLED\nOTHER: OTHER';
        ALTER TABLE "zep_daily_logs"
            ADD CONSTRAINT "check_zep_daily_logs_category" CHECK (
                ("event_type" = 'ATTENDANCE'
                    AND "category" IN ('NORMAL_ENTRY', 'LATE_ENTRY', 'NO_ENTRY', 'NORMAL_EXIT', 'EARLY_EXIT'))
                OR ("event_type" = 'CAMERA'
                    AND "category" IN ('NORMAL_BREAK', 'BREAK_OVER_LIMIT', 'DAILY_BREAK_OVER_LIMIT'))),
            ADD CONSTRAINT "check_zep_daily_logs_status" CHECK (
                "status" IN ('NORMAL', 'CHECK_REQUIRED', 'ACTION_REQUIRED', 'RESOLVED')
                AND "judged_status" IN ('NORMAL', 'CHECK_REQUIRED', 'ACTION_REQUIRED')),
            ADD CONSTRAINT "check_zep_daily_logs_resolution" CHECK (
                ("status" = 'RESOLVED') = ("resolution_reason" IS NOT NULL AND "resolved_at" IS NOT NULL)
                AND ("resolution_reason" IS NULL
                    OR "resolution_reason" IN ('NETWORK', 'PRE_APPROVED', 'OUTING_ADMIN', 'BREAK_HANDLED', 'OTHER'))
                AND ("resolution_reason" IS DISTINCT FROM 'OTHER' OR length(btrim("resolution_memo")) > 0)),
            ADD CONSTRAINT "check_zep_daily_logs_time" CHECK (
                ("ended_at" IS NULL OR "ended_at" >= "started_at")
                AND ("break_minutes" IS NULL OR "break_minutes" >= 0)
                AND ("daily_break_minutes" IS NULL OR "daily_break_minutes" >= 0));
        -- 수강생·날짜마다 처음 입실·미입실·정상 퇴실은 하나 (T20)
        CREATE UNIQUE INDEX IF NOT EXISTS "uid_zep_daily_logs_entry" ON "zep_daily_logs" ("student_id", "log_date")
            WHERE "category" IN ('NORMAL_ENTRY', 'LATE_ENTRY');
        CREATE UNIQUE INDEX IF NOT EXISTS "uid_zep_daily_logs_no_entry" ON "zep_daily_logs" ("student_id", "log_date")
            WHERE "category" = 'NO_ENTRY';
        CREATE UNIQUE INDEX IF NOT EXISTS "uid_zep_daily_logs_exit" ON "zep_daily_logs" ("student_id", "log_date")
            WHERE "category" = 'NORMAL_EXIT';
        ALTER TABLE "attendance_deliveries" ADD "zep_daily_log_id" UUID;
        ALTER TABLE "attendance_deliveries" ADD CONSTRAINT "fk_attendan_zep_dail_54da08fa" FOREIGN KEY ("zep_daily_log_id") REFERENCES "zep_daily_logs" ("id") ON DELETE RESTRICT;
        CREATE INDEX IF NOT EXISTS "idx_attendance__zep_dai_d5b3e2" ON "attendance_deliveries" ("zep_daily_log_id");"""


MODELS_STATE = (
    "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"
)
