import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import type { StaffAccess } from "@/features/staff/api";
import { apiUrl } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import type { AdminRequest } from "@/features/admin-mentoring/team-activity-api";

import type { AdminSettlement } from "./api";
import { addMonths, defaultMonth } from "./labels";

const ADMIN = makeMe({ name: "김관리", account_type: "STAFF", is_super_admin: false });
const NOW = new Date("2026-12-01T03:00:00Z"); // 12/01 12:00 KST → 처음 달은 11월
const ALL = ["mentoring.settlement.read", "mentoring.settlement.close"];

function access(codes = ALL): StaffAccess {
  return {
    is_super_admin: false,
    position: null,
    permissions: codes.map((code) => ({ code, is_global: true, bootcamp_ids: [], cohort_ids: [] })),
    cohorts: [
      {
        id: "c11",
        bootcamp_id: "b1",
        bootcamp_name: "백엔드 부트캠프",
        cohort_number: 11,
        start_date: "2026-03-01",
        end_date: "2026-08-31",
        status: "ENDED",
      },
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

const settlement = (overrides: Partial<AdminSettlement>): AdminSettlement => ({
  id: "st1",
  mentor_id: "m1",
  mentor_name: "김멘토",
  cohort_id: "c12",
  bootcamp_name: "백엔드 부트캠프",
  cohort_number: 12,
  month: "2026-11",
  status: "DRAFT",
  session_count: 12,
  total_minutes: 660,
  total_amount: 330000,
  closed_at: null,
  ...overrides,
});
const KIM = settlement({});
const LEE = settlement({
  id: "st2",
  mentor_id: "m2",
  mentor_name: "이멘토",
  status: "CLOSED",
  session_count: 8,
  total_minutes: 480,
  total_amount: 400000,
  closed_at: "2026-12-01T01:00:00Z",
});

function mockApi(opts: { access?: StaffAccess; items?: AdminSettlement[]; unrecorded?: boolean } = {}) {
  const calls: { path: string; body?: unknown; query?: string }[] = [];
  let closed = false;
  server.use(
    http.get(apiUrl("/api/v1/me/staff-access"), () => HttpResponse.json(opts.access ?? access())),
    http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/settlements"), ({ request, params }) => {
      calls.push({ path: "list", query: `${String(params.cohort_id)}${new URL(request.url).search}` });
      const items = (opts.items ?? [KIM, LEE]).map((s) =>
        closed && s.status === "DRAFT" ? { ...s, status: "CLOSED" as const, closed_at: NOW.toISOString() } : s,
      );
      return HttpResponse.json(items);
    }),
    http.post(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/settlements/aggregate"), async ({ request }) => {
      calls.push({ path: "aggregate", body: await request.json() });
      return HttpResponse.json({
        settlements: [KIM],
        skipped: [
          { session_id: "x1", code: "assignment_not_found" },
          { session_id: "x2", code: "assignment_not_found" },
        ],
        closed: ["st2"],
      });
    }),
    http.post(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/settlements/close"), async ({ request }) => {
      const body = (await request.json()) as { settlement_ids: string[]; confirm: boolean };
      calls.push({ path: "close", body });
      const warn = opts.unrecorded && !body.confirm;
      if (!warn) closed = true;
      return HttpResponse.json({
        applied: !warn,
        settlements: [KIM],
        already_closed: [],
        unrecorded: opts.unrecorded
          ? [{ session_id: "se9", mentor_id: "m1", starts_at: "2026-11-28T05:00:00Z", title: "ERD 리뷰" }]
          : [],
      });
    }),
    http.post(
      apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/settlements/{settlement_id}/reopen"),
      async ({ request, params }) => {
        calls.push({ path: `reopen:${String(params.settlement_id)}`, body: await request.json() });
        return HttpResponse.json({ ...LEE, status: "DRAFT", closed_at: null });
      },
    ),
  );
  return calls;
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
  resetAuth();
  mockSignedIn(ADMIN);
});

afterEach(() => vi.useRealTimers());

describe("월 계산 (F104)", () => {
  it("지난달과 달 이동", () => {
    expect(defaultMonth(NOW.getTime())).toBe("2026-11");
    expect(defaultMonth(new Date("2026-12-31T15:30:00Z").getTime())).toBe("2026-12"); // 1/1 KST
    expect(addMonths("2026-01", -1)).toBe("2025-12");
    expect(addMonths("2026-12", 1)).toBe("2027-01");
  });
});

