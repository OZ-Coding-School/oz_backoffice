import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess } from "@/features/staff/api";
import { apiUrl } from "@/mocks/api";
import { server } from "@/mocks/node";
import { makeNotice } from "@/features/chat/test-utils";
import { renderRoute } from "@/test/render";

import type { AdminMessage, AdminRequest, AdminSession, AdminThread } from "./team-activity-api";
import type { AdminTeam } from "./teams-api";

const ADMIN = makeMe({ name: "김관리", account_type: "STAFF", is_super_admin: false });
const TEAM: AdminTeam = {
  id: "t1",
  cohort_id: "c12",
  team_number: 1,
  name: "알파",
  label: "알파",
  mentor: { mentor_id: "m1", name: "김멘토", display_name: "멘토K" },
  members: [{ student_id: "s1", name: "가수강", is_signed_up: true, status: "ENROLLED" }],
  account: null,
  pending_request_count: 1,
  upcoming_session_count: 1,
  completed_session_count: 1,
};
const ALL = [
  "mentoring.team.read",
  "mentoring.request.read",
  "mentoring.request.cancel",
  "mentoring.record.read",
  "mentoring.chat.read",
];

function access(codes = ALL): StaffAccess {
  return {
    is_super_admin: false,
    position: null,
    permissions: codes.map((code) => ({ code, is_global: true, bootcamp_ids: [], cohort_ids: [] })),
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
}

function request(overrides: Partial<AdminRequest> = {}): AdminRequest {
  return {
    id: "r1",
    status: "PENDING",
    team_id: "t1",
    team_label: "알파",
    requester_id: "s1",
    requester_name: "가수강",
    mentor_id: "m1",
    mentor_display_name: "멘토K",
    mentor_headline: null,
    topic: "ERD 리뷰",
    detail: "**테이블 설계**를 봐 주세요",
    desired_times: ["2026-12-03T10:00:00Z", "2026-12-04T10:00:00Z"],
    duration: 60,
    reject_reason: null,
    rejected_at: null,
    cancel_reason: null,
    canceled_at: null,
    canceled_by: null,
    session: null,
    balance: { state: "HELD", minutes: 60 },
    replaced_request_id: null,
    created_at: "2026-11-28T01:00:00Z",
    cohort_id: "c12",
    bootcamp_name: "백엔드 부트캠프",
    cohort_number: 12,
    requester_status: "ENROLLED",
    mentor_name: "김멘토",
    ...overrides,
  };
}

const APPROVED = request({
  id: "r2",
  status: "APPROVED",
  topic: "배포 점검",
  session: {
    id: "se1",
    starts_at: "2026-12-05T10:00:00Z",
    ends_at: "2026-12-05T11:00:00Z",
    status: "SCHEDULED",
    recorded: false,
  },
  balance: { state: "USED", minutes: 60 },
});

function session(overrides: Partial<AdminSession> = {}): AdminSession {
  return {
    id: "se1",
    status: "COMPLETED",
    title: "배포 점검",
    topic: "배포 점검",
    detail: "",
    starts_at: "2026-11-20T10:00:00Z",
    ends_at: "2026-11-20T11:00:00Z",
    request_id: "r2",
    team_id: "t1",
    team_label: "알파",
    requester_id: "s1",
    requester_name: "가수강",
    mentor_id: "m1",
    mentor_display_name: "멘토K",
    mentor_headline: null,
    participants: [{ student_id: "s1", name: "가수강" }],
    actual_started_at: "2026-11-20T10:02:00Z",
    actual_ended_at: "2026-11-20T11:05:00Z",
    cancel_reason: null,
    canceled_by: null,
    canceled_at: null,
    balance: { state: "USED", minutes: 60 },
    approved_rank: 1,
    requested_at: "2026-11-18T01:00:00Z",
    google_meet_url: null,
    summary: "배포 스크립트를 점검했어요",
    record_duration_minutes: 60,
    recorded_at: "2026-11-20T11:30:00Z",
    created_at: "2026-11-18T02:00:00Z",
    cohort_id: "c12",
    bootcamp_name: "백엔드 부트캠프",
    cohort_number: 12,
    mentor_name: "김멘토",
    uncharged_overtime_minutes: null,
    ...overrides,
  };
}

const THREAD: AdminThread = {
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
};

function message(id: string, kind: AdminMessage["sender_kind"], name: string, body: string, at: string): AdminMessage {
  return {
    id,
    thread_id: "th1",
    sender_kind: kind,
    sender_id: kind === "SYSTEM" ? null : `u-${id}`,
    sender_name: name,
    body,
    is_deleted: false,
    created_at: at,
  } as AdminMessage;
}

function mockApi(opts: { access?: StaffAccess; threads?: AdminThread[]; session?: AdminSession } = {}) {
  const calls: { path: string; body?: unknown }[] = [];
  server.use(
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(opts.access ?? access())),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring-teams/{team_id}"), () => HttpResponse.json(TEAM)),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/requests"), ({ request: req }) => {
      expect(new URL(req.url).searchParams.get("team_id")).toBe("t1");
      return HttpResponse.json({ items: [request(), APPROVED], total: 2, limit: 20, offset: 0 });
    }),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/sessions"), () =>
      HttpResponse.json({ items: [session()], total: 1, limit: 20, offset: 0 }),
    ),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/sessions/{session_id}"), () =>
      HttpResponse.json(opts.session ?? session()),
    ),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/sessions/{session_id}/note"), () =>
      HttpResponse.json({ session_id: "se1", body: "다음엔 CI도 보기로", updated_at: "2026-11-20T11:31:00Z" }),
    ),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/sessions/{session_id}/artifacts"), () =>
      HttpResponse.json([
        {
          id: "ar1",
          artifact_type: "VIDEO",
          file_name: "녹화.mp4",
          mime_type: "video/mp4",
          file_size: 100,
          conference_record: "c1",
          started_at: "2026-11-20T10:02:00Z",
          ended_at: "2026-11-20T11:05:00Z",
          created_at: "2026-11-20T11:20:00Z",
        },
      ]),
    ),
    http.post(
      apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/requests/{request_id}/cancel"),
      async ({ request: req, params }) => {
        calls.push({ path: `cancel:${String(params.request_id)}`, body: await req.json() });
        return HttpResponse.json({ ...APPROVED, status: "CANCELED" });
      },
    ),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/chat/threads"), () =>
      HttpResponse.json({ items: opts.threads ?? [THREAD], total: 1, limit: 20, offset: 0 }),
    ),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/chat/threads/{thread_id}/messages"), () =>
      HttpResponse.json({
        items: [
          message("m3", "STUDENT", "가수강", "확인했어요", "2026-11-15T00:25:00Z"),
          message("m2", "MENTOR", "멘토K", "README 링크 공유드려요", "2026-11-15T00:20:00Z"),
        ],
        next_before: null,
      }),
    ),
  );
  return calls;
}

