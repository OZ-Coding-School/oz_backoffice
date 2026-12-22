from tortoise import BaseDBAsyncClient

RUN_IN_TRANSACTION = True


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
        -- 출결 재설계 R-2 (decisions T80·T83·T84): 히스토리 유형을 새로 나누고 확인 처리 칸을 없앤다.
        -- 휴식은 퇴장·카메라 OFF 하나로 합쳐 다시 계산하므로 기존 기록(히스토리·휴식·발송)을 지운다.
        DELETE FROM "attendance_deliveries" WHERE "kind" IN ('HISTORY_ALERT', 'STUDENT_DM');
        DELETE FROM "attendance_histories";
        DELETE FROM "attendance_breaks";
        UPDATE "attendance_presences"
            SET "away_since" = NULL, "away_message_ts" = NULL, "away_message_text" = NULL;

        -- 히스토리: 확인 칸 삭제, 유형 CHECK·부분 유니크 교체
        ALTER TABLE "attendance_histories" DROP CONSTRAINT IF EXISTS "check_attendance_histories_check";
        ALTER TABLE "attendance_histories" DROP CONSTRAINT IF EXISTS "check_attendance_histories_values";
        DROP INDEX IF EXISTS "uid_attendance_histories_once";
        DROP INDEX IF EXISTS "uid_attendance_histories_message";
        DROP INDEX IF EXISTS "uid_attendance_histories_break_over";
        DROP INDEX IF EXISTS "idx_attendance__cohort__d240f4";
        ALTER TABLE "attendance_histories" DROP CONSTRAINT IF EXISTS "attendance_histories_checked_by_id_fkey";
        ALTER TABLE "attendance_histories" DROP COLUMN "checked_at";
        ALTER TABLE "attendance_histories" DROP COLUMN "check_status";
        ALTER TABLE "attendance_histories" DROP COLUMN "check_result";
        ALTER TABLE "attendance_histories" DROP COLUMN "memo";
        ALTER TABLE "attendance_histories" DROP COLUMN "needs_check";
        ALTER TABLE "attendance_histories" DROP COLUMN "checked_by_id";
        COMMENT ON COLUMN "attendance_histories"."type" IS 'ZEP_ENTER: ZEP_ENTER\nZEP_EXIT: ZEP_EXIT\nREADY: READY\nBREAK_START: BREAK_START\nBREAK_END: BREAK_END\nQR_MISSING: QR_MISSING\nZEP_ABSENT: ZEP_ABSENT\nCAMERA_OFF: CAMERA_OFF\nBREAK_OVER_LIMIT: BREAK_OVER_LIMIT\nDAILY_BREAK_OVER: DAILY_BREAK_OVER\nOUTING_TARGET: OUTING_TARGET\nABSENCE_TARGET: ABSENCE_TARGET\nNO_CHECKOUT: NO_CHECKOUT';
        ALTER TABLE "attendance_histories" ADD CONSTRAINT "check_attendance_histories_values" CHECK (
            "type" IN ('ZEP_ENTER', 'ZEP_EXIT', 'READY', 'BREAK_START', 'BREAK_END',
                       'QR_MISSING', 'ZEP_ABSENT', 'CAMERA_OFF', 'BREAK_OVER_LIMIT',
                       'DAILY_BREAK_OVER', 'OUTING_TARGET', 'ABSENCE_TARGET', 'NO_CHECKOUT'));
        CREATE UNIQUE INDEX "uid_attendance_histories_once"
            ON "attendance_histories" ("student_id", "attend_date", "type")
            WHERE "type" IN ('READY', 'QR_MISSING', 'ZEP_ABSENT', 'CAMERA_OFF', 'DAILY_BREAK_OVER',
                             'OUTING_TARGET', 'ABSENCE_TARGET', 'NO_CHECKOUT');
        CREATE UNIQUE INDEX "uid_attendance_histories_message"
            ON "attendance_histories" ("student_id", "type", "message_ts")
            WHERE "type" IN ('ZEP_ENTER', 'ZEP_EXIT');
        CREATE UNIQUE INDEX "uid_attendance_histories_break"
            ON "attendance_histories" ("attendance_break_id", "type")
            WHERE "type" IN ('BREAK_START', 'BREAK_END', 'BREAK_OVER_LIMIT');

        -- 휴식: 종류 구분 없이 한 번에 하나, 끝난 이유·불참 분·1회 초과 경고 결정
        DROP INDEX IF EXISTS "uid_attendance__student_594d9e";
        DROP INDEX IF EXISTS "uid_attendance_breaks_open";
        ALTER TABLE "attendance_breaks" DROP CONSTRAINT IF EXISTS "check_attendance_breaks";
        ALTER TABLE "attendance_breaks" DROP COLUMN "warning_canceled";
        ALTER TABLE "attendance_breaks" DROP COLUMN "counted_as_break";
        ALTER TABLE "attendance_breaks" DROP COLUMN "over_limit_seq";
        ALTER TABLE "attendance_breaks" ADD "end_reason" VARCHAR(20);
        ALTER TABLE "attendance_breaks" ADD "overflow_minutes" SMALLINT NOT NULL DEFAULT 0;
        ALTER TABLE "attendance_breaks" ADD "over_limit_at" TIMESTAMPTZ;
        ALTER TABLE "attendance_breaks" ADD "warning_decision" VARCHAR(20);
        ALTER TABLE "attendance_breaks" ADD "warning_reason" TEXT;
        ALTER TABLE "attendance_breaks" ADD "decided_by_id" UUID;
        ALTER TABLE "attendance_breaks" ADD "decided_at" TIMESTAMPTZ;
        COMMENT ON COLUMN "attendance_breaks"."end_reason" IS 'RETURNED: RETURNED\nCLASS_END: CLASS_END\nEXCLUDED: EXCLUDED';
        COMMENT ON COLUMN "attendance_breaks"."warning_decision" IS 'PENDING: PENDING\nNO_SANCTION: NO_SANCTION\nWARNED: WARNED';
        ALTER TABLE "attendance_breaks" ADD CONSTRAINT "fk_attendan_users_ffcaf5b3"
            FOREIGN KEY ("decided_by_id") REFERENCES "users" ("id") ON DELETE SET NULL;
        CREATE UNIQUE INDEX "uid_attendance__student_ad4109" ON "attendance_breaks" ("student_id", "started_at");
        CREATE UNIQUE INDEX "uid_attendance_breaks_open" ON "attendance_breaks" ("student_id")
            WHERE "ended_at" IS NULL;
        ALTER TABLE "attendance_breaks" ADD CONSTRAINT "check_attendance_breaks" CHECK (
            "kind" IN ('CAMERA_OFF', 'ZEP_EXIT')
            AND ("end_reason" IS NULL OR "end_reason" IN ('RETURNED', 'CLASS_END', 'EXCLUDED'))
            AND ("ended_at" IS NULL) = ("end_reason" IS NULL)
            AND ("ended_at" IS NULL OR "ended_at" >= "started_at")
            AND "minutes" >= 0 AND "overflow_minutes" >= 0 AND "overflow_minutes" <= "minutes"
            AND ("warning_decision" IS NULL
                 OR "warning_decision" IN ('PENDING', 'NO_SANCTION', 'WARNED'))
            AND ("warning_decision" IS NULL) = ("over_limit_at" IS NULL)
            AND ("decided_at" IS NULL OR "warning_decision" IN ('NO_SANCTION', 'WARNED'))
            AND ("decided_by_id" IS NULL OR "decided_at" IS NOT NULL));

        -- 일자: 1일 휴식 제한·휴식·불참 분 누계
        ALTER TABLE "attendance_days" ADD "daily_break_limit_minutes" SMALLINT;
        ALTER TABLE "attendance_days" ADD "break_minutes" SMALLINT NOT NULL DEFAULT 0;
        ALTER TABLE "attendance_days" ADD "non_participation_minutes" SMALLINT NOT NULL DEFAULT 0;
        ALTER TABLE "attendance_days" ADD CONSTRAINT "check_attendance_days_zep" CHECK (
            ("daily_break_limit_minutes" IS NULL OR "daily_break_limit_minutes" >= 0)
            AND "break_minutes" >= 0 AND "non_participation_minutes" >= 0);

        -- 현재 상태: 꺼진 원인
        ALTER TABLE "attendance_presences" ADD "away_kind" VARCHAR(20);
        COMMENT ON COLUMN "attendance_presences"."away_kind" IS 'CAMERA_OFF: CAMERA_OFF\nZEP_EXIT: ZEP_EXIT';
        ALTER TABLE "attendance_presences" ADD CONSTRAINT "check_attendance_presences_away" CHECK (
            ("away_kind" IS NULL OR "away_kind" IN ('CAMERA_OFF', 'ZEP_EXIT'))
            AND ("away_kind" IS NULL OR "away_since" IS NOT NULL));"""


async def downgrade(db: BaseDBAsyncClient) -> str:
    return """
        DELETE FROM "attendance_deliveries" WHERE "kind" IN ('HISTORY_ALERT', 'STUDENT_DM');
        DELETE FROM "attendance_histories";
        DELETE FROM "attendance_breaks";

        ALTER TABLE "attendance_presences" DROP CONSTRAINT IF EXISTS "check_attendance_presences_away";
        ALTER TABLE "attendance_presences" DROP COLUMN "away_kind";

        ALTER TABLE "attendance_days" DROP CONSTRAINT IF EXISTS "check_attendance_days_zep";
        ALTER TABLE "attendance_days" DROP COLUMN "break_minutes";
        ALTER TABLE "attendance_days" DROP COLUMN "non_participation_minutes";
        ALTER TABLE "attendance_days" DROP COLUMN "daily_break_limit_minutes";

        ALTER TABLE "attendance_breaks" DROP CONSTRAINT IF EXISTS "check_attendance_breaks";
        DROP INDEX IF EXISTS "uid_attendance_breaks_open";
        DROP INDEX IF EXISTS "uid_attendance__student_ad4109";
        ALTER TABLE "attendance_breaks" DROP CONSTRAINT IF EXISTS "fk_attendan_users_ffcaf5b3";
        ALTER TABLE "attendance_breaks" DROP COLUMN "end_reason";
        ALTER TABLE "attendance_breaks" DROP COLUMN "overflow_minutes";
        ALTER TABLE "attendance_breaks" DROP COLUMN "over_limit_at";
        ALTER TABLE "attendance_breaks" DROP COLUMN "warning_decision";
        ALTER TABLE "attendance_breaks" DROP COLUMN "warning_reason";
        ALTER TABLE "attendance_breaks" DROP COLUMN "decided_by_id";
        ALTER TABLE "attendance_breaks" DROP COLUMN "decided_at";
        ALTER TABLE "attendance_breaks" ADD "warning_canceled" BOOL NOT NULL DEFAULT False;
        ALTER TABLE "attendance_breaks" ADD "counted_as_break" BOOL NOT NULL DEFAULT False;
        ALTER TABLE "attendance_breaks" ADD "over_limit_seq" SMALLINT;
        CREATE UNIQUE INDEX "uid_attendance__student_594d9e"
            ON "attendance_breaks" ("student_id", "kind", "started_at");
        CREATE UNIQUE INDEX "uid_attendance_breaks_open" ON "attendance_breaks" ("student_id", "kind")
            WHERE "ended_at" IS NULL;
        ALTER TABLE "attendance_breaks" ADD CONSTRAINT "check_attendance_breaks" CHECK (
            "kind" IN ('CAMERA_OFF', 'ZEP_EXIT')
            AND ("ended_at" IS NULL OR "ended_at" >= "started_at")
            AND "minutes" >= 0
            AND ("over_limit_seq" IS NULL OR "over_limit_seq" >= 1)
            AND ("over_limit_seq" IS NULL OR "kind" = 'CAMERA_OFF' OR "counted_as_break")
            AND ("counted_as_break" = false OR "kind" = 'ZEP_EXIT')
            AND ("warning_canceled" = false OR "over_limit_seq" IS NULL));

        DROP INDEX IF EXISTS "uid_attendance_histories_break";
        DROP INDEX IF EXISTS "uid_attendance_histories_message";
        DROP INDEX IF EXISTS "uid_attendance_histories_once";
        ALTER TABLE "attendance_histories" DROP CONSTRAINT IF EXISTS "check_attendance_histories_values";
        ALTER TABLE "attendance_histories" ADD "checked_at" TIMESTAMPTZ;
        ALTER TABLE "attendance_histories" ADD "check_status" VARCHAR(20);
        ALTER TABLE "attendance_histories" ADD "check_result" VARCHAR(30);
        ALTER TABLE "attendance_histories" ADD "memo" TEXT;
        ALTER TABLE "attendance_histories" ADD "needs_check" BOOL NOT NULL DEFAULT False;
        ALTER TABLE "attendance_histories" ADD "checked_by_id" UUID;
        ALTER TABLE "attendance_histories" ADD CONSTRAINT "attendance_histories_checked_by_id_fkey"
            FOREIGN KEY ("checked_by_id") REFERENCES "users" ("id") ON DELETE SET NULL;
        COMMENT ON COLUMN "attendance_histories"."type" IS 'FIRST_ENTRY: FIRST_ENTRY\nREADY: READY\nEXIT: EXIT\nMID_EXIT: MID_EXIT\nREENTRY: REENTRY\nEXIT_OVER_LIMIT: EXIT_OVER_LIMIT\nZEP_LATE_ENTRY: ZEP_LATE_ENTRY\nBREAK_OVER_LIMIT: BREAK_OVER_LIMIT\nDAILY_BREAK_EXCEEDED: DAILY_BREAK_EXCEEDED\nLOW_PARTICIPATION: LOW_PARTICIPATION\nEARLY_EXIT: EARLY_EXIT\nLATE_CHECKOUT: LATE_CHECKOUT\nNO_CHECKOUT: NO_CHECKOUT\nNO_PARTICIPATION: NO_PARTICIPATION';
        COMMENT ON COLUMN "attendance_histories"."check_status" IS 'PENDING: PENDING\nDONE: DONE';
        COMMENT ON COLUMN "attendance_histories"."check_result" IS 'NO_CORRECTION: NO_CORRECTION\nBREAK_TREATED: BREAK_TREATED\nWARNING_CANCELED: WARNING_CANCELED\nCORRECTION_REQUESTED: CORRECTION_REQUESTED\nEARLY_EXIT_FOLLOWED: EARLY_EXIT_FOLLOWED';
        ALTER TABLE "attendance_histories" ADD CONSTRAINT "check_attendance_histories_values" CHECK (
            "type" IN ('FIRST_ENTRY', 'READY', 'EXIT', 'MID_EXIT', 'REENTRY', 'EXIT_OVER_LIMIT',
                       'ZEP_LATE_ENTRY', 'BREAK_OVER_LIMIT', 'DAILY_BREAK_EXCEEDED',
                       'LOW_PARTICIPATION', 'EARLY_EXIT', 'LATE_CHECKOUT', 'NO_CHECKOUT',
                       'NO_PARTICIPATION')
            AND ("check_status" IS NULL OR "check_status" IN ('PENDING', 'DONE'))
            AND ("check_result" IS NULL OR "check_result" IN (
                'NO_CORRECTION', 'BREAK_TREATED', 'WARNING_CANCELED', 'CORRECTION_REQUESTED',
                'EARLY_EXIT_FOLLOWED')));
        ALTER TABLE "attendance_histories" ADD CONSTRAINT "check_attendance_histories_check" CHECK (
            "needs_check" = ("check_status" IS NOT NULL)
            AND COALESCE("check_status" = 'DONE', false) = ("check_result" IS NOT NULL AND "checked_at" IS NOT NULL)
            AND ("checked_by_id" IS NULL OR "checked_at" IS NOT NULL));
        CREATE INDEX "idx_attendance__cohort__d240f4" ON "attendance_histories" ("cohort_id", "check_status");
        CREATE UNIQUE INDEX "uid_attendance_histories_once"
            ON "attendance_histories" ("student_id", "attend_date", "type")
            WHERE "type" IN ('FIRST_ENTRY', 'READY', 'ZEP_LATE_ENTRY', 'DAILY_BREAK_EXCEEDED',
                             'LOW_PARTICIPATION', 'EARLY_EXIT', 'LATE_CHECKOUT', 'NO_CHECKOUT',
                             'NO_PARTICIPATION');
        CREATE UNIQUE INDEX "uid_attendance_histories_message"
            ON "attendance_histories" ("student_id", "type", "message_ts")
            WHERE "type" IN ('EXIT', 'MID_EXIT', 'REENTRY');
        CREATE UNIQUE INDEX "uid_attendance_histories_break_over"
            ON "attendance_histories" ("attendance_break_id", "type")
            WHERE "type" IN ('BREAK_OVER_LIMIT', 'EXIT_OVER_LIMIT');"""


MODELS_STATE = (
    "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"
    "ezf/8fRER5GA=="
)
