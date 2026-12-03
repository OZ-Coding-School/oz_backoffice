import { useId, useState } from "react";
import { toast } from "sonner";

import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { errorText } from "@/features/admin-org/text";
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
  size?: "sm" | "md";
}) {
  const box = {
    sm: "size-8 rounded-lg text-caption",
    md: "size-12 rounded-xl text-body-strong",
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

/** 채널·역할 삭제 확인: 이름을 똑같이 입력해야 [삭제]가 켜진다 (백엔드도 이름을 확인, 422 `confirm_mismatch`) */
export function NameConfirmDialog({
  title,
  description,
  name,
  onConfirm,
  onClose,
  onDeleted,
}: {
  title: string;
  description: string;
  name: string;
  onConfirm: (confirm: string) => Promise<unknown>;
  onClose: () => void;
  onDeleted: () => void;
}) {
  const id = useId();
  const [confirm, setConfirm] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const submit = async () => {
    setError(null);
    setPending(true);
    try {
      await onConfirm(confirm);
      toast.success(`${name}을(를) 삭제했어요`);
      onDeleted();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setPending(false);
    }
  };
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent className="flex max-w-120 flex-col gap-4 p-6">
        <DialogTitle className="text-h2 text-foreground">{title}</DialogTitle>
        <DialogDescription className="text-body text-muted-foreground">{description}</DialogDescription>
        <div className="flex flex-col gap-2">
          <label htmlFor={`${id}-confirm`} className="text-body text-foreground">
            확인을 위해 <span className="text-body-strong">{name}</span>을(를) 입력하세요
          </label>
          <Input id={`${id}-confirm`} value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="off" />
        </div>
        {error ? <Alert variant="error" title={error} /> : null}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            취소
          </Button>
          <Button variant="destructive" disabled={confirm !== name || pending} onClick={() => void submit()}>
            삭제
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
