from tortoise import BaseDBAsyncClient

RUN_IN_TRANSACTION = True


async def upgrade(db: BaseDBAsyncClient) -> str:
    return """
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
        ALTER TABLE "bootcamps" ADD "attendance_slack_channel_id" VARCHAR(32);
        ALTER TABLE "attendance_deliveries" ADD "resolution_update" JSONB;
        ALTER TABLE "attendance_deliveries" ADD "zep_daily_log_id" UUID;
        ALTER TABLE "attendance_deliveries" DROP COLUMN "slack_confirmation";
        ALTER TABLE "attendance_deliveries" DROP COLUMN "guidance_update";
        ALTER TABLE "attendance_deliveries" DROP COLUMN "recovery_confirmation";
        ALTER TABLE "attendance_deliveries" DROP COLUMN "guidance_completion";
        COMMENT ON COLUMN "attendance_deliveries"."kind" IS 'LOG_ALERT: LOG_ALERT\nDAILY_SUMMARY: DAILY_SUMMARY';
        ALTER TABLE "attendance_settings" ADD "reentry_wait_minutes" SMALLINT NOT NULL DEFAULT 10;
        ALTER TABLE "attendance_settings" ADD "daily_break_limit_minutes" SMALLINT NOT NULL DEFAULT 60;
        ALTER TABLE "attendance_settings" ADD "entry_minute" SMALLINT NOT NULL DEFAULT 610;
        ALTER TABLE "attendance_settings" ADD "break_limit_minutes" SMALLINT NOT NULL DEFAULT 20;
        ALTER TABLE "attendance_settings" ADD "admin_basis" VARCHAR(20) NOT NULL DEFAULT 'DAILY_TOTAL';
        ALTER TABLE "attendance_settings" ADD "late_grace_minutes" SMALLINT NOT NULL DEFAULT 10;
        ALTER TABLE "attendance_settings" ADD "zep_log_channel_id" VARCHAR(32);
        ALTER TABLE "attendance_settings" ADD "dm_messages" JSONB NOT NULL;
        ALTER TABLE "attendance_settings" ADD "exit_minute" SMALLINT NOT NULL DEFAULT 1120;
        ALTER TABLE "attendance_settings" DROP COLUMN "tracking_delay_minutes";
        ALTER TABLE "attendance_settings" DROP COLUMN "notify_absence";
        ALTER TABLE "attendance_settings" DROP COLUMN "camera_on_confirm_minutes";
        ALTER TABLE "attendance_settings" DROP COLUMN "ignored_zep_nicknames";
        ALTER TABLE "attendance_settings" DROP COLUMN "cooldown_minutes";
        ALTER TABLE "attendance_settings" DROP COLUMN "fallback_to_channel";
        ALTER TABLE "attendance_settings" DROP COLUMN "notice_channel_ids";
        ALTER TABLE "attendance_settings" DROP COLUMN "notify_camera_off";
        ALTER TABLE "attendance_settings" DROP COLUMN "absence_message";
        ALTER TABLE "attendance_settings" DROP COLUMN "zep_channel_ids";
        ALTER TABLE "attendance_settings" DROP COLUMN "class_end_minute";
        ALTER TABLE "attendance_settings" DROP COLUMN "class_start_minute";
        ALTER TABLE "attendance_settings" DROP COLUMN "camera_off_message";
        ALTER TABLE "attendance_settings" DROP COLUMN "discord_channel_id";
        ALTER TABLE "attendance_settings" DROP COLUMN "discord_mode";
        COMMENT ON COLUMN attendance_settings."admin_basis" IS 'PER_BREAK: PER_BREAK\nDAILY_TOTAL: DAILY_TOTAL';
        DROP TABLE IF EXISTS "attendance_daily_reports";
        DROP TABLE IF EXISTS "attendance_cohort_states";
        DROP TABLE IF EXISTS "attendance_inbox_events";
        ALTER TABLE "attendance_deliveries" ADD CONSTRAINT "fk_attendan_zep_dail_54da08fa" FOREIGN KEY ("zep_daily_log_id") REFERENCES "zep_daily_logs" ("id") ON DELETE RESTRICT;
        CREATE INDEX IF NOT EXISTS "idx_attendance__zep_dai_d5b3e2" ON "attendance_deliveries" ("zep_daily_log_id");
        CREATE INDEX IF NOT EXISTS "idx_attendance__zep_log_44f8cd" ON "attendance_settings" ("zep_log_channel_id");
        -- 출결 감시 테이블 정리 (decisions T19·T20·T22·T23·T24·T28). AT-1 테이블에는 운영 데이터가 없다
        ALTER TABLE "attendance_deliveries" DROP CONSTRAINT IF EXISTS "check_attendance_delivery_kind";
        ALTER TABLE "attendance_deliveries"
            ADD CONSTRAINT "check_attendance_delivery_kind" CHECK ("kind" IN ('LOG_ALERT', 'DAILY_SUMMARY'));
        ALTER TABLE "attendance_settings"
            ADD CONSTRAINT "check_attendance_admin_basis" CHECK ("admin_basis" IN ('PER_BREAK', 'DAILY_TOTAL')),
            ADD CONSTRAINT "check_attendance_class_time" CHECK (
                "entry_minute" >= 0 AND "late_grace_minutes" >= 0
                AND "entry_minute" + "late_grace_minutes" < "exit_minute" AND "exit_minute" <= 1440),
            ADD CONSTRAINT "check_attendance_break_limits" CHECK (
                "break_limit_minutes" >= 1 AND "daily_break_limit_minutes" >= 1 AND "reentry_wait_minutes" >= 0),
            ADD CONSTRAINT "check_attendance_closed_days" CHECK (cardinality("closed_days") <= 366),
            ADD CONSTRAINT "check_attendance_dm_messages" CHECK (
                jsonb_typeof("dm_messages") = 'object'
                AND "dm_messages" ?& ARRAY['LATE_ENTRY', 'NO_ENTRY', 'EARLY_EXIT', 'BREAK_OVER_LIMIT', 'DAILY_BREAK_OVER_LIMIT']
                AND "dm_messages" - ARRAY['LATE_ENTRY', 'NO_ENTRY', 'EARLY_EXIT', 'BREAK_OVER_LIMIT', 'DAILY_BREAK_OVER_LIMIT'] = '{}'::jsonb);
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
            WHERE "category" = 'NORMAL_EXIT';"""


