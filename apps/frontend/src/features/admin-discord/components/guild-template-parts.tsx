import { Badge } from "@/components/ui/badge";

import { OVERWRITE_LABELS, type OverwriteValue } from "../api";
import { overwriteRole, type GuildTemplateContent } from "../guild-templates";
import { splitBody } from "../message-templates";

/** 범위 배지: 공통 회색 · 과정 보라 (메시지 템플릿과 같은 색) */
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
