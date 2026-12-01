import { Download } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";

import { CSV_COLUMNS, downloadSettlementCsv, type CsvColumn, type CsvTarget } from "../api";

const COLUMNS_KEY = "oz.admin.settlement-csv-columns";
const KEYS: readonly string[] = CSV_COLUMNS.map((c) => c.key);

/** 마지막으로 고른 선택 열 (F105) */
function rememberedColumns(): CsvColumn[] {
  try {
    const raw: unknown = JSON.parse(localStorage.getItem(COLUMNS_KEY) ?? "[]");
    return Array.isArray(raw) ? (raw.filter((k) => KEYS.includes(k as string)) as CsvColumn[]) : [];
  } catch {
    return [];
  }
}

function rememberColumns(columns: CsvColumn[]): void {
  try {
    localStorage.setItem(COLUMNS_KEY, JSON.stringify(columns));
  } catch {
    // 저장소를 못 쓰면 기억하지 않는다
  }
}

/** CSV 내보내기 (F105·A56): 기본 열은 항상, 선택 열을 고른 뒤 내려받는다 */
export function CsvDialog({
  cohortId,
  target,
  title,
  filename,
  onClose,
}: {
  cohortId: string;
  target: CsvTarget;
  /** 무엇을 내보내는지 ("2026년 11월 전체", "김멘토 정산서") */
  title: string;
  filename: string;
  onClose: () => void;
}) {
  const [columns, setColumns] = useState<CsvColumn[]>(rememberedColumns);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toggle = (key: CsvColumn) => setColumns((c) => (c.includes(key) ? c.filter((x) => x !== key) : [...c, key]));
  const run = async () => {
    setError(null);
    setPending(true);
    try {
      // 열 순서는 정해진 순서로
      const ordered = CSV_COLUMNS.map((c) => c.key).filter((k) => columns.includes(k));
      await downloadSettlementCsv(cohortId, target, ordered, filename);
      rememberColumns(ordered);
      toast.success("CSV를 내려받았어요");
      onClose();
    } catch {
      setError("내려받지 못했어요. 잠시 후 다시 시도해 주세요.");
    } finally {
      setPending(false);
    }
  };
  return (
    <Dialog open onOpenChange={(o) => (o ? undefined : onClose())}>
      <DialogContent className="flex max-w-110 flex-col gap-4 p-6">
        <DialogTitle className="text-h2 text-foreground">CSV 내보내기</DialogTitle>
        <DialogDescription className="text-body text-muted-foreground">
          {title} · 정산에 필요한 기본 열(과정·기수·멘토·월·상태·일시·신청자·유형·정산 기준·시간·단가·금액)은 항상
          들어가요.
        </DialogDescription>
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-1 text-label text-foreground">더 넣을 열</legend>
          {CSV_COLUMNS.map((c) => (
            <label key={c.key} className="flex items-center gap-2 text-body text-foreground">
              <Checkbox checked={columns.includes(c.key)} onCheckedChange={() => toggle(c.key)} aria-label={c.label} />
              {c.label}
            </label>
          ))}
        </fieldset>
        {error ? <Alert variant="error" title={error} /> : null}
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            돌아가기
          </Button>
          <Button disabled={pending} onClick={() => void run()}>
            <Download aria-hidden />
            내려받기
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
