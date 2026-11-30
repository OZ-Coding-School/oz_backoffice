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
  permissions: ["mentoring.request.read", "mentoring.balance.manage", "mentoring.team.read"].map((code) => ({
    code,
    is_global: true,
    bootcamp_ids: [],
    cohort_ids: [],
  })),
  cohorts: [
    {
      id: "c12",
      bootcamp_id: "b1",
      bootcamp_name: "백엔드 부트캠프",
      cohort_number: 12,
      start_date: "2026-09-01",
      end_date: "2027-02-28",
      status: "ONGOING",
    },
  ],
};
const MENTEE = {
  student_id: "s1",
  name: "가수강",
  is_signed_up: true,
  status: "ENROLLED",
  team: null,
  account: {
    id: "a1",
    valid_from: "2026-09-01",
    valid_until: "2027-02-28",
    is_expired: false,
    total_minutes: 240,
    held_minutes: 0,
    used_minutes: 60,
    remaining_minutes: 180,
  },
  pending_request_count: 0,
  upcoming_session_count: 1,
  completed_session_count: 1,
};

test("멘토링 > 1:1 멘토링: 메뉴 → 수강생 행 → 시간 계좌 탭 (FE-20)", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.route("**/api/v1/auth/refresh", (route) =>
    route.fulfill({ json: { access_token: "t", expires_at: new Date(Date.now() + 900_000).toISOString() } }),
  );
  await page.route("**/api/v1/me", (route) => route.fulfill({ json: ADMIN }));
  await page.route("**/api/v1/me/staff-access", (route) => route.fulfill({ json: ACCESS }));
  await page.route("**/api/v1/admin/cohorts/c12/mentoring-settings", (route) =>
    route.fulfill({
      json: { cohort_id: "c12", allow_1_on_1: true, allow_team_mentoring: true, default_1on1_minutes: 240 },
    }),
  );
  await page.route("**/api/v1/admin/cohorts/c12/mentoring/mentees?**", (route) =>
    route.fulfill({ json: { items: [MENTEE], total: 1, limit: 50, offset: 0 } }),
  );
  await page.route("**/api/v1/admin/cohorts/c12/mentoring/mentees/s1", (route) => route.fulfill({ json: MENTEE }));
  await page.route("**/api/v1/admin/cohorts/c12/mentoring-balances/a1/transactions**", (route) =>
    route.fulfill({
      json: [
        {
          id: "x1",
          type: "STAFF_GRANT",
          amount: 240,
          after_remaining: 240,
          after_held: 0,
          reason: "기본 1:1 지급",
          created_at: "2026-11-01T01:00:00Z",
        },
      ],
    }),
  );

  await page.goto("/admin");
  await page.getByRole("navigation", { name: "모듈" }).getByRole("link", { name: "멘토링" }).click();
  await page.getByRole("navigation", { name: "메뉴" }).getByRole("link", { name: "1:1 멘토링" }).click();
  await expect(page).toHaveURL(/\/admin\/cohorts\/c12\/mentoring\/one-on-one$/);
  await page.getByRole("link", { name: "가수강" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "가수강" })).toBeVisible();
  await expect(page.getByRole("table", { name: "지급·차감 내역" }).getByText("기본 1:1 지급")).toBeVisible();
});

test("멘토링 > 1:1 멘토링 채팅: 처음엔 최신 메시지, 위로 올릴 때만 이전 50개를 불러온다 (FE-20)", async ({ page }) => {
  // 채팅 상자는 화면 아래까지 채운다 (최신 메시지가 화면 안에 보인다)
  await page.setViewportSize({ width: 1440, height: 900 });
  const pages: (string | null)[] = [];
  await page.route("**/api/v1/auth/refresh", (route) =>
    route.fulfill({ json: { access_token: "t", expires_at: new Date(Date.now() + 900_000).toISOString() } }),
  );
  await page.route("**/api/v1/me", (route) => route.fulfill({ json: ADMIN }));
  await page.route("**/api/v1/me/staff-access", (route) =>
    route.fulfill({
      json: {
        ...ACCESS,
        permissions: ["mentoring.request.read", "mentoring.chat.read"].map((code) => ({
          code,
          is_global: true,
          bootcamp_ids: [],
          cohort_ids: [],
        })),
      },
    }),
  );
  await page.route("**/api/v1/admin/cohorts/c12/mentoring/mentees/s1", (route) => route.fulfill({ json: MENTEE }));
  await page.route("**/api/v1/admin/cohorts/c12/mentoring/chat/threads?**", (route) =>
    route.fulfill({
      json: {
        items: [
          {
            id: "t1",
            kind: "DIRECT",
            cohort_id: "c12",
            student_id: "s1",
            student_name: "가수강",
            team_id: null,
            team_label: null,
            mentor_id: "m1",
            mentor_display_name: "멘토K",
            last_message_at: "2026-11-29T03:00:00Z",
            last_message: null,
            unread_count: 0,
            mentor_name: "김멘토",
          },
        ],
        total: 1,
        limit: 20,
        offset: 0,
      },
    }),
  );
  // 메시지 120개: 최신부터 50개씩, 커서는 마지막 메시지 번호
  await page.route("**/api/v1/admin/cohorts/c12/mentoring/chat/threads/t1/messages**", (route) => {
    const before = new URL(route.request().url()).searchParams.get("before");
    pages.push(before);
    const end = before ? Number(before.replace("m", "")) - 1 : 120;
    const start = Math.max(1, end - 49);
    const items = Array.from({ length: end - start + 1 }, (_, i) => end - i).map((n) => ({
      id: `m${n}`,
      thread_id: "t1",
      sender_kind: n % 2 ? "STUDENT" : "MENTOR",
      sender_id: "u",
      sender_name: n % 2 ? "가수강" : "멘토K",
      body: `메시지 ${n}`,
      is_deleted: false,
      created_at: new Date(Date.UTC(2026, 10, 1, 0, n)).toISOString(),
    }));
    return route.fulfill({ json: { items, next_before: start > 1 ? `m${start}` : null } });
  });

  await page.goto("/admin/cohorts/c12/mentoring/one-on-one/s1?tab=chat");
  const chat = page.getByRole("region", { name: "1:1 채팅" });
  await expect(chat.getByText("메시지 120", { exact: true })).toBeInViewport();
  await page.waitForTimeout(500);
  expect(pages).toEqual([null]); // 열자마자 전부 불러오지 않는다

  await chat.getByText("메시지 71", { exact: true }).scrollIntoViewIfNeeded();
  await expect.poll(() => pages.length).toBe(2);
  await expect(chat.getByText("메시지 21", { exact: true })).toBeAttached();
  await expect(chat.getByText("메시지 71", { exact: true })).toBeInViewport(); // 보던 자리를 지킨다
  expect(pages).toEqual([null, "m71"]);
});
