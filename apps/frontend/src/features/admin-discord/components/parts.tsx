import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

import { GUILD_TYPE_LABELS, type DiscordGuild, type DiscordGuildType } from "../api";

/** 아이콘이 없을 때 보일 글자: '[OZ] 헬스케어'처럼 기호로 시작해도 첫 글자·숫자 */
function initial(name: string): string {
  return /[\p{L}\p{N}]/u.exec(name)?.[0]?.toUpperCase() ?? "?";
}

/** 서버 아이콘 (없으면 이름 첫 글자) */
export function GuildAvatar({
  guild,
  size = "md",
}: {
  guild: Pick<DiscordGuild, "name" | "icon_url">;
  size?: "sm" | "md" | "lg";
}) {
  const box = {
    sm: "size-8 rounded-lg text-caption",
    md: "size-12 rounded-xl text-body-strong",
    lg: "size-14 rounded-2xl text-h2 ring-4 ring-card",
  }[size];
  return guild.icon_url ? (
    <img src={guild.icon_url} alt="" className={cn("shrink-0 object-cover", box)} />
  ) : (
    <span
      aria-hidden
      className={cn("inline-flex shrink-0 items-center justify-center bg-muted text-muted-foreground", box)}
    >
      {initial(guild.name)}
    </span>
  );
}

const TYPE_VARIANT = { COHORT: "info", ALUMNI: "violet" } as const;

/** 서버 종류 배지: 기수 파랑 · 수료생·취업지원 보라 */
export function GuildTypeBadge({ type }: { type: DiscordGuildType }) {
  return <Badge variant={TYPE_VARIANT[type]}>{GUILD_TYPE_LABELS[type]}</Badge>;
}

/** 서버 연결 상태 (F97 진한 상태 배지) */
export function LinkBadge({ linked }: { linked: boolean }) {
  return <Badge variant={linked ? "success" : "secondary"}>{linked ? "연결됨" : "미연결"}</Badge>;
}