describe("행정 업무 > 멘토링 정산 (FE-22a·F104)", () => {
  it("기수가 없으면 진행 중인 기수, 처음 달은 지난달. 요약 3칸과 멘토별 표", async () => {
    const calls = mockApi();
    const { router } = await renderRoute("/admin/administration/settlements");
    await waitFor(() => expect(router.state.location.search).toMatchObject({ cohort: "c12" }));
    expect(await screen.findByRole("heading", { level: 2, name: "2026년 11월" })).toBeInTheDocument();
    expect(calls.find((c) => c.path === "list")?.query).toBe("c12?month=2026-11");
    expect(screen.getByText("730,000원")).toBeInTheDocument();
    expect(screen.getByText("마감 1 · 집계 중 1")).toBeInTheDocument();
    expect(screen.getByText("20회")).toBeInTheDocument();
    const kim = screen.getByRole("row", { name: "김멘토" });
    expect(within(kim).getByText("집계 중")).toBeInTheDocument();
    expect(within(kim).getByText("330,000원")).toBeInTheDocument();
    expect(within(screen.getByRole("row", { name: "이멘토" })).getByText("마감")).toBeInTheDocument();
    // 마감한 정산서는 고를 수 없다
    expect(screen.queryByRole("checkbox", { name: "이멘토 고르기" })).not.toBeInTheDocument();

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "이전 달" }));
    await waitFor(() => expect(router.state.location.search).toMatchObject({ cohort: "c12", month: "2026-10" }));
  });

  it("[집계하기]는 그 달로 집계하고, 넣지 못한 세션을 사유별로 알려 준다", async () => {
    const calls = mockApi();
    await renderRoute("/admin/administration/settlements?cohort=c12&month=2026-11");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "집계하기" }));
    await waitFor(() => expect(calls.find((c) => c.path === "aggregate")?.body).toEqual({ month: "2026-11" }));
    const warn = await screen.findByRole("alert");
    expect(warn).toHaveTextContent("정산서에 넣지 못한 세션이 2건 있어요");
    expect(warn).toHaveTextContent("세션 날짜에 유효한 기수 배정이 없음 2건");
  });

  it("고른 정산서를 마감: 미제출이 있으면 같은 창에 목록, [그래도 마감]으로 확인", async () => {
    const calls = mockApi({ unrecorded: true });
    await renderRoute("/admin/administration/settlements?cohort=c12&month=2026-11");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("checkbox", { name: "김멘토 고르기" }));
    expect(screen.getByText("정산서 1개 선택")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "마감" }));
    const dialog = await screen.findByRole("dialog", { name: "정산서 1개를 마감할까요?" });
    await user.click(within(dialog).getByRole("button", { name: "마감" }));
    const warn = await screen.findByRole("dialog", { name: "기록 미제출 세션이 있어요" });
    expect(within(warn).getByRole("list", { name: "기록 미제출 세션" })).toHaveTextContent("김멘토ERD 리뷰");
    await user.click(within(warn).getByRole("button", { name: "그래도 마감" }));
    await waitFor(() =>
      expect(calls.filter((c) => c.path === "close").map((c) => c.body)).toEqual([
        { settlement_ids: ["st1"], confirm: false },
        { settlement_ids: ["st1"], confirm: true },
      ]),
    );
    expect(await screen.findByText("정산서 1개를 마감했어요")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText("정산서 1개 선택")).not.toBeInTheDocument());
  });

  it("마감한 정산서는 ⋯ → 다시 열기, 사유가 필요하다", async () => {
    const calls = mockApi();
    await renderRoute("/admin/administration/settlements?cohort=c12&month=2026-11");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "이멘토 더보기" }));
    await user.click(await screen.findByRole("menuitem", { name: "다시 열기" }));
    const dialog = await screen.findByRole("dialog", { name: "정산서를 다시 열까요?" });
    await user.click(within(dialog).getByRole("button", { name: "다시 열기" }));
    expect(await within(dialog).findByText("다시 여는 사유를 적어 주세요.")).toBeInTheDocument();
    await user.type(within(dialog).getByLabelText("다시 여는 사유"), "늦은 기록 반영");
    await user.click(within(dialog).getByRole("button", { name: "다시 열기" }));
    await waitFor(() => expect(calls.find((c) => c.path === "reopen:st2")?.body).toEqual({ reason: "늦은 기록 반영" }));
    expect(await screen.findByText("이멘토 정산서를 다시 열었어요")).toBeInTheDocument();
  });

  it("조회 권한만 있으면 집계·체크·다시 열기가 없고, 정산서가 없으면 빈 상태", async () => {
    mockApi({ access: access(["mentoring.settlement.read"]), items: [] });
    await renderRoute("/admin/administration/settlements?cohort=c12&month=2026-11");
    expect(await screen.findByText("2026년 11월 정산서가 없어요")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "집계하기" })).not.toBeInTheDocument();
  });

  it("행정 업무 메뉴에 멘토링 정산이 있다", async () => {
    mockApi();
    await renderRoute("/admin/administration/settlements?cohort=c12");
    const menu = await screen.findByRole("navigation", { name: "메뉴" });
    expect(within(menu).getByRole("link", { name: "멘토링 정산" })).toBeInTheDocument();
    // 계약 권한이 없으면 계약 메뉴는 숨는다
    expect(within(menu).queryByRole("link", { name: "계약" })).not.toBeInTheDocument();
  });
});

