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
  permissions: ["attendance.settings.read", "attendance.settings.manage"].map((code) => ({
    code,
    is_global: true,
    bootcamp_ids: [],
    cohort_ids: [],
  })),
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
const GUIDE = {
  watch_start_time: "09:00",
  zep_late_from_time: "10:11",
  late_entry_from_time: "10:11",
  late_cutoff_time: "14:55",
  normal_checkout_from_time: "18:40",
  checkout_deadline_time: "19:50",
  training_minutes: 470,
  daily_break_limit_minutes: 80,
};
const SETTINGS = {
  cohort_id: "c8",
  bootcamp_id: "b1",
  configured: false,
  revision: 0,
  updated_at: null,
  slack_alerts_enabled: false,
  student_dm_enabled: false,
  zep_log_channel_id: null,
  bootcamp_slack_channel_id: null,
  class_days: [1, 2, 3, 4, 5],
  entry_time: "10:00",
  exit_time: "18:50",
  late_grace_minutes: 10,
  checkout_deadline_minutes: 60,
  lunch_start_time: "11:50",
  lunch_end_time: "12:50",
  closed_days: [],
  break_limit_minutes: 20,
  alert_staff: { assistants: [], managers: [] },
  day_guide: GUIDE,
  channel_suggestions: { zep_log: "pd-8기-zep-monitoring", bootcamp_alert: "pd-출결알림" },
};

test("출결 > 출결 설정: 레일로 현재 기수 설정에 들어가 처음 저장한다 (FA-1)", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  let saved: Record<string, unknown> | null = null;
  await page.route("**/api/v1/auth/refresh", (route) =>
    route.fulfill({ json: { access_token: "t", expires_at: new Date(Date.now() + 900_000).toISOString() } }),
  );
  await page.route("**/api/v1/me", (route) => route.fulfill({ json: ADMIN }));
  await page.route("**/api/v1/me/staff-access", (route) => route.fulfill({ json: ACCESS }));
  await page.route("**/api/v1/admin/cohorts/c8/attendance/setup-check", (route) =>
    route.fulfill({ json: { ok: true, checks: [] } }),
  );
  await page.route("**/api/v1/admin/cohorts/c8/attendance/settings/preview", (route) =>
    route.fulfill({ json: { ...GUIDE, daily_break_limit_minutes: 90 } }),
  );
  await page.route("**/api/v1/admin/cohorts/c8/attendance/settings", async (route) => {
    if (route.request().method() === "PUT") {
      saved = route.request().postDataJSON() as Record<string, unknown>;
      return route.fulfill({
        json: { ...SETTINGS, ...saved, configured: true, revision: 1, updated_at: "2026-12-17T05:00:00Z" },
      });
    }
    return route.fulfill({ json: SETTINGS });
  });

  await page.goto("/admin");
  await page.getByRole("navigation", { name: "모듈" }).getByRole("link", { name: "출결" }).click();
  await expect(page).toHaveURL(/\/admin\/attendance\/settings\?cohort=c8$/);
  await expect(page.getByRole("button", { name: "현재 기수" })).toContainText("프로덕트 디자인 8기");
  await expect(page.getByText("아직 저장하지 않은 기수예요")).toBeVisible();

  await page.getByRole("button", { name: "토" }).click();
  await expect(page.getByLabel("1일 휴식 제한", { exact: true })).toHaveText("90분");
  await page.getByRole("button", { name: "저장" }).click();
  await expect(page.getByText("출결 설정을 저장했어요")).toBeVisible();
  expect(saved).toMatchObject({ class_days: [1, 2, 3, 4, 5, 6], revision: 0 });
});
