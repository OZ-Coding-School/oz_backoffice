import { useId, useState } from "react";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { monthTitle } from "@/features/mentor-settlements/labels";
import { formatKstDayTime } from "@/lib/datetime";

import { useCloseMany, useReopen, type AdminSettlement, type UnrecordedSession } from "../api";

const REOPEN_REASON_MAX = 300;

/** 일괄 마감 (A121): 먼저 확인 → 미제출이 있으면 같은 창에 목록 → [그래도 마감] */
export function CloseDialog({
  cohortId,
  ids,
  names,
  onClose,
}: {
  cohortId: string;
  ids: string[];
  names: Record<string, string>;
  onClose: (done: boolean) => void;
}) {
  const close = useCloseMany(cohortId);
  const [unrecorded, setUnrecorded] = useState<UnrecordedSession[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const run = async (confirm: boolean) => {
    setError(null);
    try {
      const result = await close.mutateAsync({ ids, confirm });
      if (!result.applied) {
        setUnrecorded(result.unrecorded);
        return;
      }
      const count = ids.length - result.already_closed.length;
      toast.success(count > 0 ? `정산서 ${count}개를 마감했어요` : "이미 모두 마감된 정산서예요");
      onClose(true);
    } catch (e) {
      const code = e instanceof ApiError ? e.code : undefined;
      setError(code === "settlement_not_found" ? "정산서를 찾을 수 없어요. 새로고침해 주세요." : "마감하지 못했어요.");
    }
  };
  return (
    <Dialog open onOpenChange={(o) => (o ? undefined : onClose(false))}>
      <DialogContent className="flex max-w-120 flex-col gap-4 p-6">
        <DialogTitle className="text-h2 text-foreground">
          {unrecorded ? "기록 미제출 세션이 있어요" : `정산서 ${ids.length}개를 마감할까요?`}
        </DialogTitle>
        <DialogDescription className="text-body text-muted-foreground">
          {unrecorded
            ? "아직 기록을 내지 않은 세션은 이 정산에 들어가지 않아요. 나중에 기록되면 정산서를 다시 열어 넣을 수 있어요."
            : "마감하면 멘토가 정산서를 볼 수 있어요. 마감한 뒤에도 다시 열 수 있어요."}
        </DialogDescription>
        {unrecorded ? (
          <ul aria-label="기록 미제출 세션" className="flex max-h-60 flex-col gap-1 overflow-y-auto">
            {unrecorded.map((u) => (
              <li key={u.session_id} className="flex gap-2 rounded-lg bg-muted px-3 py-2 text-body">
                <span className="shrink-0 text-body-strong text-foreground">{names[u.mentor_id] ?? "멘토"}</span>
                <span className="min-w-0 flex-1 truncate text-foreground">{u.title}</span>
                <span className="shrink-0 text-muted-foreground">{formatKstDayTime(u.starts_at)}</span>
              </li>
            ))}
          </ul>
        ) : null}
        {error ? <Alert variant="error" title={error} /> : null}
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => onClose(false)}>
            돌아가기
          </Button>
          <Button disabled={close.isPending} onClick={() => void run(!!unrecorded)}>
            {unrecorded ? "그래도 마감" : "마감"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** 다시 열기 (A121): 사유 필수(300자), 감사 로그에 남는다 */
export function ReopenDialog({
  cohortId,
  settlement: s,
  onClose,
}: {
  cohortId: string;
  settlement: AdminSettlement;
  onClose: () => void;
}) {
  const id = useId();
  const reopen = useReopen(cohortId);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const run = async () => {
    setError(null);
    if (!reason.trim()) {
      setError("다시 여는 사유를 적어 주세요.");
      return;
    }
    try {
      await reopen.mutateAsync({ id: s.id, reason: reason.trim() });
      toast.success(`${s.mentor_name} 정산서를 다시 열었어요`);
      onClose();
    } catch {
      setError("다시 열지 못했어요. 잠시 후 다시 시도해 주세요.");
    }
  };
  return (
    <Dialog open onOpenChange={(o) => (o ? undefined : onClose())}>
      <DialogContent className="flex max-w-120 flex-col gap-4 p-6">
        <DialogTitle className="text-h2 text-foreground">정산서를 다시 열까요?</DialogTitle>
        <DialogDescription className="text-body text-muted-foreground">
          {s.mentor_name} · {monthTitle(s.month)} 정산서가 집계 중으로 돌아가요. 다시 마감할 때까지 멘토에게 보이지
          않아요.
        </DialogDescription>
        <div className="flex flex-col gap-1.5">
          <label htmlFor={`${id}-reason`} className="text-label text-foreground">
            다시 여는 사유
          </label>
          <Textarea
            id={`${id}-reason`}
            maxLength={REOPEN_REASON_MAX}
            rows={3}
            placeholder="예: 마감 뒤 늦게 기록된 세션 반영"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
          <span className="self-end text-caption text-muted-foreground">
            {reason.length}/{REOPEN_REASON_MAX}
          </span>
        </div>
        {error ? <Alert variant="error" title={error} /> : null}
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            돌아가기
          </Button>
          <Button disabled={reopen.isPending} onClick={() => void run()}>
            다시 열기
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
