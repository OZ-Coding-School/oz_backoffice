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
const NOTES = {
  month_break_warnings: 0,
  pending_checks: 0,
  outing_target: false,
  absence_target: false,
  no_checkout: false,
  nickname_missing: false,
  duplicate_name: false,
  discord_missing: false,
  hrd_unlinked: false,
};
const base = {
  zep_nickname: null,
  hrd_status: "ENTERED",
  zep_status_since: null,
  zep_online: null,
  zep_changed_at: null,
  camera_on: null,
  camera_changed_at: null,
  hrd_entry_time: null,
  hrd_exit_time: null,
  zep_entered_at: null,
  ready_at: null,
  break_minutes: 0,
  break_limit_minutes: 80,
  break_since: null,
  non_participation_minutes: 0,
  needs_check: false,
  notes: NOTES,
  paused_from: null,
  paused_until: null,
  pause_reason: null,
};
const LIVE = {
  today: {
    date: "2026-12-18",
    now: "2026-12-18T05:32:00Z",
    monitoring_day: true,
    no_class_reason: null,
    phase: "CLASS",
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
    last_zep_event_at: "2026-12-18T05:32:00Z",
    hrd_fetched_at: "2026-12-18T05:30:00Z",
    previous_class_day: "2026-12-17",
  },
  warnings: [],
  summary: {
    total: 2,
    monitored: 2,
    ready: 1,
    on_break_camera: 0,
    on_break_zep: 0,
    absent: 1,
    hrd_entered: 1,
    hrd_exited: 0,
    pending_today: 1,
    pending_past: 0,
    outing_target: 0,
    absence_target: 0,
    no_checkout: 0,
    needs_check: 1,
  },
  students: [
    {
      ...base,
      student_id: "s1",
      name: "김하늘",
      zep_nickname: "pd_08_김하늘",
      zep_status: "ATTENDING",
      zep_status_since: "2026-12-18T01:01:00Z",
      zep_online: true,
      camera_on: true,
      hrd_entry_time: "09:52",
      ready_at: "2026-12-18T01:01:00Z",
    },
    {
      ...base,
      student_id: "s2",
      name: "최유나",
      hrd_status: "NOT_ENTERED",
      zep_status: "NOT_ENTERED",
      needs_check: true,
      notes: { ...NOTES, pending_checks: 1 },
    },
  ],
};

test("출결 > 실시간 현황: 현재 기수로 들어가 확인 필요 수강생만 본다 (FA-3)", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.route("**/api/v1/auth/refresh", (route) =>
    route.fulfill({ json: { access_token: "t", expires_at: new Date(Date.now() + 900_000).toISOString() } }),
  );
  await page.route("**/api/v1/me", (route) => route.fulfill({ json: ADMIN }));
  await page.route("**/api/v1/me/staff-access", (route) => route.fulfill({ json: ACCESS }));
  await page.route("**/api/v1/admin/cohorts/c8/attendance/live", (route) => route.fulfill({ json: LIVE }));

  await page.goto("/admin/attendance/status");
  await expect(page).toHaveURL(/\/admin\/attendance\/status\?cohort=c8$/);
  await expect(page.getByRole("region", { name: "오늘 일정" })).toContainText("지금 수업 중");
  await expect(page.getByRole("row")).toHaveCount(3);

  await page.getByRole("link", { name: "확인 필요 1" }).click();
  await expect(page).toHaveURL(/filter=pending/);
  await expect(page.getByRole("row")).toHaveCount(2);
  await expect(page.getByRole("row").nth(1)).toContainText("미입실");
  await expect(page.getByRole("row").nth(1)).toContainText("경고 결정 대기");
});
