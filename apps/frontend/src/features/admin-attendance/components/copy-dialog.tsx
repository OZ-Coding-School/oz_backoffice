import { useQuery } from "@tanstack/react-query";
import { Check, X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Spinner } from "@/components/ui/spinner";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { copySourcesQuery, useCopyValues, type CopyValues } from "../api";
import { errorMessage } from "../labels";

const COPIED = ["수업 요일·시간·점심", "1회 휴식 제한", "알림 켜기·끄기와 세부 알림 설정"];
const KEPT = ["ZEP 로그 채널", "과정 알림 채널", "휴강일"];

/** 이전 기수에서 복사 (T90 ②): 같은 과정에서 설정을 저장한 기수를 골라 폼에만 채운다 */
export function CopyDialog({
  cohortId,
  open,
  onClose,
  onApply,
}: {
  cohortId: string;
  open: boolean;
  onClose: () => void;
  onApply: (values: CopyValues, label: string) => void;
}) {
  const sources = useQuery({ ...copySourcesQuery(cohortId), enabled: open });
  const copy = useCopyValues(cohortId);
  const [picked, setPicked] = useState<string | null>(null);
  const items = sources.data?.items ?? [];
  const selected = items.find((s) => s.cohort_id === picked) ?? items[0];

  const load = () => {
    if (!selected) return;
    copy.mutate(selected.cohort_id, {
      onSuccess: (v) => onApply(v, `${selected.cohort_number}기`),
      onError: (e) =>
        toast.error(errorMessage(e instanceof ApiError ? e.code : undefined, "설정을 불러오지 못했어요.")),
    });
  };

  return (
    <Dialog open={open} onOpenChange={(o) => (o ? undefined : onClose())}>
      <DialogContent className="flex max-w-120 flex-col gap-5 p-6">
        <div className="flex flex-col gap-1">
          <DialogTitle className="text-h2 text-foreground">이전 기수에서 복사</DialogTitle>
          <DialogDescription className="text-body-sm text-muted-foreground">
            같은 과정에서 설정을 저장한 기수의 값을 불러와요. 저장하기 전에 확인할 수 있어요.
          </DialogDescription>
        </div>
        {sources.isPending ? (
          <div className="flex justify-center py-6">
            <Spinner />
          </div>
        ) : sources.isError ? (
          <p className="text-body-sm text-muted-foreground">기수 목록을 불러오지 못했어요.</p>
        ) : items.length === 0 ? (
          <p className="rounded-xl border border-dashed border-border px-4 py-6 text-center text-body-sm text-muted-foreground">
            같은 과정에서 설정을 저장한 기수가 없어요.
          </p>
        ) : (
          <div role="radiogroup" aria-label="복사할 기수" className="flex max-h-72 flex-col gap-2 overflow-y-auto">
            {items.map((s) => {
              const on = s.cohort_id === selected?.cohort_id;
              return (
                <button
                  key={s.cohort_id}
                  type="button"
                  role="radio"
                  aria-checked={on}
                  onClick={() => setPicked(s.cohort_id)}
                  className={cn(
                    "flex items-center gap-3 rounded-xl border px-4 py-3 text-left outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring",
                    on ? "border-primary bg-sidebar-accent" : "border-border bg-card hover:bg-muted/60",
                  )}
                >
                  <span
                    aria-hidden
                    className={cn(
                      "flex size-4 shrink-0 items-center justify-center rounded-full border",
                      on ? "border-primary" : "border-input",
                    )}
                  >
                    {on ? <span className="size-2 rounded-full bg-primary" /> : null}
                  </span>
                  <span className="flex min-w-0 flex-1 flex-col">
                    <span className="text-body-strong text-foreground">{s.cohort_number}기</span>
                    <span className="text-caption text-muted-foreground">
                      {s.start_date.replaceAll("-", ".")} ~ {s.end_date.replaceAll("-", ".")}
                    </span>
                  </span>
                  <span className="shrink-0 text-caption text-muted-foreground">
                    {s.saved_at ? `${formatKst(s.saved_at, "M월 d일")} 저장` : ""}
                  </span>
                </button>
              );
            })}
          </div>
        )}
        <div className="grid grid-cols-2 gap-3 rounded-xl bg-muted/60 px-4 py-3">
          <List title="불러오는 값" items={COPIED} done />
          <List title="그대로 두는 값" items={KEPT} />
        </div>
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            취소
          </Button>
          <Button onClick={load} disabled={!selected || copy.isPending}>
            불러오기
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function List({ title, items, done }: { title: string; items: string[]; done?: boolean }) {
  const Icon = done ? Check : X;
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-caption text-muted-foreground">{title}</span>
      <ul className="flex flex-col gap-1">
        {items.map((i) => (
          <li key={i} className="flex items-center gap-1.5 text-body-sm text-foreground">
            <Icon
              aria-hidden
              className={cn("size-3.5 shrink-0", done ? "text-success-text" : "text-muted-foreground")}
            />
            {i}
          </li>
        ))}
      </ul>
    </div>
  );
}
