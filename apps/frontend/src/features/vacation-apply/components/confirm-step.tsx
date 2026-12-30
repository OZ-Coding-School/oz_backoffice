import { useQuery } from "@tanstack/react-query";
import { CircleCheck } from "lucide-react";
import { useState, type ReactNode } from "react";

import { ErrorState } from "@/components/error-state";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";

import { vacationFormQuery } from "../api";
import { formLayout } from "../form-layout";
import { FormPreview } from "./form-preview";
import { SignatureDialog, type SealBox } from "./signature-dialog";

/**
 * ④ 확인 및 서명 (Figma `신청하기 ④`, V19 ⑥). 신청서 미리보기의 '(인)'을 눌러 서명하면 [신청하기]가 켜진다.
 */
export function ConfirmStep({
  cohortId,
  start,
  end,
  dayCount,
  reason,
  signature,
  onSign,
  error,
}: {
  cohortId: string;
  start: string;
  end: string;
  dayCount: number;
  reason: string;
  signature: string | null;
  onSign: (png: string) => void;
  error?: ReactNode;
}) {
  const form = useQuery(vacationFormQuery(cohortId));
  const [open, setOpen] = useState(false);

  return (
    <section className="flex flex-col gap-4 rounded-2xl border border-border bg-card p-4 shadow-sm md:p-6">
      <div className="flex flex-col gap-1">
        <h2 className="text-h3 text-foreground">휴가신청서를 확인하고 서명해 주세요</h2>
        <p className="text-body text-muted-foreground">
          작성한 내용이 맞는지 확인한 뒤, 신청서 아래 서명란을 눌러 서명하세요.
        </p>
      </div>
      {error}
      <div className="rounded-xl bg-muted p-3 md:p-6">
        {form.isPending ? (
          <div className="flex justify-center py-10">
            <Spinner />
          </div>
        ) : form.isError ? (
          <ErrorState onRetry={() => void form.refetch()} />
        ) : (
          <FormPreview
            values={{ form: form.data, start, end, dayCount, reason, signature }}
            onSign={() => setOpen(true)}
          />
        )}
      </div>
      <p className="text-caption text-muted-foreground md:hidden">두 손가락으로 늘려 크게 볼 수 있어요.</p>
      {signature ? (
        <p className="flex items-center gap-1.5 text-body-strong text-foreground">
          <CircleCheck aria-hidden className="size-4 text-success-text" />
          서명을 넣었어요.
          <Button variant="link" size="sm" className="h-auto p-0" onClick={() => setOpen(true)}>
            다시 서명
          </Button>
        </p>
      ) : null}
      <p className="rounded-lg bg-accent px-3 py-2.5 text-body-sm text-muted-foreground">
        신청하면 휴가가 차감 예정으로 잡히고, 운영진이 승인하면 확정돼요. 휴가 당일까지는 내 출결현황에서 직접 취소할 수
        있어요.
      </p>
      {form.data ? (
        <SignatureDialog
          open={open}
          onOpenChange={setOpen}
          box={sealBox(form.data.name)}
          onDone={(png) => {
            onSign(png);
            setOpen(false);
          }}
        />
      ) : null}
    </section>
  );
}

/** 신청서의 서명 칸과 그 안 '(인)' 자리 (서명 칸 기준 pt, V22) */
function sealBox(name: string): SealBox {
  const { signature, seal } = formLayout(name);
  return {
    width: signature.width,
    height: signature.height,
    seal: { x: seal.x - signature.x, y: seal.y - signature.y, width: seal.width, height: seal.height },
  };
}