describe("정산서 패널·CSV (FE-22b·F105)", () => {
  function mockDetail() {
    const exports: string[] = [];
    server.use(
      // 고정 경로(export.csv)를 {settlement_id}보다 먼저
      http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/settlements/export.csv"), ({ request }) => {
        exports.push(`month${new URL(request.url).search}`);
        return new HttpResponse("﻿과정,기수\n", { headers: { "content-type": "text/csv; charset=utf-8" } });
      }),
      http.get(
        apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/settlements/{settlement_id}/export.csv"),
        ({ request, params }) => {
          exports.push(`${String(params.settlement_id)}${new URL(request.url).search}`);
          return new HttpResponse("﻿과정,기수\n", { headers: { "content-type": "text/csv; charset=utf-8" } });
        },
      ),
      http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/settlements/{settlement_id}"), ({ params }) =>
        HttpResponse.json({
          ...(params.settlement_id === "st2" ? LEE : KIM),
          items: [
            {
              session_id: "se1",
              request_id: "r1",
              session_starts_at: "2026-11-03T05:00:00Z",
              session_topic: "포트폴리오 리뷰",
              team_label: null,
              requester_name: "가수강",
              item_type: "SESSION",
              settlement_policy: "ACTUAL_DURATION",
              billable_minutes: 90,
              pay_unit: "HOURLY",
              pay_rate: 50000,
              amount: 75000,
              uncharged_overtime_minutes: 30,
            },
            {
              session_id: "se2",
              request_id: "r2",
              session_starts_at: "2026-11-17T05:00:00Z",
              session_topic: "이력서 첨삭",
              team_label: "알파",
              requester_name: "가수강",
              item_type: "NO_SHOW",
              settlement_policy: "ACTUAL_DURATION",
              billable_minutes: 0,
              pay_unit: "HOURLY",
              pay_rate: 25000,
              amount: 25000,
              uncharged_overtime_minutes: null,
            },
          ],
        }),
      ),
    );
    return exports;
  }

  beforeEach(() => {
    localStorage.clear();
    URL.createObjectURL = vi.fn<(obj: Blob | MediaSource) => string>(() => "blob:csv");
    URL.revokeObjectURL = vi.fn<(url: string) => void>();
  });

  it("행을 누르면 정산서 패널: 요약·명세(정산 기준·단가·노쇼·미차감 초과), 집계 중이면 [마감]", async () => {
    mockApi();
    mockDetail();
    const { router } = await renderRoute("/admin/administration/settlements?cohort=c12&month=2026-11");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "김멘토" }));
    await waitFor(() => expect(router.state.location.search).toMatchObject({ settlement: "st1" }));
    const panel = await screen.findByRole("dialog", { name: "김멘토 정산서" });
    expect(await within(panel).findByText("330,000원")).toBeInTheDocument();
    const items = within(panel).getByRole("list", { name: "명세" });
    expect(items).toHaveTextContent("가수강 · 1:1 · 포트폴리오 리뷰");
    expect(items).toHaveTextContent("실제 진행 시간 1시간 30분 · 50,000원/시간");
    expect(items).toHaveTextContent("미차감 초과 30분");
    expect(items).toHaveTextContent("알파 · 팀 · 이력서 첨삭");
    expect(items).toHaveTextContent("노쇼 1건 25,000원");
    // 정상 진행한 세션은 '진행 완료', 노쇼는 '노쇼' 배지
    const [done, noShow] = within(items).getAllByRole("listitem");
    expect(done).toHaveTextContent("진행 완료");
    expect(noShow).toHaveTextContent("노쇼");
    expect(noShow).not.toHaveTextContent("진행 완료");
    await user.click(within(panel).getByRole("button", { name: "마감" }));
    expect(await screen.findByRole("dialog", { name: "정산서 1개를 마감할까요?" })).toBeInTheDocument();
  });

  it("명세 항목을 누르면 같은 자리가 예약 패널로 바뀌고 ‹ 정산서로 돌아온다 (F110)", async () => {
    mockApi({ access: access([...ALL, "mentoring.request.read"]) });
    mockDetail();
    const reservation: AdminRequest = {
      id: "r1",
      status: "APPROVED",
      team_id: null,
      team_label: null,
      requester_id: "s1",
      requester_name: "가수강",
      mentor_id: "m1",
      mentor_display_name: "멘토K",
      mentor_headline: null,
      topic: "포트폴리오 리뷰",
      detail: "포트폴리오 구조를 봐 주세요",
      desired_times: ["2026-11-03T05:00:00Z"],
      duration: 60,
      reject_reason: null,
      rejected_at: null,
      cancel_reason: null,
      canceled_at: null,
      canceled_by: null,
      session: null,
      balance: { state: "USED", minutes: 60 },
      replaced_request_id: null,
      created_at: "2026-11-01T01:00:00Z",
      cohort_id: "c12",
      bootcamp_name: "백엔드 부트캠프",
      cohort_number: 12,
      requester_status: "ENROLLED",
      mentor_name: "김멘토",
    };
    server.use(
      http.get(apiUrl("/api/v1/admin/cohorts/{cohort_id}/mentoring/requests/{request_id}"), () =>
        HttpResponse.json(reservation),
      ),
    );
    const { router } = await renderRoute("/admin/administration/settlements?cohort=c12&month=2026-11&settlement=st1");
    const panel = await screen.findByRole("dialog", { name: "김멘토 정산서" });
    const user = userEvent.setup();
    await user.click(await within(panel).findByRole("button", { name: /가수강 · 1:1 예약 보기/ }));
    await waitFor(() => expect(router.state.location.search).toMatchObject({ settlement: "st1", request: "r1" }));
    expect(router.state.location.pathname).toBe("/admin/administration/settlements");
    const sheet = await screen.findByRole("dialog", { name: "포트폴리오 리뷰" });
    expect(within(sheet).getByRole("link", { name: "해당 메뉴로 이동" })).toHaveAttribute(
      "href",
      "/admin/mentoring/reservations?cohort=c12&request=r1",
    );
    await user.click(within(sheet).getByRole("button", { name: "정산서" }));
    expect(await screen.findByRole("dialog", { name: "김멘토 정산서" })).toBeInTheDocument();
    expect(router.state.location.search).not.toHaveProperty("request");
  });

  it("예약 조회 권한이 없으면 명세 항목은 누를 수 없다", async () => {
    mockApi();
    mockDetail();
    await renderRoute("/admin/administration/settlements?cohort=c12&month=2026-11&settlement=st1");
    const panel = await screen.findByRole("dialog", { name: "김멘토 정산서" });
    await within(panel).findByRole("list", { name: "명세" });
    expect(within(panel).queryByRole("button", { name: /예약 보기/ })).not.toBeInTheDocument();
  });

  it("마감한 정산서 패널은 [다시 열기]", async () => {
    mockApi();
    mockDetail();
    await renderRoute("/admin/administration/settlements?cohort=c12&month=2026-11&settlement=st2");
    const panel = await screen.findByRole("dialog", { name: "이멘토 정산서" });
    const user = userEvent.setup();
    await user.click(await within(panel).findByRole("button", { name: "다시 열기" }));
    expect(await screen.findByRole("dialog", { name: "정산서를 다시 열까요?" })).toBeInTheDocument();
  });

  it("CSV: 목록 머리는 기수·월 전체, 패널은 그 정산서. 고른 선택 열을 보내고 기억한다", async () => {
    mockApi();
    const exports = mockDetail();
    await renderRoute("/admin/administration/settlements?cohort=c12&month=2026-11");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "CSV 내보내기" }));
    let dialog = await screen.findByRole("dialog", { name: "CSV 내보내기" });
    await user.click(within(dialog).getByRole("checkbox", { name: "요약" }));
    await user.click(within(dialog).getByRole("checkbox", { name: "주제" }));
    await user.click(within(dialog).getByRole("button", { name: "내려받기" }));
    await waitFor(() => expect(exports).toEqual(["month?month=2026-11&columns=topic%2Csummary"]));
    expect(await screen.findByText("CSV를 내려받았어요")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "김멘토" }));
    const panel = await screen.findByRole("dialog", { name: "김멘토 정산서" });
    await user.click(await within(panel).findByRole("button", { name: "CSV" }));
    dialog = await screen.findByRole("dialog", { name: "CSV 내보내기" });
    expect(within(dialog).getByRole("checkbox", { name: "주제" })).toBeChecked(); // 마지막 선택 기억
    await user.click(within(dialog).getByRole("checkbox", { name: "주제" }));
    await user.click(within(dialog).getByRole("checkbox", { name: "요약" }));
    await user.click(within(dialog).getByRole("button", { name: "내려받기" }));
    await waitFor(() => expect(exports.at(-1)).toBe("st1"));
  });
});
