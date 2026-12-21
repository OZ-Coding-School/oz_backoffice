import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { ErrorState } from "@/components/error-state";
import { PanelHead, PanelList, PanelRow, PanelSection } from "@/components/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { formatKst } from "@/lib/datetime";

import { errorMessage } from "../labels";
import { hhmm, minuteLabel } from "../live";
import { CORRECTION_CODES, CORRECTION_STATUS, HISTORY_TYPE, codeLabel, hrdVariant } from "../student";
import { correctionQuery, useUpdateCorrection, type CorrectionCode, type CorrectionDetail } from "../student-api";

/** 출결 정정 기록 패널 (T57·T70): 조회, 반영 대기면 내용 수정, 반영됨·미반영은 메모만. 취소는 없음 */
export function CorrectionSheet({
  cohortId,
  studentId,
  studentName,
  correctionId,
  canEdit,
  onClose,
}: {
  cohortId: string;
  studentId: string;
  studentName: string;
  correctionId: string | undefined;
  canEdit: boolean;
  onClose: () => void;
}) {
  return (
    <Sheet open={!!correctionId} onOpenChange={(next) => !next && onClose()}>
      <SheetContent aria-describedby={undefined} className="w-130">
        {correctionId ? (
          <CorrectionBody
            key={correctionId}
            cohortId={cohortId}
            studentId={studentId}
            studentName={studentName}
            correctionId={correctionId}
            canEdit={canEdit}
            onClose={onClose}
          />
        ) : null}
      </SheetContent>
    </Sheet>
  );
}

function CorrectionBody({
  cohortId,
  studentId,
  studentName,
  correctionId,
  canEdit,
  onClose,
}: {
  cohortId: string;
  studentId: string;
  studentName: string;
  correctionId: string;
  canEdit: boolean;
  onClose: () => void;
}) {
  const query = useQuery(correctionQuery(cohortId, correctionId));
  const [editing, setEditing] = useState(false);
  if (query.isPending || query.isError)
    return (
      <>
        <PanelHead title="출결 정정" description={studentName} onClose={onClose} />
        {query.isPending ? (
          <div className="flex justify-center py-10">
            <Spinner />
          </div>
        ) : (
          <ErrorState onRetry={() => void query.refetch()} />
        )}
      </>
    );
  const c = query.data;
  const status = CORRECTION_STATUS[c.status];
  return (
    <>
      <PanelHead
        title="출결 정정"
        badges={<Badge variant={status.variant}>{status.label}</Badge>}
        description={`${formatKst(`${c.attend_date}T12:00:00+09:00`, "M월 d일")} · ${c.student_name}`}
        actions={
          canEdit && !editing && c.status !== "CANCELED" ? (
            <Button variant="outline" size="sm" onClick={() => setEditing(true)}>
              수정
            </Button>
          ) : null
        }
        onClose={onClose}
      />
      {editing ? (
        <CorrectionEdit cohortId={cohortId} studentId={studentId} c={c} onDone={() => setEditing(false)} />
      ) : (
        <CorrectionView c={c} />
      )}
    </>
  );
}

function requestedTime(c: Pick<CorrectionDetail, "requested_entry_minute" | "requested_exit_minute">): string {
  const parts = [
    c.requested_entry_minute !== null ? `입실 ${minuteLabel(c.requested_entry_minute)}` : null,
    c.requested_exit_minute !== null ? `퇴실 ${minuteLabel(c.requested_exit_minute)}` : null,
  ].filter(Boolean);
  return parts.join(" · ") || "그대로";
}

function hrdLine(v: CorrectionDetail["hrd"]): string {
  if (!v) return "기록 없음";
  const time = [
    v.entry_minute !== null ? `입실 ${minuteLabel(v.entry_minute)}` : null,
    v.exit_minute !== null ? `퇴실 ${minuteLabel(v.exit_minute)}` : null,
  ].filter(Boolean);
  return [v.status_name ?? "출결 없음", ...time].join(" · ");
}

