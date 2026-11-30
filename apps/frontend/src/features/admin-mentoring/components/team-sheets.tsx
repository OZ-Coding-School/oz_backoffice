import { useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { PanelHead, PanelRow, PanelSection } from "@/components/panel";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { formatMinutes } from "@/lib/datetime";

import { useAddMember, useAdjustAccount, useChangeValidity, useUpdateTeam } from "../team-detail-api";
import { cohortMentorsQuery, unassignedQuery, type AdminTeam } from "../teams-api";

const NAME_MAX = 30;
const REASON_MAX = 100;

const ERRORS: Record<string, string> = {
  mentor_not_assigned: "이 기수에 활성 배정된 멘토만 팀을 맡을 수 있어요.",
  student_not_enrolled: "수강 중인 수강생만 팀에 넣을 수 있어요.",
  student_in_other_team: "이미 다른 팀에 속한 수강생이 있어요. 목록을 새로 불러와 주세요.",
  invalid_balance_minutes: "조정 시간은 1시간 단위로 적어 주세요.",
  insufficient_balance: "남은 시간보다 많이 차감할 수 없어요.",
  balance_account_expired: "사용 기간이 끝난 계좌는 차감만 할 수 있어요. 기간을 먼저 늘려 주세요.",
  invalid_balance_reason: "사유를 다시 확인해 주세요.",
  invalid_balance_validity: "사용 기간의 시작일이 종료일보다 앞이어야 해요.",
  balance_validity_outside_cohort: "사용 기간은 기수 기간 안이어야 해요.",
};

function messageOf(e: unknown, fallback: string): string {
  const code = e instanceof ApiError ? e.code : undefined;
  return (code && ERRORS[code]) ?? fallback;
}

function newKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random()}`;
}

function Footer({ submitLabel, pending, onCancel }: { submitLabel: string; pending: boolean; onCancel: () => void }) {
  return (
    <div className="flex justify-end gap-2 border-t border-border px-6 py-3">
      <Button type="button" variant="outline" onClick={onCancel}>
        취소
      </Button>
      <Button type="submit" disabled={pending}>
        {submitLabel}
      </Button>
    </div>
  );
}

/** 팀 수정 패널 (F99): 이름 · 담당 멘토(활성 배정). 멘토를 바꾸면 팀 대기 신청은 자동 취소 (A42) */
export function EditTeamSheet({
  team,
  cohortId,
  cohortTitle,
  onClose,
}: {
  team: AdminTeam;
  cohortId: string;
  cohortTitle: string;
  onClose: () => void;
}) {
  const id = useId();
  const mentors = useQuery(cohortMentorsQuery(cohortId));
  const update = useUpdateTeam(cohortId, team.id);
  const [name, setName] = useState(team.name ?? "");
  const [mentorId, setMentorId] = useState(team.mentor.mentor_id);
  const [error, setError] = useState<string | null>(null);
  const active = (mentors.data ?? []).filter((a) => a.is_active);
  // 지금 담당 멘토가 배정 종료됐어도 고른 값으로 보이게
  const options = active.some((a) => a.mentor_id === team.mentor.mentor_id)
    ? active
    : [
        {
          mentor_id: team.mentor.mentor_id,
          mentor_name: team.mentor.name,
          mentor_display_name: team.mentor.display_name,
        },
        ...active,
      ];
  const mentorChanged = mentorId !== team.mentor.mentor_id;

  const submit = async () => {
    setError(null);
    const body: { name?: string | null; mentor_id?: string } = {};
    const trimmed = name.trim() || null;
    if (trimmed !== team.name) body.name = trimmed;
    if (mentorChanged) body.mentor_id = mentorId;
    if (Object.keys(body).length === 0) {
      onClose();
      return;
    }
    try {
      const res = await update.mutateAsync(body);
      toast.success(
        res.canceled_pending_requests > 0
          ? `팀을 수정했어요. 대기 중인 팀 예약 ${res.canceled_pending_requests}건을 취소했어요`
          : "팀을 수정했어요",
      );
      onClose();
    } catch (e) {
      setError(messageOf(e, "수정하지 못했어요. 잠시 후 다시 시도해 주세요."));
    }
  };

  return (
    <Sheet open onOpenChange={(open) => (open ? undefined : onClose())}>
      <SheetContent aria-describedby={undefined} className="w-120">
        <PanelHead title={`${team.label} 수정`} description={cohortTitle} onClose={onClose} />
        <form
          aria-label="팀 수정"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            void submit();
          }}
          className="flex min-h-0 flex-1 flex-col"
        >
          <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-6">
            <PanelSection title="팀">
              <PanelRow label="이름" htmlFor={`${id}-name`} help={`비우면 '${team.team_number}팀'으로 불러요.`}>
                <Input
                  id={`${id}-name`}
                  maxLength={NAME_MAX}
                  placeholder={`${team.team_number}팀`}
                  className="font-normal"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              </PanelRow>
              <PanelRow label="담당 멘토" help="이 기수에 활성 배정된 멘토만 고를 수 있어요.">
                {mentors.isPending ? (
                  <Spinner />
                ) : (
                  <Select value={mentorId} onValueChange={setMentorId}>
                    <SelectTrigger aria-label="담당 멘토" className="font-normal">
                      <SelectValue placeholder="멘토 고르기" />
                    </SelectTrigger>
                    <SelectContent>
                      {options.map((a) => (
                        <SelectItem key={a.mentor_id} value={a.mentor_id}>
                          {a.mentor_display_name !== a.mentor_name
                            ? `${a.mentor_display_name} (${a.mentor_name})`
                            : a.mentor_name}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                )}
              </PanelRow>
            </PanelSection>
            {mentorChanged && team.pending_request_count > 0 ? (
              <Alert
                variant="warning"
                title={`대기 중인 팀 예약 ${team.pending_request_count}건이 취소돼요`}
                description="담당 멘토를 바꾸면 이전 멘토에게 낸 대기 예약은 자동으로 취소돼요. 승인된 세션은 그대로예요."
              />
            ) : null}
            {error ? <Alert variant="error" title={error} /> : null}
          </div>
          <Footer submitLabel="저장" pending={update.isPending} onCancel={onClose} />
        </form>
      </SheetContent>
    </Sheet>
  );
}

/** 팀원 추가 패널 (F99): 팀 없는 수강 중 수강생을 골라 차례로 넣는다 */
export function AddMembersSheet({
  team,
  cohortId,
  onClose,
}: {
  team: AdminTeam;
  cohortId: string;
  onClose: () => void;
}) {
  const students = useQuery(unassignedQuery(cohortId));
  const add = useAddMember(cohortId, team.id);
  const [picked, setPicked] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const submit = async () => {
    setError(null);
    if (picked.length === 0) {
      setError("넣을 수강생을 골라 주세요.");
      return;
    }
    setSaving(true);
    let done = 0;
    try {
      for (const studentId of picked) {
        await add.mutateAsync(studentId);
        done += 1;
      }
      toast.success(`팀원 ${done}명을 넣었어요`);
      onClose();
    } catch (e) {
      setPicked((p) => p.slice(done));
      setError((done > 0 ? `${done}명은 넣었어요. ` : "") + messageOf(e, "넣지 못했어요. 잠시 후 다시 시도해 주세요."));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Sheet open onOpenChange={(open) => (open ? undefined : onClose())}>
      <SheetContent aria-describedby={undefined} className="w-120">
        <PanelHead title="팀원 추가" description={team.label} onClose={onClose} />
        <form
          aria-label="팀원 추가"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            void submit();
          }}
          className="flex min-h-0 flex-1 flex-col"
        >
          <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-6">
            <PanelSection title={`팀 없는 수강생 · ${picked.length}명 선택`}>
              {students.isPending ? (
                <Spinner />
              ) : (students.data ?? []).length === 0 ? (
                <p className="text-body text-muted-foreground">팀이 없는 수강 중 수강생이 없어요.</p>
              ) : (
                <ul aria-label="팀 없는 수강생" className="flex flex-col">
                  {(students.data ?? []).map((s) => (
                    <li key={s.student_id}>
                      <label className="flex items-center gap-3 rounded-md px-1 py-2 hover:bg-muted/60">
                        <Checkbox
                          checked={picked.includes(s.student_id)}
                          onCheckedChange={() =>
                            setPicked((p) =>
                              p.includes(s.student_id) ? p.filter((x) => x !== s.student_id) : [...p, s.student_id],
                            )
                          }
                          aria-label={s.name}
                        />
                        <span className="flex-1 text-body text-foreground">{s.name}</span>
                        {s.is_signed_up ? null : <Badge variant="outline">미가입</Badge>}
                      </label>
                    </li>
                  ))}
                </ul>
              )}
            </PanelSection>
            {error ? <Alert variant="error" title={error} /> : null}
          </div>
          <Footer submitLabel="넣기" pending={saving} onCancel={onClose} />
        </form>
      </SheetContent>
    </Sheet>
  );
}

type Direction = "grant" | "deduct";

/** 계좌 주인 (팀 또는 수강생 1:1): 이름과 계좌 */
export interface AccountOwner {
  label: string;
  account: NonNullable<AdminTeam["account"]>;
}

/** 지급·차감 조정 패널 (A40): 1시간 단위 · 사유 필수. 만료 계좌는 차감만 */
export function AdjustSheet({
  owner,
  cohortId,
  onClose,
}: {
  owner: AccountOwner;
  cohortId: string;
  onClose: () => void;
}) {
  const id = useId();
  const account = owner.account;
  const adjust = useAdjustAccount(cohortId, account.id);
  const [key] = useState(newKey);
  const [direction, setDirection] = useState<Direction>(account.is_expired ? "deduct" : "grant");
  const [hours, setHours] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const h = Number(hours);
  const valid = /^\d{1,3}$/.test(hours.trim()) && h > 0;
  const after = valid ? account.remaining_minutes + (direction === "grant" ? 1 : -1) * h * 60 : null;

  const submit = async () => {
    setError(null);
    if (!valid) {
      setError("조정 시간은 1 이상의 시간(정수)으로 적어 주세요.");
      return;
    }
    if (!reason.trim()) {
      setError("조정 사유를 적어 주세요.");
      return;
    }
    if (after !== null && after < 0) {
      setError(ERRORS.insufficient_balance ?? null);
      return;
    }
    try {
      await adjust.mutateAsync({
        minutes: (direction === "grant" ? 1 : -1) * h * 60,
        reason: reason.trim(),
        idempotencyKey: key,
      });
      toast.success(direction === "grant" ? `${h}시간을 지급했어요` : `${h}시간을 차감했어요`);
      onClose();
    } catch (e) {
      setError(messageOf(e, "조정하지 못했어요. 잠시 후 다시 시도해 주세요."));
    }
  };

  return (
    <Sheet open onOpenChange={(open) => (open ? undefined : onClose())}>
      <SheetContent aria-describedby={undefined} className="w-120">
        <PanelHead title="지급·차감 조정" description={`${owner.label} 계좌`} onClose={onClose} />
        <form
          aria-label="지급·차감 조정"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            void submit();
          }}
          className="flex min-h-0 flex-1 flex-col"
        >
          <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-6">
            <PanelSection title="조정">
              <PanelRow label="구분">
                <Segmented<Direction>
                  label="조정 구분"
                  value={direction}
                  onChange={setDirection}
                  options={[
                    { value: "grant", label: "지급" },
                    { value: "deduct", label: "차감" },
                  ]}
                  disabled={account.is_expired}
                />
              </PanelRow>
              <PanelRow label="시간" htmlFor={`${id}-hours`} help="1시간 단위예요.">
                <span className="flex items-center gap-2 font-normal">
                  <Input
                    id={`${id}-hours`}
                    inputMode="numeric"
                    placeholder="1"
                    className="w-24"
                    value={hours}
                    onChange={(e) => setHours(e.target.value)}
                  />
                  <span className="text-body text-muted-foreground">시간</span>
                </span>
              </PanelRow>
              <PanelRow label="남은 시간">
                <span className="font-normal">
                  {formatMinutes(account.remaining_minutes)}
                  {after !== null ? (
                    <>
                      {" → "}
                      <span className={after < 0 ? "text-destructive-text" : "font-semibold"}>
                        {after < 0 ? "부족" : formatMinutes(after)}
                      </span>
                    </>
                  ) : null}
                </span>
              </PanelRow>
              <PanelRow label="사유" htmlFor={`${id}-reason`}>
                <Input
                  id={`${id}-reason`}
                  maxLength={REASON_MAX}
                  placeholder="예: 프로젝트 기간 추가 지급"
                  className="font-normal"
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                />
              </PanelRow>
            </PanelSection>
            {account.is_expired ? (
              <Alert
                variant="info"
                title="사용 기간이 끝난 계좌예요"
                description="차감만 할 수 있어요. 지급하려면 사용 기간을 먼저 늘려 주세요."
              />
            ) : null}
            {error ? <Alert variant="error" title={error} /> : null}
          </div>
          <Footer submitLabel={direction === "grant" ? "지급" : "차감"} pending={adjust.isPending} onCancel={onClose} />
        </form>
      </SheetContent>
    </Sheet>
  );
}

/** 사용 기간 수정 패널 (A40): 기수 기간 안 */
export function ValiditySheet({
  owner,
  cohortId,
  onClose,
}: {
  owner: AccountOwner;
  cohortId: string;
  onClose: () => void;
}) {
  const account = owner.account;
  const change = useChangeValidity(cohortId, account.id);
  const [from, setFrom] = useState(account.valid_from);
  const [until, setUntil] = useState(account.valid_until);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    setError(null);
    if (!from || !until) {
      setError("시작일과 종료일을 모두 골라 주세요.");
      return;
    }
    if (from > until) {
      setError(ERRORS.invalid_balance_validity ?? null);
      return;
    }
    try {
      await change.mutateAsync({ validFrom: from, validUntil: until });
      toast.success("사용 기간을 바꿨어요");
      onClose();
    } catch (e) {
      setError(messageOf(e, "바꾸지 못했어요. 잠시 후 다시 시도해 주세요."));
    }
  };

  return (
    <Sheet open onOpenChange={(open) => (open ? undefined : onClose())}>
      <SheetContent aria-describedby={undefined} className="w-120">
        <PanelHead title="사용 기간 수정" description={`${owner.label} 계좌`} onClose={onClose} />
        <form
          aria-label="사용 기간 수정"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            void submit();
          }}
          className="flex min-h-0 flex-1 flex-col"
        >
          <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-6">
            <PanelSection title="사용 기간">
              <PanelRow label="기간" help="기수 기간 안에서만 정할 수 있어요. 종료일이 지나면 차감만 할 수 있어요.">
                <div className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-2 font-normal">
                  <Input type="date" aria-label="사용 시작일" value={from} onChange={(e) => setFrom(e.target.value)} />
                  <span aria-hidden className="text-muted-foreground">
                    ~
                  </span>
                  <Input
                    type="date"
                    aria-label="사용 종료일"
                    value={until}
                    onChange={(e) => setUntil(e.target.value)}
                  />
                </div>
              </PanelRow>
            </PanelSection>
            {error ? <Alert variant="error" title={error} /> : null}
          </div>
          <Footer submitLabel="저장" pending={change.isPending} onCancel={onClose} />
        </form>
      </SheetContent>
    </Sheet>
  );
}
