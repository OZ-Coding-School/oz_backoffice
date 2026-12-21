import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { PanelHead, PanelRow, PanelSection } from "@/components/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";

import { errorMessage } from "../labels";
import { discordMembersQuery, useSaveRosterLink, type StudentHeader } from "../student-api";

const NONE = "__none__";

/** 외부 연동 수정 패널: ZEP 닉네임 · Discord · 일시 감시 제외. HRD 훈련생 ID는 보기만 (T50) */
export function LinkSheet({
  open,
  cohortId,
  cohortName,
  student,
  onClose,
}: {
  open: boolean;
  cohortId: string;
  cohortName: string;
  student: StudentHeader;
  onClose: () => void;
}) {
  return (
    <Sheet open={open} onOpenChange={(next) => !next && onClose()}>
      <SheetContent aria-describedby={undefined}>
        <PanelHead title="외부 연동 수정" description={`${student.name} · ${cohortName}`} onClose={onClose} />
        {open ? <LinkForm cohortId={cohortId} student={student} onClose={onClose} /> : null}
      </SheetContent>
    </Sheet>
  );
}

function LinkForm({
  cohortId,
  student: s,
  onClose,
}: {
  cohortId: string;
  student: StudentHeader;
  onClose: () => void;
}) {
  const members = useQuery(discordMembersQuery(cohortId));
  const [nickname, setNickname] = useState(s.zep_nickname ?? "");
  const [discord, setDiscord] = useState(s.discord_user_id ?? "");
  const [paused, setPaused] = useState(!!s.paused_from);
  const [from, setFrom] = useState(s.paused_from ?? "");
  const [until, setUntil] = useState(s.paused_until ?? "");
  const [reason, setReason] = useState(s.pause_reason ?? "");
  const [error, setError] = useState<string | null>(null);
  const save = useSaveRosterLink(cohortId, s.student_id);
  const nicknameChanged = nickname.trim() !== (s.zep_nickname ?? "");
  const memberList = members.data?.items ?? [];
  const inList = !discord || memberList.some((m) => m.id === discord);

  const submit = () => {
    setError(null);
    if (paused && !from) return setError("감시에서 뺄 시작 날짜를 골라 주세요.");
    if (paused && until && until < from) return setError("끝 날짜는 시작 날짜보다 앞설 수 없어요.");
    if (paused && !reason.trim()) return setError("감시에서 빼는 사유를 적어 주세요.");
    save.mutate(
      {
        zep_nickname: nickname.trim() || null,
        discord_user_id: discord.trim() || null,
        paused_from: paused ? from : null,
        paused_until: paused ? until || null : null,
        pause_reason: paused ? reason.trim() || null : null,
      },
      {
        onSuccess: () => {
          toast.success("외부 연동 정보를 저장했어요");
          onClose();
        },
        onError: (e) =>
          setError(
            errorMessage(e instanceof ApiError ? e.code : undefined, "저장하지 못했어요. 잠시 후 다시 시도해 주세요."),
          ),
      },
    );
  };

  return (
    <>
      <div className="flex flex-1 flex-col gap-4 overflow-y-auto bg-muted/40 p-5">
        <PanelSection title="ZEP">
          <PanelRow
            label="닉네임"
            htmlFor="link-zep"
            help="과정코드_기수_이름으로 자동 저장해요. 직접 고치면 '수동'으로 저장되고 자동으로 다시 바꾸지 않아요."
          >
            <span className="flex items-center gap-2">
              <Input id="link-zep" value={nickname} onChange={(e) => setNickname(e.target.value)} maxLength={100} />
              <Badge variant="secondary">
                {nicknameChanged ? "수동" : s.zep_nickname_source === "auto" ? "자동" : "수동"}
              </Badge>
            </span>
          </PanelRow>
        </PanelSection>
        <PanelSection title="Discord">
          {members.isSuccess ? (
            <PanelRow
              label="멤버"
              help="기수 디스코드 서버의 멤버에서 골라요. 다른 수강생에게 연결된 멤버는 고를 수 없어요."
            >
              <Select value={discord || NONE} onValueChange={(v) => setDiscord(v === NONE ? "" : v)}>
                <SelectTrigger aria-label="Discord 멤버">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={NONE}>연결 안 함</SelectItem>
                  {!inList ? <SelectItem value={discord}>ID {discord}</SelectItem> : null}
                  {memberList.map((m) => (
                    <SelectItem key={m.id} value={m.id} disabled={!!m.student_id && m.student_id !== s.student_id}>
                      {m.name} (@{m.username})
                      {m.student_name && m.student_id !== s.student_id ? ` · ${m.student_name}` : ""}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </PanelRow>
          ) : (
            <PanelRow
              label="사용자 ID"
              htmlFor="link-discord"
              help="기수 디스코드 서버를 불러오지 못해 ID를 직접 적어요."
            >
              <Input
                id="link-discord"
                value={discord}
                inputMode="numeric"
                onChange={(e) => setDiscord(e.target.value.replace(/\D/g, ""))}
                maxLength={20}
              />
            </PanelRow>
          )}
        </PanelSection>
        <PanelSection title="일시 감시 제외">
          <label className="flex items-center justify-between gap-3">
            <span className="text-body text-foreground">감시에서 잠시 빼기</span>
            <Switch checked={paused} onCheckedChange={setPaused} aria-label="감시에서 잠시 빼기" />
          </label>
          {paused ? (
            <>
              <PanelRow label="기간" help="끝 날짜를 비우면 다시 켤 때까지 빠져요.">
                <span className="flex items-center gap-2">
                  <Input type="date" aria-label="시작 날짜" value={from} onChange={(e) => setFrom(e.target.value)} />
                  <span className="text-muted-foreground">~</span>
                  <Input type="date" aria-label="끝 날짜" value={until} onChange={(e) => setUntil(e.target.value)} />
                </span>
              </PanelRow>
              <PanelRow label="사유 (필수)" top>
                <Textarea
                  aria-label="감시 제외 사유"
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  rows={2}
                  maxLength={200}
                />
              </PanelRow>
            </>
          ) : null}
        </PanelSection>
        <PanelSection title="HRD-Net">
          <PanelRow label="훈련생 ID" help="명단 동기화가 Airtable 고유 ID로 채워요. 여기서는 고칠 수 없어요.">
            {s.hrd_trainee_id ?? "없음"}
            <Badge variant={s.hrd_trainee_id ? "success" : "warning"} className="ml-2">
              {s.hrd_trainee_id ? "연결됨" : "미연결"}
            </Badge>
          </PanelRow>
        </PanelSection>
        {error ? (
          <p role="alert" className="text-caption text-destructive-text">
            {error}
          </p>
        ) : null}
      </div>
      <div className="flex items-center justify-end gap-2 border-t border-border bg-card px-5 py-3">
        <Button variant="outline" onClick={onClose} disabled={save.isPending}>
          취소
        </Button>
        <Button onClick={submit} disabled={save.isPending}>
          저장
        </Button>
      </div>
    </>
  );
}
