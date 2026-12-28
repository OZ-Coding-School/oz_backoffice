import {
  Activity,
  BadgeCheck,
  Bot,
  Building2,
  CalendarCheck,
  CalendarDays,
  FileSignature,
  FileText,
  GraduationCap,
  KeyRound,
  Layers,
  LayoutDashboard,
  LayoutGrid,
  LayoutTemplate,
  Network,
  MessageSquareText,
  Receipt,
  Server,
  Settings2,
  ShieldCheck,
  Send,
  SlidersHorizontal,
  UserCheck,
  UserRound,
  UserRoundCog,
  Users,
  Video,
  type LucideIcon,
} from "lucide-react";

import { DiscordIcon } from "@/components/icons/discord";
import { ZepIcon } from "@/components/icons/zep";

import { hasPermission, type StaffAccess } from "./api";

export interface StaffNavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  /** 이 권한 중 하나라도 있어야 보인다 (없으면 모두) */
  permissions?: string[];
  /** 최고 관리자만 보인다 (T66) */
  superAdmin?: boolean;
  /** 메뉴 배지 (대기 건수) */
  badge?: "approvals";
  /** 기수 단위 화면처럼 `to`와 주소가 다를 때 이 메뉴로 볼 주소 (F90) */
  match?: RegExp;
}

export interface StaffModule {
  key: string;
  /** 레일의 짧은 이름 */
  label: string;
  /** 모듈 메뉴 제목·위치 (없으면 label) */
  title?: string;
  /** 모듈 메뉴 제목 아래 설명 */
  description: string;
  icon: LucideIcon;
  items: StaffNavItem[];
}

/**
 * 운영진 모듈 (F3·F58): 만든 화면만 넣고 PR마다 모듈·메뉴를 더한다.
 */
