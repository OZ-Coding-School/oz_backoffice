import { expect, test } from "@playwright/test";

const ADMIN = {
  id: "u0",
  email: "boss@nextrunners.co.kr",
  name: "김관리",
  account_type: "STAFF",
  phone_number: null,
  approval_status: "APPROVED",
  approved_at: "2026-11-01T01:00:00Z",
  is_super_admin: true,
};
const ACCESS = {
  is_super_admin: true,
  position: null,
  permissions: [],
  cohorts: [
    {
      id: "c8",
      bootcamp_id: "b1",
      bootcamp_name: "프로덕트 디자인",
      cohort_number: 8,
      start_date: "2026-11-01",
      end_date: "2027-04-30",
      status: "ONGOING",
    },
  ],
};
const BREAK_ID = "0193d5c0-0000-7000-8000-0000000000b1";

const MONTH = {
  student: {
    student_id: "s1",
    name: "김하늘",
    status: "ENROLLED",
    zep_nickname: "pd_08_김하늘",
    zep_nickname_source: "auto",
    zep_nickname_changed_at: null,
    duplicate_name: false,
    discord_user_id: null,
    paused_from: null,
    paused_until: null,
    pause_reason: null,
    hrd_trainee_id: "TR001",
    monitored: true,
    excluded_reason: null,
    month_break_warnings: 1,
  },
  month: "2026-12",
  today: "2026-12-18",
  days: Array.from({ length: 31 }, (_, i) => ({
    date: `2026-12-${String(i + 1).padStart(2, "0")}`,
    class_day: true,
    no_class_reason: null,
    holiday_name: null,
    hrd: null,
    pending_warnings: i === 17 ? 1 : 0,
    note_count: 0,
  })),
  summary: {
    class_days: 23,
    class_days_elapsed: 14,
    hrd: [],
    pending_total: 1,
    pending_today: 1,
    break_warnings: 1,
    break_average_minutes: 30,
    break_max_minutes: 40,
    break_limit_minutes: 80,
  },
  viewer: { can_check: true },
};

const DAY = {
  date: "2026-12-18",
  class_day: true,
  no_class_reason: null,
  holiday_name: null,
  schedule: {
    start: "10:00",
    entry_deadline: "10:10",
    qr_check: "10:05",
    zep_check: "10:11",
    late_entry_from: "10:11",
    lunch_start: "11:50",
    lunch_end: "12:50",
    end: "18:50",
    normal_checkout_from: "18:40",
    end_summary: "18:51",
  },
  hrd: { status_code: "01", status_name: "출석", entry_time: "09:56", exit_time: null },
  hrd_fetched_at: "2026-12-18T05:30:00Z",
  zep_entered_at: "2026-12-18T00:58:00Z",
  ready_at: "2026-12-18T01:02:00Z",
  break_minutes: 18,
  break_limit_minutes: 80,
  break_count: 1,
  segments: [
    { kind: "ZEP_ONLINE", start: "2026-12-18T00:58:00Z", end: null },
    { kind: "CAMERA_ON", start: "2026-12-18T01:02:00Z", end: "2026-12-18T05:20:00Z" },
    { kind: "CAMERA_OFF", start: "2026-12-18T05:20:00Z", end: "2026-12-18T05:38:00Z" },
  ],
  breaks: [
    {
      id: BREAK_ID,
      kind: "CAMERA_OFF",
      started_at: "2026-12-18T05:20:00Z",
      ended_at: "2026-12-18T05:38:00Z",
      minutes: 18,
      end_reason: "RETURNED",
      returned_by: "CAMERA_ON",
      overflow_minutes: 0,
      over_minutes: 8,
      warning_decision: "PENDING",
      warning_reason: null,
      decided_by_name: null,
      decided_at: null,
      overflow_started_at: null,
      monthly_warning_count: null,
      dm_sent_at: "2026-12-18T05:31:00Z",
      histories: [],
    },
  ],
  notes: [],
};

