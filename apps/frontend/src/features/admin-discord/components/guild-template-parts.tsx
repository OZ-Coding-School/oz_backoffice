import { Link } from "@tanstack/react-router";

import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

import { OVERWRITE_LABELS, type OverwriteValue } from "../api";
import { overwriteRole, TEMPLATE_KIND_LABELS, type GuildTemplateContent, type TemplateKind } from "../guild-templates";
import { splitBody } from "../message-templates";
import type { GuildTemplatesSearch, GuildTemplateTab } from "./guild-templates-page";

/** 범위 배지: 공통 회색 · 과정 보라 (메시지 템플릿과 같은 색) */
/** 템플릿 유형 배지 색 (F162): 유형마다 다른 색 */
const KIND_VARIANT = {
  BASIC: "secondary",
  LEVEL: "info",
  PROJECT: "violet",
  STUDY: "success",
  GROUP: "warning",
} as const satisfies Record<TemplateKind, string>;

/** 템플릿 유형 배지 (F162) */
export function GuildTemplateKindBadge({ kind }: { kind: TemplateKind }) {
  return <Badge variant={KIND_VARIANT[kind]}>{TEMPLATE_KIND_LABELS[kind]}</Badge>;
}

export function GuildTemplateScopeBadge({ bootcampId }: { bootcampId: string | null }) {
  return bootcampId ? <Badge variant="violet">과정</Badge> : <Badge variant="secondary">공통</Badge>;
}

/** 이름·주제: 변수 `{기수}`는 보라 칩 (G18) */
export function TemplateText({ text, className }: { text: string; className?: string }) {
  return (
    <span className={className}>
      {splitBody(text).map((p, i) =>
        p.variable ? (
          <span
            key={i}
            className="mx-0.5 rounded-md bg-primary/12 px-1.5 py-0.5 text-caption text-primary-text ring-1 ring-primary/25 ring-inset"
          >
            {p.text}
          </span>
        ) : (
          <span key={i}>{p.text}</span>
        ),
      )}
    </span>
  );
}

export function RoleDot({ color }: { color: string | null }) {
  return (
    <span
      aria-hidden
      className="size-3 shrink-0 rounded-full bg-muted-foreground/50"
      // 역할 색은 Discord 값이라 토큰이 아니다
      style={color ? { backgroundColor: color } : undefined}
    />
  );
}

/** 채널 권한의 역할 이름: 템플릿 역할 · @everyone · 서버에 있는 역할 */
export function OverwriteRoleName({ content, role }: { content: GuildTemplateContent; role: string }) {
  const r = overwriteRole(content, role);
  if (r.kind === "everyone") return <span className="text-foreground">@everyone</span>;
  if (r.kind === "template") {
    return (
      <span className="flex min-w-0 items-center gap-2">
        <RoleDot color={r.role.color ?? null} />
        <TemplateText text={r.role.name} className="truncate" />
      </span>
    );
  }
  if (r.kind === "group") {
    return (
      <span className="flex min-w-0 items-center gap-2">
        <span className="truncate">{r.roleKind ? `같은 그룹의 ${r.roleKind} 역할` : "같은 그룹의 그룹 역할"}</span>
        <Badge variant="info">그룹 역할</Badge>
      </span>
    );
  }
  return (
    <span className="flex min-w-0 items-center gap-2">
      <span className="truncate">{r.name}</span>
      <Badge variant="outline">서버 역할</Badge>
    </span>
  );
}

export function OverwriteBadge({ value }: { value: OverwriteValue }) {
  const variant = value === "allow" ? "success" : value === "deny" ? "destructive" : "secondary";
  return <Badge variant={variant}>{OVERWRITE_LABELS[value]}</Badge>;
}

/** 패널 탭: 정보 · 역할 N · 채널 N (주소 `tab`, 조회·수정 같은 자리) */
export function TemplateTabs({
  search,
  counts,
}: {
  search: GuildTemplatesSearch;
  counts: { roles: number; channels: number };
}) {
  const tabs: { value: GuildTemplateTab | undefined; label: string; n?: number }[] = [
    { value: undefined, label: "정보" },
    { value: "roles", label: "역할", n: counts.roles },
    { value: "channels", label: "채널", n: counts.channels },
  ];
  return (
    <nav aria-label="템플릿 패널" className="border-b border-border px-6">
      <ul className="flex gap-1">
        {tabs.map((tab) => (
          <li key={tab.label}>
            <Link
              to="/admin/discord/guild-templates"
              search={{ ...search, tab: tab.value }}
              aria-current={search.tab === tab.value ? "page" : undefined}
              className={cn(
                "-mb-px inline-flex h-10 items-center gap-1.5 border-b-2 px-3 text-body outline-none focus-visible:ring-2 focus-visible:ring-ring",
                search.tab === tab.value
                  ? "border-primary text-primary-text"
                  : "border-transparent text-muted-foreground hover:text-foreground",
              )}
            >
              {tab.label}
              {tab.n !== undefined ? <span>{tab.n}</span> : null}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}

/** 채널 트리의 섹션 머리 (F149): 공통 / 그룹마다 */
export function TreeSectionLabel({ children }: { children: string }) {
  return <p className="px-2 pt-1 pb-1 text-caption font-semibold text-muted-foreground">{children}</p>;
}