beforeEach(() => {
  resetAuth();
  mockSignedIn(ADMIN);
});

describe("멘토링 > 팀 상세 예약·채팅 (FE-19c-2·F102)", () => {
  it("예약 탭: 행을 누르면 패널에 희망 일시·내용, 확정된 예약은 환불이 기본으로 켜진 채 취소한다", async () => {
    const calls = mockApi();
    const { router } = await renderRoute("/admin/mentoring/teams/t1?cohort=c12&tab=reservations");
    const user = userEvent.setup();
    const table = await screen.findByRole("table", { name: "팀 예약" });
    expect(within(within(table).getByRole("row", { name: "배포 점검" })).getByText("확정")).toBeInTheDocument();
    await user.click(within(table).getByRole("row", { name: "ERD 리뷰" }));
    const panel = await screen.findByRole("dialog", { name: "ERD 리뷰" });
    expect(router.state.location.search).toMatchObject({ tab: "reservations", request: "r1" });
    expect(within(within(panel).getByRole("list", { name: "희망 일시" })).getAllByRole("listitem")).toHaveLength(2);
    expect(within(panel).getByText("테이블 설계")).toBeInTheDocument();
    expect(within(panel).queryByRole("region", { name: "연결된 세션" })).not.toBeInTheDocument();
    await user.keyboard("{Escape}");

    await user.click(await screen.findByRole("row", { name: "배포 점검" }));
    const approved = await screen.findByRole("dialog", { name: "배포 점검" });
    await user.click(within(approved).getByRole("button", { name: "예약 취소" }));
    const dialog = await screen.findByRole("dialog", { name: "예약을 취소할까요?" });
    const refund = within(dialog).getByRole("checkbox", { name: "차감한 시간 돌려주기" });
    expect(refund).toBeChecked();
    await user.click(within(dialog).getByRole("button", { name: "예약 취소" }));
    expect(await within(dialog).findByText("취소 사유를 적어 주세요.")).toBeInTheDocument();
    await user.type(within(dialog).getByLabelText("취소 사유"), "멘토 일정 변경");
    await user.click(refund);
    await user.click(within(dialog).getByRole("button", { name: "예약 취소" }));
    await waitFor(() =>
      expect(calls).toContainEqual({ path: "cancel:r2", body: { reason: "멘토 일정 변경", refund: false } }),
    );
  });

  it("확정된 예약 패널 아래쪽에 연결된 세션: 일정·참여자·기록·내부 메모·녹화", async () => {
    mockApi();
    await renderRoute("/admin/mentoring/teams/t1?cohort=c12&tab=reservations&request=r2");
    const panel = await screen.findByRole("dialog", { name: "배포 점검" });
    const linked = await within(panel).findByRole("region", { name: "연결된 세션" });
    expect(await within(linked).findByText("배포 스크립트를 점검했어요")).toBeInTheDocument();
    expect(await within(linked).findByText("다음엔 CI도 보기로")).toBeInTheDocument();
    expect(await within(linked).findByText("녹화.mp4")).toBeInTheDocument();
    expect(within(linked).getByText("가수강")).toBeInTheDocument(); // 참여자
  });

  it("예정 세션이면 세션 제목 옆에 [Meet 참여], 멘토 기록은 없다", async () => {
    mockApi({
      session: session({
        status: "SCHEDULED",
        google_meet_url: "https://meet.google.com/abc-defg-hij",
        summary: null,
        record_duration_minutes: null,
        recorded_at: null,
      }),
    });
    await renderRoute("/admin/mentoring/teams/t1?cohort=c12&tab=reservations&request=r2");
    const linked = await within(await screen.findByRole("dialog", { name: "배포 점검" })).findByRole("region", {
      name: "연결된 세션",
    });
    expect(await within(linked).findByRole("link", { name: "Meet 참여" })).toHaveAttribute(
      "href",
      "https://meet.google.com/abc-defg-hij",
    );
    expect(within(linked).queryByText("멘토 기록")).not.toBeInTheDocument();
  });

  it("기록 조회 권한이 없으면 연결된 세션에 내부 메모·녹화가 없다", async () => {
    mockApi({ access: access(["mentoring.team.read", "mentoring.request.read"]) });
    await renderRoute("/admin/mentoring/teams/t1?cohort=c12&tab=reservations&request=r2");
    const panel = await screen.findByRole("dialog", { name: "배포 점검" });
    expect(await within(panel).findByText("배포 스크립트를 점검했어요")).toBeInTheDocument();
    expect(within(panel).queryByText("멘토 내부 메모")).not.toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: "예약 취소" })).not.toBeInTheDocument();
  });

  it("채팅 탭: 팀 채팅방을 오래된 순으로 읽기 전용으로 보여 준다", async () => {
    mockApi();
    await renderRoute("/admin/mentoring/teams/t1?cohort=c12&tab=chat");
    const chat = await screen.findByRole("region", { name: "팀 채팅" });
    expect(within(chat).getByText("읽기 전용")).toBeInTheDocument();
    const items = within(await within(chat).findByRole("list", { name: "메시지" })).getAllByRole("listitem");
    expect(items.map((li) => li.textContent)).toEqual([
      expect.stringContaining("README 링크 공유드려요"),
      expect.stringContaining("확인했어요"),
    ]);
    expect(within(items[0]!).getByText(/멘토 멘토K/)).toBeInTheDocument();
    expect(within(chat).queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("채팅 탭: 멘토링 안내는 카드, [예약 보기]는 제자리 예약 패널 (F112)", async () => {
    mockApi();
    server.use(
      http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/chat/threads/{thread_id}/messages"), () =>
        HttpResponse.json({
          items: [
            {
              ...message(
                "m9",
                "SYSTEM",
                "",
                "[멘토링 승인] 11/20(금) 14:00~15:00 · 주제: ERD 리뷰",
                "2026-11-15T00:30:00Z",
              ),
              sender_name: null,
              notice: makeNotice({
                type: "APPROVED",
                request_id: APPROVED.id,
                actor: "MENTOR",
                actor_name: "멘토K",
                request_status: "APPROVED",
                session_status: "SCHEDULED",
              }),
            },
          ],
          next_before: null,
        }),
      ),
      http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/requests/{request_id}"), () =>
        HttpResponse.json(APPROVED),
      ),
    );
    await renderRoute("/admin/mentoring/teams/t1?cohort=c12&tab=chat");
    const chat = await screen.findByRole("region", { name: "팀 채팅" });
    const card = await within(chat).findByRole("article", { name: "멘토링 승인" });
    expect(card.parentElement).toHaveTextContent(/^멘토K · /);
    expect(card).toHaveTextContent("예약 상태 확정");
    await userEvent.setup().click(within(card).getByRole("button", { name: "예약 보기" }));
    const sheet = await screen.findByRole("dialog", { name: APPROVED.topic });
    expect(within(sheet).getByRole("link", { name: "해당 메뉴로 이동" })).toBeInTheDocument();
  });

  it("채팅방이 없으면 안내하고, 권한이 없는 탭은 숨긴다", async () => {
    mockApi({ threads: [], access: access(["mentoring.team.read", "mentoring.chat.read"]) });
    await renderRoute("/admin/mentoring/teams/t1?cohort=c12&tab=chat");
    expect(await screen.findByText("아직 팀 채팅이 없어요")).toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: "팀 상세" });
    expect(within(nav).queryByRole("link", { name: "예약" })).not.toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: "채팅" })).toBeInTheDocument();
  });
});