async def downgrade(db: BaseDBAsyncClient) -> str:
    return """
        DROP INDEX IF EXISTS "uid_zep_daily_logs_entry";
        DROP INDEX IF EXISTS "uid_zep_daily_logs_no_entry";
        DROP INDEX IF EXISTS "uid_zep_daily_logs_exit";
        ALTER TABLE "attendance_deliveries" DROP CONSTRAINT IF EXISTS "check_attendance_delivery_kind";
        ALTER TABLE "attendance_settings" DROP CONSTRAINT IF EXISTS "check_attendance_class_time";
        ALTER TABLE "attendance_settings" DROP CONSTRAINT IF EXISTS "check_attendance_closed_days";
        DROP INDEX IF EXISTS "idx_attendance__zep_log_44f8cd";
        DROP INDEX IF EXISTS "idx_attendance__zep_dai_d5b3e2";
        ALTER TABLE "attendance_deliveries" DROP CONSTRAINT IF EXISTS "fk_attendan_zep_dail_54da08fa";
        ALTER TABLE "bootcamps" DROP COLUMN "attendance_slack_channel_id";
        ALTER TABLE "attendance_deliveries" ADD "slack_confirmation" JSONB;
        ALTER TABLE "attendance_deliveries" ADD "guidance_update" JSONB;
        ALTER TABLE "attendance_deliveries" ADD "recovery_confirmation" JSONB;
        ALTER TABLE "attendance_deliveries" ADD "guidance_completion" JSONB;
        ALTER TABLE "attendance_deliveries" DROP COLUMN "resolution_update";
        ALTER TABLE "attendance_deliveries" DROP COLUMN "zep_daily_log_id";
        COMMENT ON COLUMN "attendance_deliveries"."kind" IS 'ALERT: ALERT\nDAILY_SUMMARY: DAILY_SUMMARY';
        ALTER TABLE "attendance_settings" ADD "tracking_delay_minutes" SMALLINT NOT NULL DEFAULT 0;
        ALTER TABLE "attendance_settings" ADD "notify_absence" BOOL NOT NULL DEFAULT True;
        ALTER TABLE "attendance_settings" ADD "camera_on_confirm_minutes" SMALLINT NOT NULL DEFAULT 3;
        ALTER TABLE "attendance_settings" ADD "ignored_zep_nicknames" TEXT[] NOT NULL DEFAULT '{}';
        ALTER TABLE "attendance_settings" ADD "cooldown_minutes" SMALLINT NOT NULL DEFAULT 60;
        ALTER TABLE "attendance_settings" ADD "fallback_to_channel" BOOL NOT NULL DEFAULT False;
        ALTER TABLE "attendance_settings" ADD "notice_channel_ids" TEXT[] NOT NULL DEFAULT '{}';
        ALTER TABLE "attendance_settings" ADD "notify_camera_off" BOOL NOT NULL DEFAULT True;
        ALTER TABLE "attendance_settings" ADD "absence_message" TEXT NOT NULL DEFAULT '';
        ALTER TABLE "attendance_settings" ADD "zep_channel_ids" TEXT[] NOT NULL DEFAULT '{}';
        ALTER TABLE "attendance_settings" ADD "class_end_minute" SMALLINT NOT NULL DEFAULT 1130;
        ALTER TABLE "attendance_settings" ADD "class_start_minute" SMALLINT NOT NULL DEFAULT 600;
        ALTER TABLE "attendance_settings" ADD "camera_off_message" TEXT NOT NULL DEFAULT '';
        ALTER TABLE "attendance_settings" ADD "discord_channel_id" VARCHAR(32);
        ALTER TABLE "attendance_settings" ADD "discord_mode" VARCHAR(10) NOT NULL DEFAULT 'OFF';
        ALTER TABLE "attendance_settings" DROP COLUMN "reentry_wait_minutes";
        ALTER TABLE "attendance_settings" DROP COLUMN "daily_break_limit_minutes";
        ALTER TABLE "attendance_settings" DROP COLUMN "entry_minute";
        ALTER TABLE "attendance_settings" DROP COLUMN "break_limit_minutes";
        ALTER TABLE "attendance_settings" DROP COLUMN "admin_basis";
        ALTER TABLE "attendance_settings" DROP COLUMN "late_grace_minutes";
        ALTER TABLE "attendance_settings" DROP COLUMN "zep_log_channel_id";
        ALTER TABLE "attendance_settings" DROP COLUMN "dm_messages";
        ALTER TABLE "attendance_settings" DROP COLUMN "exit_minute";
        COMMENT ON COLUMN attendance_settings."discord_mode" IS 'OFF: OFF\nDM: DM\nCHANNEL: CHANNEL';
        DROP TABLE IF EXISTS "zep_daily_logs";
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
        ALTER TABLE "attendance_deliveries"
            ADD CONSTRAINT "check_attendance_delivery_kind" CHECK ("kind" IN ('ALERT', 'DAILY_SUMMARY'));
        ALTER TABLE "attendance_settings"
            ADD CONSTRAINT "check_attendance_discord_mode" CHECK ("discord_mode" IN ('OFF', 'DM', 'CHANNEL')),
            ADD CONSTRAINT "check_attendance_channels" CHECK (
                cardinality("zep_channel_ids") <= 5 AND cardinality("notice_channel_ids") <= 5),
            ADD CONSTRAINT "check_attendance_ignored_nicknames" CHECK (cardinality("ignored_zep_nicknames") <= 300),
            ADD CONSTRAINT "check_attendance_class_time" CHECK (
                "class_start_minute" >= 0 AND "class_start_minute" < "class_end_minute" AND "class_end_minute" <= 1440),
            ADD CONSTRAINT "check_attendance_minutes" CHECK (
                "tracking_delay_minutes" >= 0 AND "camera_on_confirm_minutes" >= 0 AND "cooldown_minutes" >= 0);
        CREATE INDEX IF NOT EXISTS "idx_attendance_settings_zep_channels" ON "attendance_settings" USING gin ("zep_channel_ids");
        CREATE INDEX IF NOT EXISTS "idx_attendance_settings_notice_channels" ON "attendance_settings" USING gin ("notice_channel_ids");"""