const MODULES: StaffModule[] = [
  {
    key: "home",
    label: "홈",
    description: "운영진 홈",
    icon: LayoutGrid,
    items: [{ to: "/admin", label: "홈", icon: LayoutGrid }],
  },
  {
    key: "academy",
    label: "학사",
    description: "수강생·과정·기수·HRD 과정",
    icon: GraduationCap,
    // F73·F76: 수강생 / 과정·기수 / HRD 과정
    items: [
      {
        to: "/admin/academy/students",
        label: "수강생",
        icon: Users,
        permissions: ["academy.roster.read"],
      },
      {
        to: "/admin/academy/bootcamps",
        label: "과정·기수",
        icon: Layers,
        permissions: ["academy.bootcamp.read"],
      },
      {
        to: "/admin/academy/hrd",
        label: "HRD 과정",
        icon: FileText,
        permissions: ["academy.hrd.read"],
      },
    ],
  },
  {
    key: "attendance",
    label: "출결",
    description: "기수 단위",
    icon: ZepIcon,
    // F167: 실시간 현황 · 출결 정정 · 발송 이력 · 출결 설정 (화면 PR마다 더한다)
    items: [
      {
        to: "/admin/attendance/status",
        label: "실시간 현황",
        icon: Activity,
        permissions: ["attendance.monitor.read"],
        // 수강생 출결 상세는 실시간 현황에서 들어간다 (T93)
        match: /^\/admin\/attendance\/students\//,
      },
      {
        to: "/admin/attendance/deliveries",
        label: "발송 이력",
        icon: Send,
        permissions: ["attendance.delivery.read"],
      },
      {
        to: "/admin/attendance/settings",
        label: "출결 설정",
        icon: SlidersHorizontal,
        permissions: ["attendance.settings.read"],
      },
    ],
  },
  {
    key: "mentoring",
    label: "멘토링",
    description: "기수 단위",
    icon: Video,
    // F90·F108: 기수 단위 화면은 `/admin/mentoring/{메뉴}?cohort={기수}` (없으면 현재 기수를 붙인다)
    items: [
      {
        to: "/admin/mentoring/dashboard",
        label: "대시보드",
        icon: LayoutDashboard,
        permissions: ["mentoring.dashboard.read"],
      },
      {
        to: "/admin/mentoring/teams",
        label: "팀 멘토링",
        icon: Users,
        permissions: ["mentoring.team.read"],
      },
      {
        to: "/admin/mentoring/one-on-one",
        label: "1:1 멘토링",
        icon: UserRound,
        permissions: ["mentoring.request.read"],
      },
      {
        to: "/admin/mentoring/reservations",
        label: "예약 관리",
        icon: CalendarCheck,
        permissions: ["mentoring.request.read"],
      },
      {
        to: "/admin/mentoring/settings",
        label: "멘토링 설정",
        icon: SlidersHorizontal,
        permissions: ["mentoring.settings.read"],
      },
    ],
  },
  {
    key: "educators",
    label: "강사·멘토",
    description: "멘토",
    icon: UserRoundCog,
    // F79: 멘토 (계약·기수 배정은 18b·18c에서 더한다)
    items: [
      {
        to: "/admin/educators/mentors",
        label: "멘토",
        icon: UserRound,
        permissions: ["educator.mentor.read"],
      },
    ],
  },
  {
    key: "administration",
    label: "행정 업무",
    title: "행정 업무",
    description: "계약·정산",
    icon: FileSignature,
    // F83: 멘토·강사 계약, F104: 멘토링 정산 (다른 행정 메뉴는 범위 밖, F15)
    items: [
      {
        to: "/admin/administration/contracts",
        label: "계약",
        icon: FileText,
        permissions: ["educator.contract.read"],
      },
      {
        to: "/admin/administration/settlements",
        label: "멘토링 정산",
        icon: Receipt,
        permissions: ["mentoring.settlement.read"],
      },
    ],
  },
  {
    key: "discord",
    label: "디스코드",
    description: "서버·봇 작업·템플릿",
    icon: DiscordIcon,
    // G8·F118·F131: 서버·봇 작업·메시지 템플릿·서버 템플릿 (대시보드는 FD-7에서 더한다)
    items: [
      {
        to: "/admin/discord/guilds",
        label: "서버",
        icon: Server,
        permissions: ["discord.guild.read"],
      },
      {
        to: "/admin/discord/tasks",
        label: "봇 작업",
        icon: Bot,
        permissions: ["discord.task.read"],
      },
      {
        to: "/admin/discord/message-templates",
        label: "메시지 템플릿",
        icon: MessageSquareText,
        permissions: ["discord.message_template.read"],
      },
      {
        to: "/admin/discord/guild-templates",
        label: "서버 템플릿",
        icon: LayoutTemplate,
        permissions: ["discord.guild_template.read"],
      },
    ],
  },
  {
    key: "members",
    label: "회원",
    title: "회원 관리",
    description: "가입 승인·전체 회원",
    icon: ShieldCheck,
    items: [
      {
        to: "/admin/members/approvals",
        label: "가입 승인",
        icon: UserCheck,
        // 수강생 · 멘토·강사 · 운영진 탭 (A33·A86·F66). 배지는 세 탭 대기 합
        permissions: ["member.approval.read", "educator.contract.read", "staff.registration.read"],
        badge: "approvals",
      },
      {
        to: "/admin/members/users",
        label: "전체 회원",
        icon: UserRound,
        // 승인된 계정 조회·비활성화 (A94·F71)
        permissions: ["member.user.read"],
      },
    ],
  },
  {
    key: "org",
    label: "조직",
    title: "조직 설정",
    description: "부서·직위·직원·권한",
    icon: Building2,
    // F64·F69·F70: 부서·직위·직원·권한
    items: [
      {
        to: "/admin/org/departments",
        label: "부서",
        icon: Network,
        permissions: ["org.department.read"],
      },
      {
        to: "/admin/org/positions",
        label: "직위",
        icon: BadgeCheck,
        permissions: ["org.position.read"],
      },
      {
        to: "/admin/org/employees",
        label: "직원",
        icon: Users,
        // 직원 조회 또는 담당자 조회 (A83·A86·F67)
        permissions: ["org.employee.read", "staff.assignment.read"],
      },
      {
        to: "/admin/org/permissions",
        label: "권한",
        icon: KeyRound,
        permissions: ["access.role.read"],
      },
    ],
  },
  {
    key: "settings",
    label: "설정",
    description: "백오피스 전체",
    icon: Settings2,
    // F72: 추가는 mentoring.settings.manage
    items: [
      {
        to: "/admin/settings/holidays",
        label: "공휴일",
        icon: CalendarDays,
        permissions: ["mentoring.settings.read"],
      },
      // T66: 외부 연결 6개의 상태·최근 성공/실패
      { to: "/admin/settings/integrations", label: "외부 연결", icon: SlidersHorizontal, superAdmin: true },
    ],
  },
];

/** 권한으로 거른 모듈 (메뉴가 하나도 없는 모듈은 뺀다, F17) */
export function staffModules(
  access: Pick<StaffAccess, "permissions"> & Partial<Pick<StaffAccess, "is_super_admin">>,
): StaffModule[] {
  return MODULES.map((m) => ({
    ...m,
    items: m.items.filter((item) =>
      item.superAdmin
        ? !!access.is_super_admin
        : !item.permissions || item.permissions.some((code) => hasPermission(access, code)),
    ),
  })).filter((m) => m.items.length > 0);
}

/** 지금 주소의 모듈·메뉴: 가장 길게 맞는 메뉴 (하위 경로 포함) */
export function currentStaffNav(
  modules: readonly StaffModule[],
  pathname: string,
): { module: StaffModule; item: StaffNavItem } | undefined {
  let best: { module: StaffModule; item: StaffNavItem } | undefined;
  for (const module of modules)
    for (const item of module.items) {
      const match = pathname === item.to || pathname.startsWith(`${item.to}/`) || !!item.match?.test(pathname);
      if (match && (!best || item.to.length > best.item.to.length)) best = { module, item };
    }
  return best;
}
