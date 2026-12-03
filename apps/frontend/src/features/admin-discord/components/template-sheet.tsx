import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { ErrorState } from "@/components/error-state";
import { PanelActions, PanelHead, PanelRow, PanelSection } from "@/components/panel";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/segmented";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { errorText } from "@/features/admin-org/text";
import { staffAccessQuery } from "@/features/staff/api";
import { formatKstDayTime } from "@/lib/datetime";

import {
  canManageTemplate,
  CATEGORY_LABELS,
  scopeTarget,
  templateQuery,
  useDeleteTemplate,
  type MessageTemplate,
} from "../message-templates";
import type { TemplatesSearch } from "./message-templates-page";
import { TemplateForm } from "./template-form";
import { BodyView, ScopeBadge, VariableSummary } from "./template-parts";
import { TemplatePreview } from "./template-preview";

const BODY_MODES = [
  { value: "raw", label: "원문" },
  { value: "preview", label: "미리보기" },
] as const;

/** 템플릿 패널 (F122): 넓은 오른쪽 패널. `new`면 추가 폼, 아니면 조회 → [수정]은 같은 자리 */
export function TemplateSheet({
  id,
  search,
  onCreated,
  onClose,
}: {
  id: string;
  search: TemplatesSearch;
  onCreated: (id: string) => void;
  onClose: () => void;
}) {
  return (
    <Sheet open onOpenChange={(open) => (open ? undefined : onClose())}>
      <SheetContent aria-describedby={undefined} className="w-220">
        {id === "new" ? (
          <>
            <PanelHead title="템플릿 추가" description="메시지 템플릿" onClose={onClose} />
            <TemplateForm search={search} onDone={(t) => (t ? onCreated(t.id) : onClose())} />
          </>
        ) : (
          <TemplateDetail key={id} id={id} onClose={onClose} />
        )}
      </SheetContent>
    </Sheet>
  );
}

function TemplateDetail({ id, onClose }: { id: string; onClose: () => void }) {
  const template = useQuery(templateQuery(id));
  const access = useQuery(staffAccessQuery);
  const [editing, setEditing] = useState(false);
  const [deleting, setDeleting] = useState(false);

  if (template.isPending) {
    return (
      <>
        <PanelHead title="메시지 템플릿" description="불러오는 중" onClose={onClose} />
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      </>
    );
  }
  if (template.isError) {
    const notFound = template.error instanceof ApiError && template.error.status === 404;
    return (
      <>
        <PanelHead title="메시지 템플릿" description="메시지 템플릿" onClose={onClose} />
        <div className="p-6">
          <ErrorState
            title={notFound ? "템플릿을 찾을 수 없어요" : "템플릿을 불러오지 못했어요"}
            {...(notFound ? { description: "삭제됐거나 볼 수 있는 범위 밖의 템플릿이에요." } : {})}
            {...(notFound ? {} : { onRetry: () => void template.refetch() })}
          />
        </div>
      </>
    );
  }
  const t = template.data;
  const bootcampId = t.bootcamp_id ?? access.data?.cohorts.find((c) => c.id === t.cohort_id)?.bootcamp_id ?? null;
  const canManage = !!access.data && canManageTemplate(access.data, { bootcampId, cohortId: t.cohort_id });

  return (
    <>
      <PanelHead
        title={editing ? `${t.name} 수정` : t.name}
        description={`메시지 템플릿 · ${scopeTarget(t)}`}
        badges={
          <>
            <ScopeBadge scope={t.scope} />
            <Badge variant="outline">{CATEGORY_LABELS[t.category]}</Badge>
          </>
        }
        actions={
          canManage && !editing ? (
            <PanelActions onEdit={() => setEditing(true)} onDelete={() => setDeleting(true)} />
          ) : null
        }
        onClose={onClose}
      />
      {editing ? <TemplateForm template={t} onDone={() => setEditing(false)} /> : <TemplateView template={t} />}
      {deleting ? <DeleteDialog template={t} onClose={() => setDeleting(false)} onDeleted={onClose} /> : null}
    </>
  );
}

function TemplateView({ template: t }: { template: MessageTemplate }) {
  // 본문은 디스코드 메시지 미리보기가 먼저, [원문]은 변수 칩이 보이는 원래 본문 (F122)
  const [bodyMode, setBodyMode] = useState<"raw" | "preview">("preview");
  return (
    <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-6">
      <PanelSection title="기본 정보">
        <PanelRow label="범위">
          <span className="flex items-center gap-2">
            <ScopeBadge scope={t.scope} />
            {scopeTarget(t)}
          </span>
        </PanelRow>
        <PanelRow label="분류">{CATEGORY_LABELS[t.category]}</PanelRow>
        <PanelRow label="설명" top="text">
          {t.description ? (
            <span className="font-normal whitespace-pre-wrap">{t.description}</span>
          ) : (
            <span className="text-muted-foreground">—</span>
          )}
        </PanelRow>
        <PanelRow label="수정일">{t.updated_at ? formatKstDayTime(t.updated_at) : "—"}</PanelRow>
      </PanelSection>
      <PanelSection
        title="본문"
        actions={
          <Segmented label="본문 보기" value={bodyMode} onChange={setBodyMode} options={BODY_MODES} className="w-44" />
        }
      >
        {bodyMode === "preview" ? (
          <TemplatePreview
            scope={t.scope}
            bootcampId={t.bootcamp_id}
            cohortId={t.cohort_id}
            body={t.body}
            variables={t.variables}
          />
        ) : (
          <>
            <BodyView body={t.body} />
            <p className="text-right text-caption text-muted-foreground">{t.body.length.toLocaleString()} / 2,000자</p>
          </>
        )}
      </PanelSection>
      <PanelSection title={`사용자 변수 ${t.variables.length}개`}>
        {t.variables.length ? (
          <ul aria-label="사용자 변수" className="flex flex-col gap-2">
            {t.variables.map((v) => (
              <VariableSummary key={v.name} variable={v} />
            ))}
          </ul>
        ) : (
          <p className="text-body text-muted-foreground">
            사용자 변수가 없어요. 본문에는 기수·날짜·담당자 같은 시스템 변수만 써요.
          </p>
        )}
      </PanelSection>
    </div>
  );
}

function DeleteDialog({
  template: t,
  onClose,
  onDeleted,
}: {
  template: MessageTemplate;
  onClose: () => void;
  onDeleted: () => void;
}) {
  const remove = useDeleteTemplate(t.id);
  const [error, setError] = useState<string | null>(null);
  const onConfirm = async () => {
    setError(null);
    try {
      await remove.mutateAsync();
      toast.success(`${t.name} 템플릿을 삭제했어요`);
      onDeleted();
    } catch (e) {
      setError(errorText(e));
    }
  };
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent className="flex max-w-120 flex-col gap-4 p-6">
        <DialogTitle className="text-h2 text-foreground">템플릿을 삭제할까요?</DialogTitle>
        <DialogDescription className="text-body text-muted-foreground">
          {t.name} 템플릿을 삭제해요. 이 템플릿으로 이미 만든 예약 메시지 작업은 본문을 복사해 두었기 때문에 그대로
          보내져요.
        </DialogDescription>
        {error ? <Alert variant="error" title={error} /> : null}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            취소
          </Button>
          <Button variant="destructive" disabled={remove.isPending} onClick={() => void onConfirm()}>
            삭제
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