test("출결 > 수강생 출결 상세: 휴식 기록에서 1회 초과 휴식의 경고를 결정한다 (FR-2b)", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  let decided: unknown = null;
  await page.route("**/api/v1/auth/refresh", (route) =>
    route.fulfill({ json: { access_token: "t", expires_at: new Date(Date.now() + 900_000).toISOString() } }),
  );
  await page.route("**/api/v1/me", (route) => route.fulfill({ json: ADMIN }));
  await page.route("**/api/v1/me/staff-access", (route) => route.fulfill({ json: ACCESS }));
  await page.route("**/api/v1/admin/cohorts/c8/attendance/students/s1?**", (route) => route.fulfill({ json: MONTH }));
  await page.route("**/api/v1/admin/cohorts/c8/attendance/students/s1/days/2026-12-18", (route) =>
    route.fulfill({ json: DAY }),
  );
  await page.route("**/api/v1/admin/cohorts/c8/attendance/histories?**", (route) =>
    route.fulfill({
      json: { items: [], next_cursor: null },
    }),
  );
  await page.route("**/api/v1/admin/cohorts/c8/students/s1", (route) =>
    route.fulfill({ status: 403, json: { error: { code: "forbidden", message: "권한이 없어요" } } }),
  );
  await page.route(`**/api/v1/admin/cohorts/c8/attendance/breaks/${BREAK_ID}/warning`, (route) => {
    decided = route.request().postDataJSON();
    return route.fulfill({
      json: {
        break_id: BREAK_ID,
        decision: "WARNED",
        reason: "1회 휴식 제한 초과",
        decided_at: "2026-12-18T05:40:00Z",
        monthly_warnings: 2,
        outing_target: true,
      },
    });
  });

  await page.goto("/admin/attendance/students/s1?cohort=c8&date=2026-12-18&tab=breaks");
  const day = page.getByRole("region", { name: "고른 날" });
  await expect(day.getByText("1회 휴식 제한 초과 · 경고 결정 대기")).toBeVisible();

  await day.getByRole("button", { name: /휴식 경고 결정 열기/ }).click();
  const panel = page.getByRole("dialog");
  await expect(panel).toContainText("경고 처리하면 2회 → 외출 처리 대상");
  await panel.getByRole("radio", { name: /경고 처리/ }).click();
  await panel.getByRole("button", { name: "결정" }).click();
  await expect(page.getByText("경고 처리했어요 · 이번 달 2회 · 외출 처리 대상")).toBeVisible();
  expect(decided).toEqual({ decision: "WARNED" });
});

const DAILY_HISTORY = {
  id: "h-daily",
  student_id: "s1",
  student_name: "이도윤",
  attend_date: "2026-12-18",
  type: "DAILY_BREAK_OVER",
  occurred_at: "2026-12-18T07:42:00Z",
  message_text: null,
  warning_order: null,
  check: null,
  interval: null,
  deliveries: [
    {
      kind: "HISTORY_ALERT",
      notice: "DAILY_BREAK_OVER",
      status: "SENT",
      sent_at: "2026-12-18T07:42:10Z",
      slack: {
        text: "1일 휴식 제한 초과 알림",
        blocks: [{ type: "section", text: { type: "mrkdwn", text: "*1일 휴식 제한 초과 알림*  <@U1>" } }],
        color: "#f59e0b",
        mention_names: { U1: "김조교" },
      },
      dm_content: null,
    },
    {
      kind: "STUDENT_DM",
      notice: "DAILY_BREAK_OVER",
      status: "SENT",
      sent_at: "2026-12-18T07:42:12Z",
      slack: null,
      dm_content: "**[1일 휴식 제한 초과 안내]**\n이도윤 님, 오늘 휴식 시간을 모두 썼어요.",
    },
  ],
};

test("출결 > 수강생 출결 상세: 히스토리 행을 누르면 보낸 알림을 메시지 모양으로 본다 (FR-3)", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.route("**/api/v1/auth/refresh", (route) =>
    route.fulfill({ json: { access_token: "t", expires_at: new Date(Date.now() + 900_000).toISOString() } }),
  );
  await page.route("**/api/v1/me", (route) => route.fulfill({ json: ADMIN }));
  await page.route("**/api/v1/me/staff-access", (route) => route.fulfill({ json: ACCESS }));
  await page.route("**/api/v1/admin/cohorts/c8/attendance/students/s1?**", (route) => route.fulfill({ json: MONTH }));
  await page.route("**/api/v1/admin/cohorts/c8/attendance/students/s1/days/2026-12-18", (route) =>
    route.fulfill({ json: DAY }),
  );
  await page.route("**/api/v1/admin/cohorts/c8/attendance/histories?**", (route) =>
    route.fulfill({ json: { items: [DAILY_HISTORY], next_cursor: null } }),
  );
  await page.route("**/api/v1/admin/cohorts/c8/attendance/histories/h-daily", (route) =>
    route.fulfill({ json: DAILY_HISTORY }),
  );
  await page.route("**/api/v1/admin/cohorts/c8/students/s1", (route) =>
    route.fulfill({ status: 403, json: { error: { code: "forbidden", message: "권한이 없어요" } } }),
  );

  await page.goto("/admin/attendance/students/s1?cohort=c8&date=2026-12-18");
  const day = page.getByRole("region", { name: "고른 날" });
  await expect(day.getByText("Slack 전송 완료")).toBeVisible();
  await day.getByRole("button", { name: "1일 휴식 제한 초과 16:42 열기" }).click();
  const panel = page.getByRole("dialog");
  await expect(panel.getByRole("article", { name: "Slack 1일 휴식 초과" })).toContainText("@김조교");
  await expect(panel.getByRole("article", { name: "DM 1일 휴식 초과" })).toContainText("[1일 휴식 제한 초과 안내]");
});
