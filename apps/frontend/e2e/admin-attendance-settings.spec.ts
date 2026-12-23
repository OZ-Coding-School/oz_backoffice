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
  entry_deadline_time: "10:10",
  qr_check_time: "10:05",
  zep_check_time: "10:11",
  break_until_time: "18:50",
  end_summary_time: "18:51",
  no_checkout_share_time: "09:00",
  late_entry_from_time: "10:11",
  late_cutoff_time: "14:55",
  normal_checkout_from_time: "18:40",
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
  slack_alert_kinds_off: [],
  dm_kinds_off: [],
  zep_log_channel_id: null,
  bootcamp_slack_channel_id: null,
  class_days: [1, 2, 3, 4, 5],
  entry_time: "10:00",
  exit_time: "18:50",
  lunch_start_time: "11:50",
  lunch_end_time: "12:50",
  closed_days: [],
  break_limit_minutes: 20,
  alert_staff: { assistants: [], managers: [] },
  day_guide: GUIDE,
  channel_suggestions: { zep_log: "pd-8기-zep-monitoring", bootcamp_alert: "pd-출결알림" },
};

test("출결 > 출결 설정: 현재 기수 설정에 들어가 알림 종류를 고르고 처음 저장한다 (FA-1·FR-1)", async ({ page }) => {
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

  await page.goto("/admin/attendance/settings");
  await expect(page).toHaveURL(/\/admin\/attendance\/settings\?cohort=c8$/);
  await expect(page.getByRole("button", { name: "현재 기수" })).toContainText("프로덕트 디자인 8기");
  await expect(page.getByText("아직 저장하지 않은 기수예요")).toBeVisible();

  await page.getByRole("button", { name: "토" }).click();
  await expect(page.getByLabel("1일 휴식 제한", { exact: true })).toHaveText("90분");
  // 세부 알림 설정: DM 종류 하나 끄기 (T91)
  await page
    .getByRole("button", { name: /세부 알림 설정/ })
    .nth(1)
    .click();
  await page.getByRole("switch", { name: "잔여 휴식 안내" }).click();
  await expect(page.getByRole("button", { name: /세부 알림 설정/ }).nth(1)).toContainText("잔여 휴식 안내 꺼짐");
  await page.getByRole("button", { name: "저장" }).click();
  await expect(page.getByText("출결 설정을 저장했어요")).toBeVisible();
  expect(saved).toMatchObject({ class_days: [1, 2, 3, 4, 5, 6], dm_kinds_off: ["BREAK_REMAINING"], revision: 0 });
});
