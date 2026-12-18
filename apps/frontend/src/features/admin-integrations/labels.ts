import airtableLogo from "./logos/airtable.svg";
import discordLogo from "./logos/discord.svg";
import govEmblem from "./logos/gov-emblem.svg";
import googleLogo from "./logos/google.svg";
import slackLogo from "./logos/slack.svg";

import type { IntegrationItem, IntegrationKind, IntegrationState } from "./api";

export interface FeatureGroup {
  /** 메뉴 묶음 (출결, 디스코드 관리 …) */
  group: string;
  items: string[];
}

export interface IntegrationMeta {
  name: string;
  /** 이름 아래 역할 (Discord는 서버 수를 덧붙인다) */
  role: string;
  logo: string;
  /** 이 연결을 쓰는 기능 (Figma `외부 연결 (FA-2 2차 초안)`) */
  features: FeatureGroup[];
}

/** 카드 순서와 이름·역할·기능 (T66 ①) */
export const INTEGRATIONS: Record<IntegrationKind, IntegrationMeta> = {
  slack: {
    name: "Slack 봇",
    role: "ZEP 로그 받기 · 운영진 알림",
    logo: slackLogo,
    features: [{ group: "출결", items: ["ZEP 로그 받기", "운영진 알림", "알림 버튼·사유 창"] }],
  },
  discord: {
    name: "Discord 봇",
    role: "출결·디스코드 관리 공용",
    logo: discordLogo,
    features: [
      { group: "출결", items: ["수강생 DM", "시험 DM", "서버 멤버 조회"] },
      {
        group: "디스코드 관리",
        items: ["서버 연결·봇 점검", "채널·역할 관리", "역할부여 자동화", "예약 메시지", "서버 템플릿 적용"],
      },
    ],
  },
  hrd: {
    name: "HRD-Net",
    role: "출결 API · 5분마다 조회",
    logo: govEmblem,
    features: [{ group: "출결", items: ["공식 출결 조회", "06:00 재조회", "정정 반영 확인"] }],
  },
  google: {
    name: "Google Workspace",
    role: "서비스 계정 위임 · 메일·Meet·Drive",
    logo: googleLogo,
    features: [
      { group: "회원", items: ["가입 인증 메일", "승인 알림 메일", "비밀번호 재설정 메일"] },
      { group: "멘토링", items: ["Meet 공간 만들기", "Meet 이벤트 받기", "녹화·전사 정리"] },
    ],
  },
  airtable: {
    name: "Airtable",
    role: "명단 Base · CRM 모집 Base",
    logo: airtableLogo,
    features: [
      { group: "학사", items: ["명단 동기화", "과정-기수 동기화"] },
      { group: "디스코드 관리", items: ["베이스캠프 역할부여(CRM 체크)"] },
    ],
  },
  data_go_kr: {
    name: "공공데이터포털",
    role: "특일 정보 API · 매일 03:00",
    logo: govEmblem,
    features: [
      { group: "설정", items: ["공휴일"] },
      { group: "멘토링", items: ["신청 가능 시간"] },
      { group: "출결", items: ["감시일 계산"] },
    ],
  },
};

export const STATE_BADGE: Record<
  IntegrationState,
  { label: string; variant: "success" | "warning" | "destructive" | "secondary" | "info" }
> = {
  connected: { label: "정상", variant: "success" },
  warning: { label: "확인 필요", variant: "warning" },
  error: { label: "오류", variant: "destructive" },
  not_configured: { label: "설정 안 됨", variant: "secondary" },
  test_mode: { label: "시험 모드", variant: "info" },
};

/** 확인이 필요한 카드 (머리의 'N개 확인 필요') */
export function needsAttention(item: Pick<IntegrationItem, "state">): boolean {
  return item.state === "error" || item.state === "warning" || item.state === "not_configured";
}

const ERROR_TEXT: Record<string, string> = {
  timeout: "응답 없음 (timeout)",
  network_error: "연결할 수 없음",
  rate_limited: "호출 한도 초과 (429)",
  ratelimited: "호출 한도 초과 (429)",
  invalid_auth: "토큰이 올바르지 않음",
  not_authed: "토큰 없음",
  token_revoked: "토큰이 폐기됨",
  token_expired: "토큰이 만료됨",
  account_inactive: "봇 계정 비활성",
  missing_scope: "권한 범위 부족",
  invalid_response: "응답 형식이 다름",
  delegation_failed: "위임 권한 없음",
  workspace_mismatch: "설정한 워크스페이스와 다름",
  no_target: "확인할 진행 중 기수 없음",
  course_not_found: "진행 중 기수의 회차가 HRD에 없음",
  request_failed: "조회 실패",
  check_failed: "점검 중 오류",
  service_unavailable: "서비스 이용 불가",
  internal_error: "서버 오류",
  fatal_error: "서버 오류",
  request_timeout: "응답 없음 (timeout)",
};

/** 사유 코드 → 화면 문구 (예: `http_403` → "권한 없음 (403)") */
export function errorText(code: string): string {
  const known = ERROR_TEXT[code];
  if (known) return known;
  const http = /^http_(\d{3})$/.exec(code);
  if (http) {
    const status = Number(http[1]);
    if (status === 401) return "인증 실패 (401)";
    if (status === 403) return "권한 없음 (403)";
    if (status >= 500) return `서버 오류 (${status})`;
    return `HTTP ${status}`;
  }
  const result = /^result_(\w+)$/.exec(code);
  if (result) return `API 오류 (resultCode ${result[1]})`;
  return code;
}