MODELS_STATE = (
    "eJztfWuT4jiy9l8h+NQTUW8v1yqKOO+JcFHuaqa51HKZmd72hMMYV5W3webYpqdr9+x/P5"
    "Jv+CIZy9ggG30BYzsFPClLmU+mUv+ub/W1sjE/jpXtSjHm6qu2343hqXq/9u+6Jm0VcIC/"
    "6aZWl3a7wy3whCWtNo6Ufbto2vfbl6SVaRmSbIGrL9LGVMCptWLKhrqzVF0DZ7X9ZgNP6j"
    "K4UdVeD6f2mvo/e0W09FfFelMMcOHbn+C0qq2Vn4oJP36r701wAZyUDUWylLUoWXVwz7e6"
    "aUnW3kRdMRTQqAnPyPqbboCzsNHdd/FFVTbrEAbqGjZgnxet9519brkcPn6y74Q/egUa2e"
    "y32uHu3bv1pmv+7fu9uv4IZeC1V0VTDPhjAmDA/+qi551y/jc4YRl7xf/D68OJtfIi7TcQ"
    "0vp/vew1GSJZA0r5aL5JhrL+qK7Nj5ryl6iu/9v9lQEJUZxMF+KcX4hinUAZsq5BRaqaBZ"
    "H/93+cdg/Y2Gfr8AsGn7nZh/btLzYaumm9GvZFG7n6f2xByZIcUVuLB8CdfuOAF0N+AP4c"
    "r+23NvpD8GskTVZiWog0EVEH+AtZFOGdOGji0Jc9YD3o0oNdny+Wj/xk0a+5B4I2Bq/TWb"
    "/mvNdTqaK+lX6KG0V7td7Ax1YjQTW/cTNbO62GrR0dPJjOcztxr7TsS1BJB6VoqvzdPkZq"
    "BP0sBGUyqcDt6QVrIHV3D2PcToNxG49xO4bxWjV3G+ldhJ/FnaG8KIbi9u4sD0FCcxRroz"
    "7hxny/Bl8FbTIcfHE/u0dZnoZmGk018ZpqxjS1lSz5TQRDGvxHGdUTbYNmnYy5xeAz/wiG"
    "JOcAaGYq2sdAM+6RoHHjh+HTcrqc92v+IR2j18EQyDSb+NLnm0jqz/zkcTh5Ipy6PbF+zT"
    "0AWnl+nk1/g8rzjgRtxv/KDxbwnHdEh54M5Yeq/OXYaTFlPQKILXWroCebiGhEU2tX9qN3"
    "QM2zlYextRiO+fmCGz/D5rem+T8bGy9uwcMrLfvse+Tsh9uIXvxGar8PF59r8GPtH9MJH7"
    "Xg/PsW/6jD3yTtLV3U9L9EaR3ExDvtnYro+Z+KbIHBTzIBCAQmRUyQ4lEzs12RzrBIsixi"
    "D1bA/yF8rsKSOTxWZ7Kr06MP/uB6qm3e3Y5RkufM7cOJj9l+t86o9bAk0zotWkeMru6vDw"
    "6uYW5DJGMwMOInUBqUDbensBaBZ8tUDEJkAyJ5EkSlhRNSbi/fkRyQx+iFof2kG4r6qn1R"
    "3mMGewRQl7hcgmZ8wrKcuB7OHp4kQ/rLJyqDvQoAAP6rYtkQzMA4MhsOFvXEwSEHkAd2Q2"
    "lhpnMwOIoyZlTEIA579kqSv/8lGWsx1MXhFb2lR87498YvbVvb6BlJk15tpOBfgn/AVcSU"
    "21tvnCzre83Ccvnxm26SuHwdzDRvouTcXwCX/62+M/Qf6tp53J1v885AjG223hsN/Fv/jI"
    "QAGHlPC3kf1GYWriUoTzVt/4X7wk37NftN0J6m06cR368574I24X7jZ5DFBG90UCvxRwup"
    "IfSDgRSmWT0Zfe9Wt5sG924XDzy8xnzvanthzPe+Rq2n8b2ZV8i8Qir8FZxXOODmA+6Rv5"
    "SLcoAe4ZqE9IJ3SeBfKz6riLkUtLgUylZSNyTWqi+Qj4V6HPBy26dvkvkGzI2dZJp/6QaR"
    "X4AQrV5ArhDQiXOpTsmjom0SC+PbTePrdvG+bjfm67p01UkphNE2aAb+aA6hoAG79tMneB"
    "28ZSEk8s+h2gE4FRHoYYVji9BPQlQulwGHojG+2UyDdBOPdDOK9Eo1rDcROoxoVxSNc1gq"
    "yQ0t3wCfgDD0IqPDyQ4yX9JGPC2NDNEMyycrlvR0IM/EwkREWT4ZPaxLnGyzLX7xh2Ko4O"
    "9k0TayAaZzmnXu2AEn6BzZANM5zTpXTVGSLfUHwpB50PWNImkYFiYoF1HxCggWNev6Z86r"
    "14fpdBRS6cNwEZk0l+MHHpiRti7BTarDDg4ni8gMupFMS9zor6qW4QmLCbOni+any2GJsw"
    "ylYUmmZZq1DMZCc79TDCCzVRHJ98cG0ogwG00JRlOWCoBVQEmDwiwV4Bq1jksFiMWu8VHW"
    "QPQzVi4hMiC78p++zJSNZCMc7wxJlRpK1idwIW5EOlswLzU7aMiU2KqAVmQ0H5gKlixtd3"
    "NLennBhvURd90kxfdX7v2QJ315KSTnWNnuNvq7Yo+Y3tfFkoq/RS6xbAAasgGYCVW1yTSN"
    "CeWPCWTPW0SM5ddF/BFvHCSENSLGYE1OWwzONiemLvJuU1UzU24i6YuRHpZiYZs/V58Osm"
    "ewVB3kyOhI1Vo2Z1FhsmEZuyfRrHTX7Z3HqAxWlQuZlKzcHDMoSzOQVNigzFQaIa+CCLTp"
    "mRmTlMHKjMnLGpMXqo1QVoDpLYnwqOwkw9oqCQURorckGpFr/2a2Aul6TMTLLtagKDc9/w"
    "zd4M8iQDgiRvPijMyrYtIti0laFxOvr7nfKIhg2UL5aaFx9gWqsKwryX3h/1iEPBcPxg9j"
    "7o9fQt7LaDp58m4PwD4YTR9YtgfzLFm2R+W0nmu2h+eMnJizUFXfLfQoWYq0PRGnBWiich"
    "gV6TGFOxbCX4r1PLy3FOrrzFe6Cl/J0Tn0kE9afo1ohmYjvz7jn5YjbgYXQNoHgjaYThYz"
    "brDo17wjQRtOFvxs0q8574L2zM0WIpx9xF+nD/1a6KOgfZrx/IibDGAlucOxoD1yw9HXfs"
    "1+q2dwLQrYX2EDxh7RTWQkKy2HEK3aiu52KwXe7Ra+nnsLsVOMrIORHltuKsFzjosyvI/h"
    "zTw5PPTltOmZJ3eNWsd5cmFG0qP4CQOZMUEWyoyWfNFNFX4zIbARMQZrBFboJhNCGhBhGz"
    "vQurHDRU2qQpIXDkNkHF7i2DoicFvOx/9ofD02s6RIYYBPeA4gk/BndA4HR9ENjIUpcPUm"
    "oxyw9Zi0Z7fJqnfjyDxOnCiCWA5yyObNThGj16dVRAeopMc8QEPlXlcFsji9fqwE9VRTFj"
    "p4Sfngn1SAmgarIIdNifKPWISH0YTIRWy8PR7BEL2xi4UyrieUwdK+CgsY7AxVN1TrPQ7v"
    "fCttNkMNk48UlIvArDpORckmIfB7wdv/a7fubnvgqv0b4Ye7BMTnY240iheXkUxYQsL2Ek"
    "xZP6HyMaIditO/6oPpcjbnYZgNvsPA2+fpzA67wXc6AmT2GHOSVsItnLFwLDefD58mbkVX"
    "ArV4cv2adyRooN+Cj6MRHUphUR089OXk91lU5xq1zvLzLsQn7BRjqwJrwXWLsqPleWTPfo"
    "OVw+0cOXsz5VWFXwt/NOdbcUf94SSxm1TesRFoQTzYj8xZvh5nmRlTVZtWS1GXic6Y04kh"
    "6IsWJ6gkoqEJigxXhCjLQEkO8wchyzFOGrRTqmYf3kQCKIheh97Hk5IaWHSOGjmVwKKgNE"
    "RJ8aW3MgR+UEnpKWX1j4p3ir75UeqAaQ3u+VY/7DwWvMKcKFqcKLZ46hoXT520qyDbTPBc"
    "ejKUH6ryVyaKIyLKNsihJ1IQ5zQM5Z+KbIE5WzLJitLEBCmOmmfMBGmnqkrTTqhK045XpW"
    "HUIR796lKHLA5bNa2z1XVsdV31YGWr66q5uq60cCYQ7+jVCcTU5EnrE+jANYcVCuhpKwd4"
    "2cJFtnCRLVwsEdD5LVyM5Eadnl94JHerIgopNHsOl3yIiAMl5Cnio0B+74mkSx6NAdWFvX"
    "wvN8HrXaMDX7u9mrCX1j1Z2K+7XRl8WK3at/BKR6594Hp3v3yM3iC/dIHoqrMGp1at+05N"
    "kmXFNP+21rcA37/JkiVt9NePu3cgJzcaUKLX7Dpf5jQC5ZTOxygHS92PQ+7JExz0DvCDDr"
    "ZWYpvzsDAYLWGwqKZi6OM5WIQozaGvjDRsMxUN20ygYZtxGpbxB+dw0ZgZVogZ5udDXSab"
    "BHob4ZQphPUQvynRbrDNey9B6RxZI7bnxbJBqJkGWVwMPx2WM0KSJi52Mb6ZNh3nQzhffI"
    "VChnGMSlATbJoLUHaUdtYcODsSAyZN6jdhbaKTNz+moXsXsfXxyfZhol2Y0h4sZOPicHDD"
    "/nGMG6HVKLxsUaJLm33V3Y2OshjUGTajY+4NHv3qujcs7a9qWmdpfzT5YixTpdBMlTRB/h"
    "Bnmz3Ej6SLKwJ/oQH9o0Q8AQl/Tv79DfxxTbF8zp9x8cztooBTiboCqTyBBEcg5gcQhvjz"
    "jetTBG3+/qxqimC4Un8g8AVj4EaRNMyAEZSL4AxGp8JmIg/78w4LD9PpKGRHPwyju3svxw"
    "/87EPThh7cpDpmAaIGr2rYU4foFj7YGcqL+pOkd+NbqNo2fQWMJMZWXEmmQrglYkSsevRN"
    "IelCkmUp2hr6D6Kzh6f8JmmasiEE/0gz1VMG252SUSqMSGNaj2s9DZEW9REJ6TSMOCPVkk"
    "m1mGceg5yYWvtsrCeKVVV+5yZCr2H63Qkkm2Me57KLVdXAL5RcC0KGoNYiiOKJtYD+8s5n"
    "CD6lrhel7eH+8rG0hgPn5pb1Y4wbNYxbWHMx7JP3CYoJs82CYkXHAD7QxkNbj2hYw1JJlm"
    "MJ0U0AEVp+EQCB00oMX1DmqsErY8m7ETfJsAuSK9avuQeCNp08Te0ieO6BoPGTR3iH/QbL"
    "HHKDxfA3HhY6dI4EDfr+Q6dMnntUTzdgFJ0vpZqyDmbQ170KGiQjflCyVaM48+d6fHrYUG"
    "z0CMk2pDRD/RjqAC5jrzrpAdlmTnwLJ04ElHGdZPMAYy7xXbqcHBZjLq9R62mYS/oWYtE7"
    "VBKsbwsTGBnp4Lz2jqkOxCnI4Nx2gghTwdXkJG8whHCaDSIo2eKkrFDnx7mb1n59eumqud"
    "NK1WAvlHXHDxEIDj5xPMEz8rEYTYEUPSqglkzVM2KeEfPUjgk5EvN2qxlJBpTsNdMLDh5Z"
    "mPq45DXjaCqbF3EnvYvSVt+jFhZhH3eEZKYHnjL43Oe91ezcdXrt247/0Ptnkp78+EPPeD"
    "A81OVkRBgPdo1aZxl8tJM2LIOPZfDRD/4ZuYSULEIG/qD4JbOME6CFE2BViYpdbOU9W2Tp"
    "HmGpqqV5FAK04/jbGCGBPp6dFm6B4vVr9S+Pi34NvAjal8cBPBrUM6khlRYSlBDVgSabTd"
    "EkG08OIhQjnrmjF4BwixzhFkOYBOE2OcJthnBqhP9SlO+QoMWBfHykDrdwxlzi33n+yyP3"
    "ldDEs8X4yWO/5h4ImtuQcwYcCNrnrw+zIbjFeadjPF9L76Kmvr5ZJ+gq2sYZtZVBU7ZObH"
    "1Mhk+fwSxrv9GpHUu3pI3oWC0vCkJBWHIfIcnIfVxEDwAEN4AS3/Q9ImiKxxgpzGBGwBzo"
    "jRAnBLGUHJpGNlAhpHOJTgcwAkPySRh78gxiFgusdFSIxQKvUeu4WGAsSJUmVpJTSdGqBq"
    "vCA2gecaVryMkuNMo0A0+KYszfNXm2x2+oirjrJinGZNj3iyYQEI19yn1UTwkxfXPWvDvj"
    "K7j2rX5I+w9eYaEoWkJR4DtfX1GJqWnpe1+c5uBUfT74zD8uR3BNuH8oaGNusuRG/Zrzno"
    "VgyH+RuCnrO+WkkEq4BarVAkz6fg28CNrDdLoYAOugX/OOBG0w/TydLfo1550S9ZSvFsNs"
    "OZkMJ0+krJwr1q+5B4I2Xw4GPG9XX/APBe0TN7SfK+edGi0Z2fyDsGQF/YPy+gNxN/BF1V"
    "TzLZOeI6I5KJoyjqVSelYsGepKJsynj8mdb/lMoyC15s0D73emYg94pNjGBRm4UXANZav/"
    "yIBtTI5BG+u32ha4X1n6bUyQgYsF1yl8hDB3f51PJ0fwDchGZ1dVtmr/W9uoZmFIB7z01V"
    "7dWKpmfoTfdwnvHGIVmmk9y/XDmPsjatQORtOH6BQKG3iIFtQzDN0Qt4ppSq8IT3Gh/MT0"
    "/5hgFbJnkowd/o9FMvq+rTOaTp6826MqoWyb7PLgT1CcJVNRlryKsVQG0YRlPRcsB0InvD"
    "lVA4l34hwQJouilBTfNAVt8BG/IiMyoboriFhMtC4LPgoTrANzNPpSF/Zyq9kT9pLc7NaE"
    "/arz0gSvve669v9rnFuQEp6Xel3w2lJ68EOvASTkl24HCqzl2oe1IqsmaNGscc3GLx9rsL"
    "1GA9xz14Otyr0GuFXurhuwjftObQ+cOeee2mQ5Gn2M0ngU/SxkhRR4Y/3Gf/oioad/KTtR"
    "U+Xvzmbt4WteYVXYAuyH8aLnoRAWpG/tFvw1OeDRVUJlWFhgi4bAFiv9epx4z7/0K1vZVu"
    "CGbaGhhgDkqFwVPL5InnczTZ53E5/n3YxirWwldUMCsi9QPXRb3W6aAF23i4/QwWvoNZqn"
    "BVTjrdA8kgCj9mk4X/AzGC89HAvaYsYNnWCrdwSj3+PnEb+At/qHgbNiryE+87MBP1kEbg"
    "icDd7LTR5FHnyYfg01FzovaDw3G30N3Bf+LGgw0PM4436HKROHY0F7nE2fn0Fr0yX4KYEP"
    "gjbiOVia334D7f/xzI/sWLF3JGjLyZfJ9PdJv+YeZIkft9OMtG38SNuOx4/1vSErnl0R65"
    "t49jMmeBL1SdmocG6OE+atZQviBwVZaJfm0K5qil60Cxbjsx+fuLqPbb+MbOKMOzH7Z0q7"
    "FXMJ85r4yWw6GpFvMuPJwT1knCPcZOvOZf6kdnyKBNP3ZP6Jn9kzfOBDlmkt/7QoRTP0zS"
    "ZhSMWYtmGxq96LSQE/khy/dV7glWcmwmwCZiiS6awkSO1YhaQq6F2lKszSSijM0ooXZgkx"
    "ngRgR+WqB3chdXCiJDIB4gjR6oFewM5elgUGBmiMiDsJYLcWXwx9SzIq41u45jE6jspes1"
    "BMGAmwfhMM2QMsGabChCaqN2YUMi+y5eJ49Mu5cJgtF79GrSO4JczK5gulk9Gm53wy9LD2"
    "LR5QvF3LsvPqoYwFL4flxLyxJWim4lljgT5Fb0YepSNAiVPyBrpmJ89xW2AFb5OS8zB33i"
    "Sl6cmujCh5Qukz9ppN2cl9qwn79a3cgclvstyAqWurtZ3lJtuJbXfwg3x3BxPieq1u7QPX"
    "bNwL+1bntvcLMucut4bT1G7wEID3B8xdltRGT1Lb1uGSUW5jgkMekrpq+p7c5z7RxaYNrm"
    "iOWroktaQstZiPvVJewMwaxxifNXGQOP9KsQrlS0gvFsqCxOPuCzDYT4CdcUr40aac7EIa"
    "Tsk3F0n5hZAYYxgwD9PqHR9MS0AXKc1Aji20dDvhi7pRsnbggGyOxM5FV0cUQusEvaoTCQ"
    "h+vZclSzc897b6VERosEzD9YQHgDPTaaXFGTls5sD9YIacuFqmmrLQwUtqJs5p7RNoLCvX"
    "ScNIk/4JCIy2afSSC892QDeBYgupIAW7Bv8I2+vueigru+OSpqGFhCrIuxSShGaDpvxEGB"
    "pHgHZlKolzKpgJ9n+xATPVf6EWKaiv+Ep0QbHzFZwqEmin5tR9q9Vu37Ua7dtet3N31+01"
    "/OJT8UtJVagehk9wVUJIEahlCuDqqyJ+V95JunlELJ+eTtFC7maj1UnV01udhL4OLzJqi1"
    "FbjnWZRethSbbyjp7sKEfLMZoip0B+JEIJg+eI+dGV9Xy9NNuV48L4pew2xzbiwPFE5MBl"
    "JYrKiJupvmp2OU8GH8lOJgR8ABoOBCeAxQ3PCyiuiK+/1Ek3gdQXO9vFLicl9+z6U/fdnr"
    "BvNFZ38LYXGZ5vdv0zSrvhlbNyzsgNuSns1421fLjHLl3VvW16Z1atl3t4pwRbu7tv+LJr"
    "Bd7Z7Ml/A010YQaOfC83UNk8JfjFJGlCQGmeix44ZRebcUpkwRFbN5xjFfbBvex/DpYiDB"
    "btOqwktivxi3ZWCstAoobO8Xk8Gz6kC3Z8uXisEZqph/qYnyyms37NeRe04WS+mC0H9rnD"
    "saDNf+/X5r8LGv/35fB5bNdl8Q8Fbbr4zAMB+y06NqRbDpP3anBLtVBUPN6L9gVoVhdNjB"
    "xipEyLNUK0gqjnXyMtgBtxCS+UbAXX1RVRzStmAGSD3ZetHuz5l6hb7U1VU0xY/eZVhV8M"
    "f2CG8oDH2qmgLnIPC8A+DA2anWKYELwMoz1CvHrI5z/gB9yEGOD4lPiw1DUvS4flVUjRC8"
    "pcM3amYgGLGLq5J7lDiGZotvXqn4Z/2Bv+wTdYwXG4EJ9nwwEPizh6x4LGDRZLbiQOpnPg"
    "CAU+UOL86Ja0EaUtevegpFBuVDJTNJeybn+ZYC7492DKM1Rkxb8EDYTlGP5Z8bchFCGaWU"
    "eucAsUmyv1z9PlbPS1X3PeBe2Zn4F75/PhdNKvBT4I2iM3hDfab4I2nk4Wn+Fn98CRHC74"
    "sSMGj+gY0X5Ip81CQXmqp5/hZDBa2rvQekewtLB3zjsSNNgG9/w8Gg64hxGYnMKf6VCaM4"
    "2Imo4ywBIKAYXFKH7wMvsJBSxM1HTRfNP/EnfSe6aZHy3P5p+s848THwK/S4Qeg7iSTDVz"
    "BVpcWxQ/GvX5AgxUk4U44/++5KGVHDnh29CPyxm3sGeqyAk6BrES1g5+nHGfFoSRN0cIFg"
    "MGbzAMBDyd6dMM2A1wJvI/CNp8+DSxN0m3320tDmEZfOcdTFYTZ6aa2NPUgJsMeLscsXck"
    "aAt+Nh5OOLse8eGYDm3LUIubDNXrYoIUP5s0TVsObsRVHyJi18zTWIqxVTWH107qt8cHK3"
    "RLFHfk+mH4EB++ip+45WgRHFP8k8FBB54cL+2ZhgNjGu8Es5OvR+WXk+EIHM/gZiG4K1kG"
    "tE6aJ6yDf8A6cSoooNO1YhEGDdHSFPcImoY2DzziwS0meM3DG8vSx/fh6mbps6KmVdM6Im"
    "0/lu188Z3HadN1XhUx2Nbj+SJ6SPglRDUmyJCN0GZ2nj7MUdtt9HeFtIALRpwNCUh2khTc"
    "oBDruKzs0PnQjayDygJyQhMM64QST9EhNY45eaknt6mqlx7CzEYpSj0FVxCdCPaD21TVwY"
    "54AfTWTqdz+suldHrcxMgB3bHdUMXRDdlWKdANLDk8HeGh31jFUY65X8Rl4BDFABDBYW9V"
    "9qcvBdYBKMtA/R9WOq+AwTh16bxjZjQDPS3oCR5E4WULo0M0okABYhTHlyY4jISsXuH1LH"
    "DPsmtutXfMbacJ/Lbxcd82arvc3UZ6t9e5iTtDeVEMRUOtAkiXlJHQ3BlTyibcmCfs6rZM"
    "vwZfBW0yHHxxP7tH9QzKyn9p45sirTcq2ZLeoEz1HohCagWArzL09V72LOEw1AvlJyYpOS"
    "pXBbiT4rX8H4tQqDa2g4cfrh1NJ0/e7dFtPSJrIH/uFMNSTaI+HhKqAupn2H53Z+iORbjN"
    "UMQTKVw94FktT5YvwrKEmNZPyRK62D69GfzHcgT70tCdoRKG2dnOa6g+ieM60Zu2ELJtJ2"
    "3ZQkOHPUqzEe7SchKtFowtISi1SOgJT6c54ZviqbRvfjWdYHVKu7qOU5qScW20cG1RRaVe"
    "SRaRq54TUExhvMNDkAFsVpuNoDYbY5EZi8xYZMYiMxb54g4IY5EZi8xY5LxYZNUUgTGo/k"
    "CVbNP1jSJpmAEmKBeBewUEi5pQPRfqvOPLw3Q6Co0vD8PoALIcP/AAfxt8cJPqOPDxIjmS"
    "LCvgp2mvoqGAv20i2aUk5NENnFEF/pnS6oCFTvCjTjlJdBY6uUatUx06oTHfk0VOWOSkTP"
    "2VqsCJu+QpOXwSv+kmeRt1e4XROWMp3gKwgwX/p72hV9Cg9wvC/xnY9ysuE9yjL3CJBWRo"
    "CchQsJkCbaYOWSkmtptCduwYtXBmt3at2LhldHLi0my/Z3r8mrg76+vr9CqYmKYoZlHr/B"
    "/Pw5lTH94+ELQxN1nC4pTOO/hsb+8oPvJ2mV6n9m78nKANppPFDHwW3TK+4c9Zom35h0YZ"
    "YYWHvpzUBSOsrlHraQiri5auo03POReqylijisFKX0W16kCaUIjqQuV6KMW2KvV6ygovac"
    "GeID14IsBZIwFlhToy9RDX7IlHForhwcF/fdjo8vcFMCNTceJxgZvU/DjMeVhBYXtPoPOy"
    "5TvFUPW1aFOjjOGmh+EO6SUGPZ6kjcpdNcvtgqFoiN57FEJX6qoBdCImW1Xbo0IF86202W"
    "B3oYvKZtp/jjb43A3o2q27W3/LOfghaZO5+ZgbjeKsNgynZEM2LMlwjUQLpPfMe7x5slTv"
    "K8r/xs++PnJf+zXvSNB+5/kv9in3wDnDTx7Fz9PR0L8SOJGFAM5/kzby3dlKQePTlIXOOH"
    "Y8+uVkWxnHfo1aZxw7Yy5pwzYX5pIKtmeuWHDtiZmW7Anff0PE9ZiubOFED6NzaKFzgDsH"
    "BnJLkbaHfhBXQfL6KEwTbIUUySo1G8SmCABrZsL/IMpwJ8B9q2rAzZHW4pu+NxDueTLhEZ"
    "c+H+nR6hRlhuZHedhdE5js673hrzwhwRclfz6E2w36EYZu+k7R1snrW4/0Ykwb50O6ST/Q"
    "jK3Ao1xOv5WxFdeo9fKxFTSsCyx2HWvSskwcr0G8gcxJrAYNOsif08ihrOVSk35Iqo3bsx"
    "2ePlLnEnP/zfHCl+L+ICo6ofBzZKQcUtbsuLEJB3SWjkINf2EoOwU1OacLqx6kz1ihbjoZ"
    "EFeogzL9GnwVtEduOPrar9lvTjh15EZRR5mCp/nXqjs8KYRGU0iwgjZTeW2kuGkMHMYsKg"
    "6IMQVTreC/FOU7zDsRt5L5nZRTiAmfj0woAWvjzDvAorHUDfoBwuWYhOWuebW7DP7Xq24Q"
    "1S4MylQvSyf/ZbAsC4plQV0Q/XIyTIxXvEatp+EV2frNorOg2ALD3BcYXiYLys9n4gxLff"
    "EXIGJ5xdidN8cZRRjvlFyhAqjEb3VTMU03ar021B+Kv5v3nzGaEfRHa28yZpEeZjGsMQIT"
    "OCZI86KNrKZwt5vGFO528aYwvBbJFnGfRQcpJOLHKd1YIzSjX/9t+MhP+zX7TdAWM24yH8"
    "yGz4t+7XAsaPPleMzNvvZr7kEWljf/JTJ2DyfdoyckVEEXsYjnYgsM+YRnApeaFhCqHtCF"
    "bP5id05T/ReqgKL6iuU6Q2KZeE7aoHaYzvtWq92+azXat71u5+6u22v4vGf8UhIL+jB8gh"
    "xoSBFxUtQ1gTKO+wfpM4bynvnJ43DyRBrNc8X6NfdA0J5n0wE/nzsn/WNYK2/8POIXTpk8"
    "91DQPnHDETzlvNMxG4Cvczf8Eg1F1g0ikwkpXL1Bq5DZwY6ZZqKSwpKs+Cg9zBEy2ppJx0"
    "E5pmGaNcwCAfhRtJyUMAsEXKPW0wQCXGKQMBIQlmKhgORQQIB8zSUWYK+ttZuselQg3M/o"
    "DAs8SBuoNE6W9b2WIjiAuv8mXYhg5YiKkiPLVkdfTwzgh7RRQe829C16dkYDH5a66jptDh"
    "TEeW4RsauG0NItaeOWVUOwY1hWMiZXmQzMVrNz1+m1bzs+HemfSWIh44zjG7yJHNmoGAM2"
    "CuzeVLIAGxVjwMYTh7egbWiVkKOLlGUQs4XeVffIGQ9zjVpPxcNY+zXw80h5mJBUjjsW02"
    "uXEmxSYheCIgM0IMLQTCa1nK6XA6k1d1qq2A7PN1EqK/SopthCA3bFPCnDBWiv4hgHnl6q"
    "ucKFIWmmZJNTqfnCmMwNGWdoHeTPUazApSjhNwWMUZZUTA2h6JbXIpwfw1JsiowYHCdkC5"
    "ciSRgYuZ8+iU8zbrLo1wIfBM35wD3+upz7l5xPgvZ5Onrs1+CroM34Ec/N+X7NPRC0pZNr"
    "tnTSzGb8p+XkEV6G74I2/Y2fQfO6X/OO6ulchYKTzKStN7yl5DwOAlXajSI3rkN6sRRD9I"
    "khEmDjkgxhLMJvLoRE4HpCDFckEXrmlenUAVp8OjxjQvHol5MTS8OEuj4EoYkalmK5Sck0"
    "TsBPy4towCS4lBPto5xDuLvRSTuAqcgaK6YJbjvON8RuvklHNMhATtw6gudgGKw3OPLBL/"
    "KWMTNigQZiYaWvEZWQFspPjInp3V+FRTZJky//xyI073oGz4cx98cvobl3NJ08ebcHDKTB"
    "aPrA7KJrXJDhTClZ1ByWZMtuaNaypluqnLS8+jiJGGmC4iEVGEd/XwLIeJvrcw8FDQyIky"
    "d7jalzIGjc8/Ns+hs85R1BkvBXfuCKOkdAkpsMeHstqneEW7M6mYrzz9Pf+zX3gA5C0VUd"
    "sJdQVYOI1O+3QbP+54vlI+/QyPaBoI3B63TWrznvLqXscsng01fQQ8bgo/2eRWf5VxdmMZ"
    "T8YygmXCdKWpksJMQQjUSlbEeJNBEmKMRIlGQS5eCK5sWhQCd8Ybdadf4k1NFSpMU4j3oO"
    "WC9NJXVVPTrHhRTL5wLDYgps3Zkpz448c5qsONDhKZ1eEjA4pBzjACPDT2oK0Hmgz7shyk"
    "Yyfe7RzjO6qX0LZigir3sJdrGLjEukhUuMqiaGfjL7gRBnFAjNFAjjM7FqrnCclxWjzt+L"
    "ZstJ2HIS6tBky0nYcpISYXx8OUl8FssN4qrzPiUo+P9Z36hr6f24uxy68Sadr/zmyLAaPt"
    "fjzboqF71iMXH/Bg19VC7vIjQ0bCmMghpRgoa0yPtJ9d1pG1rD4cxumnBmFx/O7LIsa+Z9"
    "91m9ieppHUG12b8+5n5d2L4KxYaS7KtoECmNfeWGZM6+Mbu9dxIML7g/wIlVBtdA+7EHN0"
    "rBtluiy0wzlN1GkoGysqb3IMVz5H9otddIuDR9p8okhpwvUEFLrpAlc2vFklClLvGJ+AeJ"
    "SmB87lx88DNVwx7ixSapJRWVraAtVV7bCZWP76urdYKqWzmpmk56tWqabp+g6TbTNPWa3g"
    "PckVX651tps8FWSAjKVak+Qrt1d+uXRoAfkqoizMfcaMT2UQvuo5Z93Uo9gwmZ/3oUQ/mn"
    "ImfjhSKibNyjedxzlCVmqWISEaR4tVFGx6ydyjFrJzhmbUQtEzjYbbLR7GFR9mDR/GA5ys"
    "rwYMUE2YNF9mCtEPUH0pkckSYoBt5fPzs7rJ+dFb+GsoDdWlnQsWLhJxZ0vEat44KOLNG7"
    "0ECKH2XMtgg9j0XT1QSWZXsXuWCaJSMXm4wcSj44b0I9pcNB2jW8JOulWcp31VK+Q/vqJq"
    "UkRTfgTZOS5O5me/aUJMMy/cQjQ5F1Y23/Gp9eV7S1yRY+U5WDVMLIyXzwmX9cevELkkpQ"
    "nmC/5h8K2nAiPs+mT2BkmPdrgQ9pq3rRG1k5PJEx9Sa7viHBCnq+5fV04wSHN6YSqjggxh"
    "RMtYIt1doQLUXxBSqRXXeGDEaWI1o0wqxU8/nSQx3DW/TShfC7JienGyU0kyn7iDKt5Jh8"
    "BNwBMFIAd0/UfygGnDGzYp7cEoMd0c8z5g2FRFl6A832z6uuv24U0dxJsiKSLstFCucyq1"
    "x0bUzEc+x207iO3S7ed4TX/oOCfasolrg3EOs7joIeFK3CRH4+0MEXvyiGAndTdafhjP0e"
    "3xBTSCqFSLK1lzaiTYhkmmqQDbAJh+YJx1UZLGl7gsaD4kzfNOsbFanIQoaj2injggKA58"
    "wmvd0DQQNX4Gf7TdA+DUe8+MRP+Bln3xb+DK5zQ5sMd97poMJDusk4lOPaYE93OZ7urAM6"
    "ugWmdZq1zpJ98UNtOdM+WbLvNWqdJfteMtn3UvtNZUjLoRLShMRUltF30Yy+FFvRTDVloY"
    "MX0hRhwo1oqOzrBexDk2va5ES3UmwwHbv5hih9Esw31hk2mGa5kLTkQp41S4HSkfhsaQrM"
    "Q8OqoqS2OvPQrlHraTw0b0Il3Ws1KMXcidPK6sa0kZ/FG12iUkZ1pNjiMtgbz2nxWtZGgc"
    "bp0FK2aYze+P2p7V5PVFSB7DmWDx2+ki0KoscQhtp3oIvhni4UGmqAZvO4Pufn8+F00q+5"
    "B/H1PXQEMAPP5k7fqHLmyjPIhuhW0WL5yE8Wolt9BsalQycEjRssltxIfFzOuIWtzMiJLC"
    "pspysclFA3KJYErzrQ4bODsYnBKNEq1YBsNTt3nV77tuMnBftnkjKD40nBO+ldBP8N4V2k"
    "ezqC8lQ/FJ+ny9noa7/mvAvaMz8T/bEs8EHQxtPJ4jO81T0QtNFy/CzOl+N+zTuiY4yD4E"
    "NoCR6MoAh7IBAPhLTV96jdDrGIHgQYngg8GW2Fh7qcBEYa2krW33SDNBwaEmIhZrxBS0oL"
    "RQQZtDFoGd1W8CbCB9oihnD24lIH6qbq4fzYMxzi0wbcfMA98nXEEJwD3AO7oaojHJp8ck"
    "2YYPRxOeljEuo4I21cAGMcrDB1GAIC48dW14A7+meMWT52M2OaaWCaY7qJwY/frRglm/eO"
    "xXSM9ijQEXsWl7CW1+OM+7Qg7LKOUL9mvwnaYDSd27W37Hc6mCxvtJcJyZeY3Pk4mEZBXT"
    "hvAsbSLWmTgUKPyTFo0dASM4ZRMQZsjDTc6GY2zjAoyFac0ZPixFacMWIYNsHyGaum9TT5"
    "jCwckDtnzRbxsRVnVBF2aVacMX6aGn66AOrU3utD2a4U4zh1Gr33Jh11au+1sbXlCuFOA3"
    "t5mM7mGk5xfv8DW4tGKTF6sV2BKB1QTjQvmHeGBbikdnoa78wd5kgTIUJS7FE6kgrhTiWn"
    "Gz5Xsv1TuHtRbPqkM3pIzZ1C7JyD8W1PgtoeWlSIoLDrA7EAMF12jquvGPLJ1dIjolVKV8"
    "6jPjppyeDqVgbuponvdvHx3S7bS5qZk4zsr6DWGdnPyP7yQprglTE2Onc2mu3HS031viI8"
    "XkPSHAx4zTLeUzi/KIGblH6wLyuCc4aasspcXdjLvUYHvDYkuSbsV6t2D3y4k7q1D9wtOG"
    "w0Vnfc7f0vH2vBO8GN8ksPnFq3GzK8/w6eupeBwKqldOC9rSa80GzKH0xY2A902V/g6btW"
    "A94D71w3buWP9UivoOIHIQkBybDUF4jlDUyqdFpg0Q5qWQBfRTHYE1JlDyJVcv1zSzo0d4"
    "r0XTGItw6KytFcBiEjIVDIHpf2dlekYIeEGNIp92tVfiJMW3ydTu/+SuCb5FkXUacz+34p"
    "ue+SUiZV0E1yxLmtrJujsC1RyqJhzyQmpF0iYox4SSZego5HLtwA+Aec22bVaYJIV0PXBL"
    "gMT/C8X21U+bO+UdcSnhxA3HWTxAjs7PvFN0cgNQmwku+70J9ugldJfgGv67t2x3Gkax/A"
    "p9bq3v3k3QYc7k6Nex7e1NaKrMI1hmaNu+/ajrkkN+3bOw3owjekhu1p33WgT95zmoU++a"
    "rT7fkXJO8UvHnd7d2juAFqfyeSMnC1IHpLhW3dMsqAVsogqq640YKGPipX/IpxSqrdIBaM"
    "nzVFgLZZ6QyOKksTwKNfzoAxLk0gZhFSYKbM3zU5nalyuJPAXBFNIJXaZll3nYk6QPI7H+"
    "R7uWEf38NT7TWY4iWlDU6tb7tOKGAtw7m/0XTCCfAYNiW3mj1oRMhd+RZO923Zn+7lbqdj"
    "N9yETcrNlfMtzhXJNyHgT/oFZbdQ/VtP2FDoXZGIk+w8mXwo9ouWajo5ty4hfgEehWwcWV"
    "CwgsN8SYb1VASKN+5hirokP0cx4SrFrLI+UpTMmpxlKdoakjGPykb9oSSE/3G3Js6bki8E"
    "CQ0olTbiT5QGH8t2P1R0WoNbJX/tn3d2o0imIoL+qG6cS4esoYD9GblyEI/e8y9lB7wqdf"
    "MubvRXwhx7vM+BdJUzehyXnX5C/sZtJ4W7cdvBehvwUvKc9B38TTTQx2uBebI0O3r10fRJ"
    "5Eb8bNGv+YeC9sgNR19hTfsxN/var4U+Rm29NIrKvziY/CZpmjNmZNFNQJxq9cxH3OBLv2"
    "a/AbUM54Pp7BEoxDnIoopmOhc9wUOPqsIdjt9FQ/mhoquaYmd0pGyVZvXcMlG2immCmTeO"
    "7a/z6QSXF+GLRK1iVbZq/1vbqGYZoU3ADYKRHL2PBuojNi5sABG9L1tJyGd+8jicPBGy0Z"
    "4Y3PzEPhC0uXdmHjizsD+CeeITmBhg2UjnXdCWkwGYP7jhpF/zDwVtwIHjkX2jf0jHLOKa"
    "dDHNJvubBynmbFLtbEKfYbuzEI9usp8ZlKtMIcY8lkMGnR3ChyYiytJcaH5wTOBqwxz7DF"
    "xcSJJpmWYtK4aBWn+DzwH1BaqwvPncOaA7Q/+hrhVDdM1yZAoZnsLBiFdBE8WQOgjkXa8/"
    "K/Jh8eoh326lQL7dwu/W2Yqn8zt9dW9gmJpEx9UTqx7S3VSJEt2ERIkuIqMfLohT4Q9DGL"
    "x4liAidn6mIJBTtdqrG0vVzI/w+y6RS1UIfwAuAbThrxSdGgYk6kEKn6Qkyp6Mc2tDWauW"
    "eIIjg5Jndi7Ndu5W0vbSRjQUf5UwCRkQl2aUQGhw+6Eqf2XK24iIsoeI5ofIUZboZZSTmH"
    "MI0eqZdAWEOFni65UkvrJKSYVWSvLnmdU7Ia5xyRPApWz4ygfbUL4SIbooWYYvK0l1uZJU"
    "4ey701H+h7J7hM2N9Ne0UNPZi48ijXqWUwAeGGBzgHtpKqnLgJUU5/iMFEIZ/IzaZDkaXW"
    "qJ7yG1F+6DDP6wmSILOHzrTcosYNOVsgWKzAFmy1VpWa5awkSsHPbmnS0nEzsFyz0QtGdu"
    "ae/W67wL2mA6fh7xCzvByjsUNOhZDn+DJ72jeirdFe3XbnVNdWv4KRoEF/EYPej6RpE0DC"
    "OHbCCi1BVooSit+mfO++Q8TKejkBf7MIzGnZfjB372oWlrA9ykOrMCoq65bqkvqizZYZ+M"
    "asC2wTRBqol30dyA+TeLAgKiZ8Tdm2nKDvtaNWXdyNTzQ8KsyxNgDww19UdGajMqy4IGNA"
    "cNoFcI/cFsiTdo6YJCB5dbxZZ/2o28kUxT9KohheHmDEN6x7DIIbEIzmfKAIFuCkALVps0"
    "Px68vY+q9mJIAMO9bO0N5aPrQ3o+4Mf/2kjb1Vr670s4NF5g9Nuf0UwDWNNa3KraHpXykR"
    "x1jsqeL+Z82yxB1Fn5qVpZkQ2Lng/YZrNVAmQ34F+Lr2CYUVyQiBMm0C2cEecyoAzGuzfR"
    "Lu6asRujWzgfynflgRnMISeBHJY/I8R3JYBY3ugmsMYzGBshuctYGxfPN4VWesxuWBmK9F"
    "3cqFt/oiIegzFNnK/vlmGqc+JVOaCd2NAZLbcSYC6tATTiSjLVzDx+pIlzkvl2HYzFdMGN"
    "SCn9Z34mPsx47gtcW+0eenU27Aa9KhuH1i9O1BuK44X8JWV/NHBtMHMwNBJtvWVdREs3Im"
    "IXXbpRQse9oMUexEVQLlP7pODHIrfCJyUuL1MWiFmmMR7q6mYas514q6Z1REyG8p14L1pM"
    "MMcMXZJsu+PZvFNNWejg5Ty5vDToIJdM3vzSGGN5u4j8RVRuLz5xMZQfe466pYe+BUOo3s"
    "JhNwfuT6eG6X6taOFbyAqOsmTHApMdg2qLT84YvjogU/yeHLSkRSA25VB+gJ7t/PcYfOlY"
    "pnALVBcJ5RYLfvIIK+v1a4djWHdvzM84WHQPvtPBKckArlfdQGT7pyzcGpCnWimT6WzMjU"
    "R+soAVdIOfBG0EOqx35XAsaJPp4f7DOUfyj+Hi0Az4IGg8Nxt9dS8cjn0Jl20MfhI0+02c"
    "/sbPxNFwDCWjZzxSMn4n+nyWbtVO063a+G7VjnWr8mWGZ+5SnkrB8/2ZH3wRZ/zfl8OZnf"
    "sd+ixo3GAxnE4CN0ROCBqwnaYjO0XcO6JjlPjnfg3sMvE0rcYaYcqlQrlsM9wsRg7lPEOc"
    "XmKb4VZdw07A+6QMhVMjgpRpt6DkhBzSEhjQOKB17VWHXxUDN3EJSECKrf0gWPvhJiy6BR"
    "5Rpbnx6wFQstUrJJT/coAIbspPxJyML/qLlq4C7klzcREVgO080kw9Py5ZBfyL7vch1Ah7"
    "PUq2Cpifu88HypcCO8TEFY477s0jG6JYI/UJv/h9OoMMnHMgaM8zXuSen2dT2ykPfhK06X"
    "IxnDyJ3OMYbp4S/OSRdp+5yaO9h0roI5BcfOZnQAS+0eHgB1S1VbY6yWOHEKVYx3Q/dT8y"
    "FuUMiTIPnGYPnCVu4Qe5cqbwsMSta9R6+RK36B3EiQqDunNdhsKgUUlWuDJKOtjZRYS4hq"
    "VYh2XVQC9YDTSQIHcivnOnpaoDHH56U5X/9IfRHFC+ivKf0XmHqvKfj05FrAfd4n8qsu3H"
    "Y/NnsffeJOXRujW3xJVuiYond4582kMaScB1svNoD6Nw9Ar8kZZkfo9eY0m2tCTZ+l0IOQ"
    "KlzBSNtHHGBcnccjElBNyW6dfgq6At55A6hK9ZmMP8t5IvXxpffjttDyfi82z6BCbKeb8W"
    "+IAr7xrde9vZWvuwyTY16V7ym7Leb7IlfEVkGRtJD0ER56XWcKHtHhHhScykCEixTAryCq"
    "aaKn+3T5GhjpBm6BOg78WGV/oaYTjgA1xRORbdyhTdgr8/hnriJpquBNs584SdM+H2315W"
    "BEmnjwmyXk/e618kdbM3lMQ0CjT8cckq4B+2Wztp7NYO3m7txOxWWMNmu0MMM9h824DEGc"
    "sbFQVvzjVGdoYOxxai+kZBGTZwZx+4KVpxUx5NlM79elE11XzLpOaIKNMzzXpmST/4Sauc"
    "6R8s6ecatZ4m6ceLICHTKB7UV/zyurDg+ezR4hd93bda7fZdq9G+7XU7d3fdXsO3TeOXko"
    "zUh+ETtFNDukUUx7tk3lV5plGC1CAnYJYl7SouybANYwvs9VcF3VuThouQWIUWiJ5hrEjI"
    "zwrG/0/MbTlkSyxAg1VPJIrMXqEclwE3H3CPfB3R7fPDGYK8sNuseEJR6ME/jvOFMg5LCi"
    "5pwmFgessB4itIh4vbA5Smwx0G7cRMuNDYni4JDg6TlO2BnWRopLUwXG2flqxWCfvipoZP"
    "X0MH/vGRIEyon6pKWBkDQM1Gumy0pHS0WAwo+MsIYI6IVS/a1k4FdjsB7HYcbNvgs0FCQn"
    "08/y/UAM1dvD6bjngRpmCOOVi0rV+LnLCLt/Gz3+wP4pifz7kn3q7jFj1Zz6S9vMsvulbk"
    "acoLNXHGDM7B9PN0tqgTqtCRghmZ8F3QuNFyPBn2a857FrUUl3p5kmJijVD9ZA1m8HGCr4"
    "I2tSviwtcs6sg/u1k2AGzKzx0MaRPOKAjR6s0qhUzhOujT4ik5yMgGWISUnqBJPFbmpPv5"
    "+4aTWskY8eo9cN00z1sX/7h1Y09bclosHvIqpsVGZ/dUoxu8LWGGR1nNtt2Uta9jxKuHf3"
    "F9/YdkqBABotQ2pDDLccue43YAdLPPqgpPkunhhFxDWDkPuBLIrSwT9oOOyGXbD7o82MOc"
    "79jGzzYGe81SN2gjNQE5X+rEbV/KgyBi1xcbCXW7VdYq+IcbhAWSuCYKJc4WRREsilJNUZ"
    "It9QfpYrSQ3BkR9wIGpQX8da/C5h0bLhP0mBaYEjIqwTOkUXExvBWe0ET1LPH8C/068Llu"
    "+1o1IQqouOTxBwHRBpsBCJ4FlpuOfwjKmaXMctOvUetpctOdEZMsgTcow1J3I0yest1twH"
    "8mhDQixlDFoAombkuWtrus8EbkGc4YnDOtl0BLM4wT08s90OJAZ017HjtU6MJtuOLZo5GR"
    "E5M6mjiY5AD9g9vUtYAdGUdTpEVHBoccML+K7HP0mJoCb9tIy29QeYLNVRzroF2LQRifgh"
    "4N5iICJw+u4KcvMwXoFJ0CdOoSFtp8Jxz4/zlDzn6g0+Iz9sM9+3i+vt1LKEvWZ+VlTzaC"
    "8fn5IcUTcsIo2XxSLy+7cOIsXPApCa/hFujOdi1BEjKjhPHQl5McxFHCMVf1oqvu7MnZ82"
    "S53W6jylKagvTJcunnedG3v6VDI+km/7qwl3uNJni9le5r4O3uriPsV71W9yP4tG52ZfDa"
    "bYDX1f3qBV7vdOBt93IDysjwQluGp1YNqQdeW/dQvqV0PviN3ffAa6OxuhP2kiyD4/Vtbw"
    "0baUnwckPuguPGy90vN+CkpLRhy60mbOz+Tg582Qq8rqQ7+GXr7m0P3rvuBa+73/wxOhpV"
    "9k+m2U0AvWcAM9xoMdz8Z5c4nzYqSLP9QE0qbRb7OH+7mCqQC9kGnG2uENtcYb4cDHj+Ee"
    "6b4B9GN1egw5BWtd0exQ3hM5sPEidlNNP2oJw7pRkM6IjFeglla937GegngM6KvFNZ5B0/"
    "H1eyyHvU8Eln+SSZPowfuVp+hJXkPnHAo0nJiAy5uJZZSe7r0DPbm7uAvbnBnzEzVYlFiL"
    "JMMpZrWoH8vFBsouIpNeTZeWw7dCKA8WlhyNKvwVE1B4yvoDopYh6isTwpYlBJGR3NHBJN"
    "HQaV5BcZxgmbXWG/kuXOBy971A4Y9np2WFD+5RDke+nC2OGqC2OAXfnWvR6K7kHRZhOGD+"
    "VeBxFqhOFHaX0Lv7fZbtotNGpA2ZaiWTVImdhRwC6MEjbue6i4Zkl+NSJQCfcsP2Q2213g"
    "T5ZdRmmQklV/LTAkyUq/nrH0qztOkbD9AREWZzmB72f0M77jV5d+Ziu2q6Z1BE+J2E0s0x"
    "JYtvKVhPVhSwPJd/tJsyLwoj4ycmEs3kvGraM97id7xQiJPeWVDNNf5btGp18Le6Cukxn0"
    "JFedrv3WUuyUWtflbMt+lqvca8DW5FXnJuQ3Ql9TlgNubEBGWr/Yjfo/pPbBuR1+n9Kwv1"
    "ay83XlJrhDeln1nAxa+yd0JNfrRTnU1fpzKf3um1owT5j54hcf9G+YL858cZqQLsYXB2C8"
    "6gamfPfxROGg/BlThfnFgHDEqP/O819GX8U5txjOP3EDZycWxElBG/HcbDKcPEXuRZ4WtP"
    "ngM/+4HPHwy4dwC4rICUHj5vPh02TMTxb+PbFTggb+Ur/m/a+L7/FCWtL9pFLudI9wRdVy"
    "z1RJPL8K4tkevMM8vtqrG0vVzI/w+y4xfzOCjFElofsYQca0zgiyy/hKlGRHVgZRRjmenX"
    "KkILmspPimKTl2UUI3Wh0Lz+Ui6mgdp3GdrUgP1bxS5TqFSEzgmcPaBHIzznE6SUU1Xfub"
    "/vICeUj5dg0LFMgvvZoLvL8zNJJOLfCbMNymc0/9xn+Ookzmt9AFttU0dVtNs709zlxKn2"
    "1oRYf/f9LGHmxLj4zFKk7bzINt43Ha2MM4L3zHLyf7wTiva9R6Os7LMc6RM1uSfR0RPG5o"
    "l0HPZ7S1KSHIaFNBQQzZwQPNZynmg25BZqDqiwQjD/nxZYJsEWZFiDJuv1atkf6K5cfCN9"
    "wk0WISvFXc6K/FFz//5vlcdne68V0wB+FgtU2YXwd+hW6Ie1MxoldZah0tqXWSTJr4dZCo"
    "YPJJM1XuSTMh9aQZzzyJPDOE9IYnVkG0809mDI1HaYeRkBCLhkYy05QXYFyQMKQHCcaMZm"
    "dGpRfLmTfTwu4LMNSzo64iwvz4Edq5u3qMc6ebYlzudLHjMrzEOM/TuzjlbFec5DxY/IRT"
    "cEyQTcOJlEvYtTqRDLiCakGx/kVVrSBOMVT5rY6iAZwrN4n+/+EeajY+u5a8kVazc9fptW"
    "87PoXtn0liro9nhPxQDJPQMQ+IVNBXbHXTGCXgLvyikG7MLIEPFQHC7u0VRLcQ3oMVnjmr"
    "HxMzF845mf3n/wCIcIRz"
)