function CorrectionView({ c }: { c: CorrectionDetail }) {
  return (
    <div className="flex flex-1 flex-col gap-4 overflow-y-auto bg-muted/40 p-5">
      <PanelSection title="요청">
        <PanelRow label="요청 출결">
          <Badge variant={hrdVariant(codeLabel(c.requested_code))}>{codeLabel(c.requested_code)}</Badge>
        </PanelRow>
        <PanelRow label="요청 시각">{requestedTime(c)}</PanelRow>
        <PanelRow label="사유" top="text">
          <span className="font-normal whitespace-pre-line">{c.reason}</span>
        </PanelRow>
        <PanelRow label="메모" top="text">
          <span className="font-normal whitespace-pre-line">{c.memo ?? "—"}</span>
        </PanelRow>
        <PanelRow label="남긴 사람">
          {c.requested_by_name ?? "—"}
          <span className="ml-2 text-caption font-normal text-muted-foreground">
            {formatKst(c.requested_at, "M/d HH:mm")}
          </span>
        </PanelRow>
      </PanelSection>
      <PanelSection title="HRD-Net 반영">
        {!c.hrd_linked ? (
          <p className="text-body-sm text-warning-text">
            HRD 훈련생 ID가 없어 반영 여부를 확인할 수 없어요. Airtable 고유 ID를 채운 뒤 명단을 동기화해 주세요.
          </p>
        ) : null}
        <PanelRow label="지금 HRD-Net">{hrdLine(c.hrd)}</PanelRow>
        <PanelRow
          label="반영"
          help="그날이 지난 뒤 받은 HRD-Net 값이 요청과 같으면 반영됨, 처음 요청 뒤 30일이 지나면 미반영이에요."
        >
          {c.reflected_at
            ? `${formatKst(c.reflected_at, "M/d HH:mm")} · ${hrdLine(c.reflected_hrd)}`
            : "아직 반영되지 않았어요"}
        </PanelRow>
      </PanelSection>
      <PanelSection title="근거 히스토리">
        <PanelList
          label="근거 히스토리"
          items={c.histories.map((h) => ({ id: h.id, name: HISTORY_TYPE[h.type], meta: hhmm(h.occurred_at) }))}
        />
      </PanelSection>
    </div>
  );
}

function CorrectionEdit({
  cohortId,
  studentId,
  c,
  onDone,
}: {
  cohortId: string;
  studentId: string;
  c: CorrectionDetail;
  onDone: () => void;
}) {
  const full = c.status === "PENDING";
  const [code, setCode] = useState<CorrectionCode>(c.requested_code as CorrectionCode);
  const [entry, setEntry] = useState(c.requested_entry_minute !== null ? minuteLabel(c.requested_entry_minute) : "");
  const [exit, setExit] = useState(c.requested_exit_minute !== null ? minuteLabel(c.requested_exit_minute) : "");
  const [reason, setReason] = useState(c.reason);
  const [memo, setMemo] = useState(c.memo ?? "");
  const [error, setError] = useState<string | null>(null);
  const update = useUpdateCorrection(cohortId, studentId);
  const timeOk = (v: string) => v === "" || /^([01]\d|2[0-3]):[0-5]\d$/.test(v);
  const minute = (v: string) => (v ? Number(v.slice(0, 2)) * 60 + Number(v.slice(3)) : null);

  const save = () => {
    setError(null);
    if (full && !reason.trim()) return setError("사유를 적어 주세요.");
    if (full && (!timeOk(entry) || !timeOk(exit))) return setError("요청 시각은 HH:MM으로 적어 주세요.");
    update.mutate(
      full
        ? {
            correctionId: c.id,
            requested_code: code,
            requested_entry_minute: minute(entry),
            requested_exit_minute: minute(exit),
            reason: reason.trim(),
            memo: memo.trim() || null,
          }
        : { correctionId: c.id, memo: memo.trim() || null },
      {
        onSuccess: () => {
          toast.success("출결 정정 기록을 고쳤어요");
          onDone();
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
        <PanelSection title="요청">
          {full ? (
            <>
              <PanelRow label="요청 출결">
                <Segmented label="요청 출결" value={code} onChange={setCode} options={CORRECTION_CODES} />
              </PanelRow>
              <PanelRow label="요청 시각" help="비우면 시각은 그대로 둬요.">
                <span className="flex items-center gap-2">
                  <Input
                    aria-label="요청 입실 시각"
                    placeholder="입실 HH:MM"
                    maxLength={5}
                    value={entry}
                    onChange={(e) => setEntry(e.target.value)}
                    className="w-28 text-center tabular-nums"
                  />
                  <span className="text-muted-foreground">~</span>
                  <Input
                    aria-label="요청 퇴실 시각"
                    placeholder="퇴실 HH:MM"
                    maxLength={5}
                    value={exit}
                    onChange={(e) => setExit(e.target.value)}
                    className="w-28 text-center tabular-nums"
                  />
                </span>
              </PanelRow>
              <PanelRow label="사유" top>
                <Textarea
                  aria-label="사유"
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  maxLength={1000}
                  rows={3}
                />
              </PanelRow>
            </>
          ) : (
            <p className="text-body-sm text-muted-foreground">
              {CORRECTION_STATUS[c.status].label} 기록은 메모만 고칠 수 있어요.
            </p>
          )}
          <PanelRow label="메모" top>
            <Textarea
              aria-label="메모"
              value={memo}
              onChange={(e) => setMemo(e.target.value)}
              maxLength={1000}
              rows={2}
            />
          </PanelRow>
          {error ? (
            <p role="alert" className="text-caption text-destructive-text">
              {error}
            </p>
          ) : null}
        </PanelSection>
      </div>
      <div className="flex items-center justify-end gap-2 border-t border-border bg-card px-5 py-3">
        <Button variant="outline" onClick={onDone} disabled={update.isPending}>
          취소
        </Button>
        <Button onClick={save} disabled={update.isPending}>
          저장
        </Button>
      </div>
    </>
  );
}
