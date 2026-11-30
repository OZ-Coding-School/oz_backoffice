import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { makeMe, mockSignedIn, resetAuth } from "@/features/auth/test-utils";
import { apiUrl, errorBody } from "@/mocks/api";
import { server } from "@/mocks/node";
import { renderRoute } from "@/test/render";

import { makeRequest, mockBalances, mockRequestDetail } from "@/features/requests/test-utils";

import type { MentoringSession } from "./api";
import { makeCompleted, makeSession, mockArtifacts, mockSessionDetail } from "./test-utils";

beforeEach(() => {
  resetAuth();
  mockSignedIn(makeMe());
  mockBalances();
});

/** 세션이 연결된 예약 상세를 연다 (F103): 신청(주제는 세션 주제)과 세션을 함께 모킹 */
async function openSession(session: MentoringSession) {
  mockSessionDetail(session);
  mockRequestDetail(
    makeRequest({
      id: session.request_id,
      status: session.status === "CANCELED" ? "CANCELED" : "APPROVED",
      topic: session.topic,
      team_id: session.team_id,
      team_label: session.team_label,
      session: {
        id: session.id,
        starts_at: session.starts_at,
        ends_at: session.ends_at,
        status: session.status,
        recorded: session.recorded_at !== null,
      },
    }),
  );
  return renderRoute(`/mentoring/reservations/${session.request_id}`);
}

afterEach(() => {
  vi.unstubAllGlobals();
});

const CANCELED = makeSession({
  id: "s5",
  status: "CANCELED",
  title: "정멘토 멘토링 1회차",
  topic: "이력서 첨삭",
  cancel_reason: "개인 일정으로 참석이 어려워요",
  canceled_at: "2026-11-04T23:10:00Z",
  canceled_by: "REQUESTER",
  balance: { state: "RETURNED", minutes: 60 },
  google_meet_url: null,
});

describe("예약 상세 · 세션 탭 (F33·F34·F103)", () => {
  it("예정: 세션 탭이 먼저, Meet 입장(새 창)과 신청 내용 탭, 차감 예정을 보여 주고 실제 진행·멘토 기록은 없다", async () => {
    await openSession(makeSession());
    expect(await screen.findByRole("heading", { level: 1, name: "포트폴리오 리뷰와 README 구성" })).toBeInTheDocument();
    const meet = await screen.findByRole("link", { name: "Meet 입장" });
    expect(meet).toHaveAttribute("href", "https://meet.google.com/abc-defg-hij");
    expect(meet).toHaveAttribute("target", "_blank");
    expect(meet).toHaveAttribute("rel", "noopener noreferrer");
    const tabs = screen.getByRole("navigation", { name: "예약 상세" });
    expect(within(tabs).getByRole("link", { name: "세션" })).toHaveAttribute("aria-current", "page");
    expect(within(tabs).getByRole("link", { name: "신청 내용" })).toHaveAttribute(
      "href",
      "/mentoring/reservations/r1?tab=request",
    );
    expect(screen.getByText("11/20(금) 14:00 ~ 15:00")).toBeInTheDocument();
    expect(screen.getByText("차감 예정 1시간")).toBeInTheDocument();
    expect(screen.queryByText("실제 진행")).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "멘토 기록" })).not.toBeInTheDocument();
    expect(screen.queryByText("신청 정보")).not.toBeInTheDocument();
  });

  it("Meet 링크가 아직 없으면 Meet 입장이 없다", async () => {
    await openSession(makeSession({ google_meet_url: null }));
    expect(await screen.findByRole("link", { name: "신청 내용" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Meet 입장" })).not.toBeInTheDocument();
  });

  it("완료: 실제 진행·진행 시간·차감과 멘토 기록(마크다운)을 보여 주고 Meet 입장은 없다", async () => {
    mockArtifacts([]);
    await openSession(makeCompleted({ google_meet_url: "https://meet.google.com/x" }));
    expect(await screen.findByRole("heading", { level: 1, name: "README 구성" })).toBeInTheDocument();
    expect(await screen.findByText("10:02 ~ 11:01")).toBeInTheDocument();
    expect(screen.getByText("Meet 기록 59분")).toBeInTheDocument();
    expect(screen.getByText("1시간 차감 · 추가 차감 없음")).toBeInTheDocument();
    const record = screen.getByRole("region", { name: "멘토 기록" });
    expect(within(record).getByText("11/16 11:20 제출")).toBeInTheDocument();
    expect(within(record).getByText("README 구성")).toBeInTheDocument();
    expect(within(record).getByRole("heading", { name: "오늘 다룬 것" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Meet 입장" })).not.toBeInTheDocument();
  });

  it("취소: 취소 안내를 보여 준다", async () => {
    await openSession(CANCELED);
    expect(
      await screen.findByText("취소 사유 · 개인 일정으로 참석이 어려워요 (11/05 08:10 본인 취소, 시간 돌려받음)"),
    ).toBeInTheDocument();
    expect(screen.getByText("시간 돌려받음")).toBeInTheDocument();
  });

  it("볼 수 없는 예약은 찾을 수 없다고 알려 준다", async () => {
    server.use(
      http.get(apiUrl("/api/v1/mentoring/requests/{request_id}"), () =>
        HttpResponse.json(errorBody("request_not_found"), { status: 404 }),
      ),
    );
    await renderRoute("/mentoring/reservations/nope");
    expect(await screen.findByRole("heading", { name: "예약을 찾을 수 없어요" })).toBeInTheDocument();
  });
});

describe("예약 상세 [채팅] (F41)", () => {
  it("그 세션의 방이 있으면 바로 그 방으로, 없으면 버튼이 없다", async () => {
    server.use(
      http.get(apiUrl("/api/v1/me/mentoring/chat/threads"), () =>
        HttpResponse.json({
          items: [
            { ...THREAD_BASE, id: "th-other", mentor_id: "m9" },
            { ...THREAD_BASE, id: "th-mine" },
          ],
          total: 2,
          limit: 50,
          offset: 0,
        }),
      ),
    );
    await openSession(makeSession());
    await waitFor(() => expect(chatLinks()).toHaveLength(1));
    expect(chatLinks()[0]).toHaveAttribute("href", "/mentoring/chat/th-mine");
  });

  it("방이 없으면 [채팅]을 숨긴다", async () => {
    await openSession(makeSession());
    expect(await screen.findByRole("link", { name: "신청 내용" })).toBeInTheDocument();
    expect(chatLinks()).toEqual([]);
  });
});

const THREAD_BASE = {
  kind: "DIRECT" as const,
  cohort_id: "c12",
  student_id: "st12",
  student_name: "가수강",
  team_id: null,
  team_label: null,
  mentor_id: "m1",
  mentor_display_name: "멘토K",
  last_message_at: null,
  last_message: null,
  unread_count: 0,
};

/** 메뉴의 '채팅'(/mentoring/chat)을 빼고 방으로 가는 [채팅]만 */
function chatLinks(): HTMLElement[] {
  return screen
    .queryAllByRole("link", { name: "채팅" })
    .filter((a) => a.getAttribute("href")?.startsWith("/mentoring/chat/"));
}
