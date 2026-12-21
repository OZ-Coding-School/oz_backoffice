import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { ErrorState } from "@/components/error-state";
import { PanelHead, PanelList, PanelRow, PanelSection } from "@/components/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { formatKst } from "@/lib/datetime";

import { errorMessage } from "../labels";
import { hhmm, minuteLabel } from "../live";
import { CORRECTION_STATUS, HISTORY_TYPE, codesLabel, codesVariant } from "../student";
import { correctionQuery, useUpdateCorrection, type CorrectionCode, type CorrectionDetail } from "../student-api";
import { CodePicker } from "./code-picker";

/** 출결 정정 기록 패널 (T57·T70·T71): 조회, 반영 대기만 요청 출결·사유 수정. 취소는 없음 */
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
          canEdit && !editing && c.status === "PENDING" ? (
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
          <Badge variant={codesVariant(c.requested_codes)}>{codesLabel(c.requested_codes)}</Badge>
        </PanelRow>
        <PanelRow label="사유" top="text">
          <span className="font-normal whitespace-pre-line">{c.reason}</span>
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
          help="그날이 지난 뒤 받은 HRD-Net 출결이 요청 출결 중 하나면 반영됨, 처음 요청 뒤 30일이 지나면 미반영이에요."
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
  const [codes, setCodes] = useState<CorrectionCode[]>(c.requested_codes as CorrectionCode[]);
  const [reason, setReason] = useState(c.reason);
  const [error, setError] = useState<string | null>(null);
  const update = useUpdateCorrection(cohortId, studentId);

  const save = () => {
    setError(null);
    if (!codes.length) return setError("요청 출결을 골라 주세요.");
    if (!reason.trim()) return setError("사유를 적어 주세요.");
    update.mutate(
      { correctionId: c.id, requested_codes: codes, reason: reason.trim() },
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
          <PanelRow label="요청 출결" help="출석·결석은 하나만, 지각·외출·조퇴는 함께 고를 수 있어요.">
            <CodePicker value={codes} onChange={setCodes} />
          </PanelRow>
          <PanelRow label="사유" help="수강생에게 가는 DM에 이 사유가 그대로 들어가요." top>
            <Textarea
              aria-label="사유"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              maxLength={1000}
              rows={3}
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
