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
  permissions: [
    "mentoring.settings.read",
    "mentoring.team.read",
    "mentoring.team.manage",
    "mentoring.balance.manage",
  ].map((code) => ({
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

test("멘토링 > 팀 멘토링: 메뉴로 현재 기수 팀 목록에 들어가 팀을 골라 시간을 지급한다 (FE-19b)", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  let grant: Record<string, unknown> | null = null;
  await page.route("**/api/v1/auth/refresh", (route) =>
    route.fulfill({ json: { access_token: "t", expires_at: new Date(Date.now() + 900_000).toISOString() } }),
  );
  await page.route("**/api/v1/me", (route) => route.fulfill({ json: ADMIN }));
  await page.route("**/api/v1/me/staff-access", (route) => route.fulfill({ json: ACCESS }));
  await page.route("**/api/v1/admin/cohorts/c12/mentoring-settings", (route) =>
    route.fulfill({
      json: {
        cohort_id: "c12",
        allow_1_on_1: true,
        allow_team_mentoring: true,
        allowed_duration: 60,
        default_1on1_minutes: 240,
        default_team_minutes: 360,
        max_pending_requests: 3,
        min_lead_hours: 24,
        weekday_hours: { start: "10:00", end: "22:00" },
        weekend_hours: null,
        updated_at: "2026-11-02T05:10:00Z",
      },
    }),
  );
  await page.route("**/api/v1/admin/cohorts/c12/mentoring-teams/unassigned-students", (route) =>
    route.fulfill({ json: [] }),
  );
  await page.route("**/api/v1/admin/cohorts/c12/mentoring-teams", (route) =>
    route.fulfill({
      json: [
        {
          id: "t1",
          cohort_id: "c12",
          team_number: 1,
          name: "알파",
          label: "알파",
          mentor: { mentor_id: "m1", name: "김멘토", display_name: "멘토K" },
          members: [{ student_id: "s1", name: "가수강", is_signed_up: true, status: "ENROLLED" }],
          account: null,
          pending_request_count: 0,
          upcoming_session_count: 0,
          completed_session_count: 0,
        },
      ],
    }),
  );
  await page.route("**/api/v1/admin/cohorts/c12/mentoring-balances/grants", async (route) => {
    grant = route.request().postDataJSON() as Record<string, unknown>;
    return route.fulfill({
      json: { granted: [{ owner_id: "t1", account_id: "a1", minutes: 360, created: true }], skipped: [] },
    });
  });

  await page.goto("/admin");
  await page.getByRole("navigation", { name: "모듈" }).getByRole("link", { name: "멘토링" }).click();
  await page.getByRole("navigation", { name: "메뉴" }).getByRole("link", { name: "팀 멘토링" }).click();
  await expect(page).toHaveURL(/\/admin\/mentoring\/teams\?cohort=c12$/);
  await page.getByRole("checkbox", { name: "알파 고르기" }).click();
  await page.getByRole("button", { name: "시간 지급" }).click();
  const panel = page.getByRole("dialog", { name: "팀 시간 지급" });
  await panel.getByRole("textbox", { name: "시간" }).fill("6"); // 지급 시간은 운영진이 항상 정한다 (A130)
  await panel.getByLabel("사유").fill("프로젝트 기간");
  await panel.getByRole("button", { name: "지급" }).click();
  await expect(page.getByText("1팀에 시간을 지급했어요")).toBeVisible();
  expect(grant).toMatchObject({ target: "TEAMS", ids: ["t1"], minutes: 360, reason: "프로젝트 기간" });
});

test("멘토링 > 팀 상세: 행을 눌러 들어가 시간 계좌 탭에서 차감 조정한다 (FE-19c-1)", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  let adjust: Record<string, unknown> | null = null;
  const team = {
    id: "t1",
    cohort_id: "c12",
    team_number: 1,
    name: "알파",
    label: "알파",
    mentor: { mentor_id: "m1", name: "김멘토", display_name: "멘토K" },
    members: [{ student_id: "s1", name: "가수강", is_signed_up: true, status: "ENROLLED" }],
    account: {
      id: "a1",
      valid_from: "2026-09-01",
      valid_until: "2027-02-28",
      is_expired: false,
      total_minutes: 360,
      held_minutes: 0,
      used_minutes: 0,
      remaining_minutes: 360,
    },
    pending_request_count: 0,
    upcoming_session_count: 1,
    completed_session_count: 2,
  };
  await page.route("**/api/v1/auth/refresh", (route) =>
    route.fulfill({ json: { access_token: "t", expires_at: new Date(Date.now() + 900_000).toISOString() } }),
  );
  await page.route("**/api/v1/me", (route) => route.fulfill({ json: ADMIN }));
  await page.route("**/api/v1/me/staff-access", (route) => route.fulfill({ json: ACCESS }));
  await page.route("**/api/v1/admin/cohorts/c12/mentoring-settings", (route) =>
    route.fulfill({
      json: { cohort_id: "c12", allow_1_on_1: true, allow_team_mentoring: true, default_team_minutes: 360 },
    }),
  );
  await page.route("**/api/v1/admin/cohorts/c12/mentoring-teams/unassigned-students", (route) =>
    route.fulfill({ json: [] }),
  );
  await page.route("**/api/v1/admin/cohorts/c12/mentoring-teams", (route) => route.fulfill({ json: [team] }));
  await page.route("**/api/v1/admin/cohorts/c12/mentoring-teams/t1", (route) => route.fulfill({ json: team }));
  await page.route("**/api/v1/admin/cohorts/c12/mentoring-balances/a1/transactions**", (route) =>
    route.fulfill({
      json: [
        {
          id: "x1",
          type: "STAFF_GRANT",
          amount: 360,
          after_remaining: 360,
          after_held: 0,
          reason: "팀 기본 지급",
          created_at: "2026-11-01T01:00:00Z",
        },
      ],
    }),
  );
  await page.route("**/api/v1/admin/cohorts/c12/mentoring-balances/a1/adjustments", async (route) => {
    adjust = route.request().postDataJSON() as Record<string, unknown>;
    return route.fulfill({ json: { ...team.account, owner_type: "TEAM", owner_id: "t1", owner_name: "알파" } });
  });

  await page.goto("/admin/mentoring/teams?cohort=c12");
  await page.getByRole("link", { name: "알파" }).click();
  await expect(page).toHaveURL(/\/admin\/mentoring\/teams\/t1\?cohort=c12$/);
  await expect(page.getByRole("heading", { level: 1, name: "알파" })).toBeVisible();
  await page.getByRole("navigation", { name: "팀 상세" }).getByRole("link", { name: "시간 계좌" }).click();
  await expect(page.getByRole("table", { name: "지급·차감 내역" }).getByText("팀 기본 지급")).toBeVisible();
  await page.getByRole("button", { name: "지급·차감 조정" }).click();
  const panel = page.getByRole("dialog", { name: "지급·차감 조정" });
  await panel.getByRole("radio", { name: "차감" }).click();
  await panel.getByRole("textbox", { name: "시간" }).fill("1");
  await panel.getByLabel("사유").fill("중복 지급 회수");
  await panel.getByRole("button", { name: "차감" }).click();
  await expect(page.getByText("1시간을 차감했어요")).toBeVisible();
  expect(adjust).toEqual({ minutes: -60, reason: "중복 지급 회수" });
});

test("멘토링 > 팀 상세: 예약 탭에서 확정된 예약을 취소하고 채팅 탭을 읽는다 (FE-19c-2·F102)", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  let cancel: Record<string, unknown> | null = null;
  const team = {
    id: "t1",
    cohort_id: "c12",
    team_number: 1,
    name: "알파",
    label: "알파",
    mentor: { mentor_id: "m1", name: "김멘토", display_name: "멘토K" },
    members: [{ student_id: "s1", name: "가수강", is_signed_up: true, status: "ENROLLED" }],
    account: null,
    pending_request_count: 0,
    upcoming_session_count: 1,
    completed_session_count: 0,
  };
  const request = {
    id: "r2",
    status: "APPROVED",
    team_id: "t1",
    team_label: "알파",
    requester_id: "s1",
    requester_name: "가수강",
    mentor_id: "m1",
    mentor_display_name: "멘토K",
    mentor_headline: null,
    topic: "배포 점검",
    detail: "배포 스크립트를 봐 주세요",
    desired_times: ["2026-12-05T10:00:00Z"],
    duration: 60,
    reject_reason: null,
    rejected_at: null,
    cancel_reason: null,
    canceled_at: null,
    canceled_by: null,
    session: {
      id: "se1",
      starts_at: "2026-12-05T10:00:00Z",
      ends_at: "2026-12-05T11:00:00Z",
      status: "SCHEDULED",
      recorded: false,
    },
    balance: { state: "USED", minutes: 60 },
    replaced_request_id: null,
    created_at: "2026-11-28T01:00:00Z",
    cohort_id: "c12",
    bootcamp_name: "백엔드 부트캠프",
    cohort_number: 12,
    requester_status: "ENROLLED",
    mentor_name: "김멘토",
  };
  const access = {
    ...ACCESS,
    permissions: [
      "mentoring.team.read",
      "mentoring.request.read",
      "mentoring.request.cancel",
      "mentoring.chat.read",
    ].map((code) => ({ code, is_global: true, bootcamp_ids: [], cohort_ids: [] })),
  };
  await page.route("**/api/v1/auth/refresh", (route) =>
    route.fulfill({ json: { access_token: "t", expires_at: new Date(Date.now() + 900_000).toISOString() } }),
  );
  await page.route("**/api/v1/me", (route) => route.fulfill({ json: ADMIN }));
  await page.route("**/api/v1/me/staff-access", (route) => route.fulfill({ json: access }));
  await page.route("**/api/v1/admin/cohorts/c12/mentoring-teams/t1", (route) => route.fulfill({ json: team }));
  await page.route("**/api/v1/admin/cohorts/c12/mentoring/requests?**", (route) =>
    route.fulfill({ json: { items: [request], total: 1, limit: 20, offset: 0 } }),
  );
  await page.route("**/api/v1/admin/cohorts/c12/mentoring/requests/r2/cancel", async (route) => {
    cancel = route.request().postDataJSON() as Record<string, unknown>;
    return route.fulfill({ json: { ...request, status: "CANCELED" } });
  });
  await page.route("**/api/v1/admin/cohorts/c12/mentoring/chat/threads?**", (route) =>
    route.fulfill({
      json: {
        items: [
          {
            id: "th1",
            kind: "TEAM",
            cohort_id: "c12",
            student_id: null,
            student_name: null,
            team_id: "t1",
            team_label: "알파",
            mentor_id: "m1",
            mentor_display_name: "멘토K",
            last_message_at: "2026-11-15T00:25:00Z",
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
  await page.route("**/api/v1/admin/cohorts/c12/mentoring/chat/threads/th1/messages**", (route) =>
    route.fulfill({
      json: {
        items: [
          {
            id: "m2",
            thread_id: "th1",
            sender_kind: "STUDENT",
            sender_id: "u1",
            sender_name: "가수강",
            body: "확인했어요",
            is_deleted: false,
            created_at: "2026-11-15T00:25:00Z",
          },
          {
            id: "m1",
            thread_id: "th1",
            sender_kind: "MENTOR",
            sender_id: "u2",
            sender_name: "멘토K",
            body: "README 링크 공유드려요",
            is_deleted: false,
            created_at: "2026-11-15T00:20:00Z",
          },
        ],
        next_before: null,
      },
    }),
  );

  await page.goto("/admin/mentoring/teams/t1?cohort=c12");
  const tabs = page.getByRole("navigation", { name: "팀 상세" });
  await tabs.getByRole("link", { name: "예약" }).click();
  await page.getByRole("row", { name: "배포 점검" }).click();
  const panel = page.getByRole("dialog", { name: "배포 점검" });
  await panel.getByRole("button", { name: "예약 취소" }).click();
  const dialog = page.getByRole("dialog", { name: "예약을 취소할까요?" });
  await dialog.getByLabel("취소 사유").fill("멘토 일정 변경");
  await dialog.getByRole("button", { name: "예약 취소" }).click();
  await expect(page.getByText("예약을 취소했어요")).toBeVisible();
  expect(cancel).toEqual({ reason: "멘토 일정 변경", refund: true });

  await page.keyboard.press("Escape");
  await tabs.getByRole("link", { name: "채팅" }).click();
  const chat = page.getByRole("region", { name: "팀 채팅" });
  await expect(chat.getByText("README 링크 공유드려요")).toBeVisible();
  await expect(chat.getByText("읽기 전용")).toBeVisible();
});
