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
      bootcamp_name: "헬스케어",
      cohort_number: 8,
      start_date: "2026-11-01",
      end_date: "2027-04-30",
      status: "ONGOING",
    },
  ],
};
const ID = "00000000-0000-7000-8000-000000000001";
const FAILED = {
  id: ID,
  kind: "STUDENT_DM",
  channel: "DISCORD",
  notice: "BREAK_OVERUSE",
  status: "FAILED",
  error: "http_502",
  created_at: "2026-12-23T06:40:00Z",
  sent_at: "2026-12-23T06:40:01Z",
  day: "2026-12-23",
  student_id: "s1",
  people: ["김민준"],
  preview: "휴식 제한을 넘은 시간은 훈련 불참으로 계산돼요 · 불참 12분",
  manual_retries: 0,
  max_manual_retries: 3,
  reviewable: true,
  can_resend: true,
};
const DETAIL = {
  ...FAILED,
  attempts: 1,
  provider_channel_id: null,
  slack: null,
  dm_content: "## 휴식 초과 사용\n휴식 제한을 넘은 시간은 훈련 불참으로 계산돼요.",
  transitions: [
    { at: "2026-12-23T06:40:00Z", status: "PENDING", reason: null },
    { at: "2026-12-23T06:40:01Z", status: "SENDING", reason: null },
    { at: "2026-12-23T06:40:02Z", status: "FAILED", reason: "http_502" },
  ],
  history: null,
  reviewed_at: null,
  reviewed_by_name: null,
  review_decision: null,
};

test("출결 > 발송 이력: 수강생 DM 탭의 전송 실패를 다시 보낸다 (FA-6)", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.route("**/api/v1/auth/refresh", (route) =>
    route.fulfill({ json: { access_token: "t", expires_at: new Date(Date.now() + 900_000).toISOString() } }),
  );
  await page.route("**/api/v1/me", (route) => route.fulfill({ json: ADMIN }));
  await page.route("**/api/v1/me/staff-access", (route) => route.fulfill({ json: ACCESS }));
  let current: Record<string, unknown> = DETAIL;
  let action: unknown = null;
  await page.route("**/api/v1/admin/cohorts/c8/attendance/deliveries?*", (route) =>
    route.fulfill({
      json: {
        items: [FAILED],
        counts: { all: 1, sent: 0, failed: 1, cancelled: 0 },
        tab_counts: { slack: 0, dm: 1 },
        next_cursor: null,
      },
    }),
  );
  await page.route(`**/api/v1/admin/cohorts/c8/attendance/deliveries/${ID}`, (route) =>
    route.fulfill({ json: current }),
  );
  await page.route(`**/api/v1/admin/cohorts/c8/attendance/deliveries/${ID}/review`, (route) => {
    action = route.request().postDataJSON();
    current = {
      ...DETAIL,
      status: "PENDING",
      error: null,
      manual_retries: 1,
      reviewable: false,
      can_resend: false,
      transitions: [...DETAIL.transitions, { at: "2026-12-23T07:00:00Z", status: "PENDING", reason: "manual_retry" }],
    };
    return route.fulfill({ json: current });
  });

  await page.goto("/admin/attendance/deliveries");
  await expect(page).toHaveURL(/\/admin\/attendance\/deliveries\?cohort=c8$/);
  await page.getByRole("link", { name: "수강생 DM 1" }).click();
  await expect(page).toHaveURL(/tab=dm/);

  await page.getByRole("button", { name: /휴식 초과 사용 12월 23일 15:40 발송 열기/ }).click();
  const panel = page.getByRole("dialog");
  await expect(panel).toContainText("서버가 오류로 답함 (502)");
  await panel.getByRole("button", { name: "다시 보내기" }).click();
  await expect(page.getByText("다시 보내기를 요청했어요. 곧 보내요.")).toBeVisible();
  await expect(panel).toContainText("1 / 3");
  expect(action).toEqual({ action: "RESEND" });
});
