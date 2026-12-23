import { useId, useState } from "react";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { errorMessage } from "../labels";
import { useDayNotes, type DayNote } from "../student-api";

const MAX = 1000;

/** 그날 메모 (수강생 × 날짜, R-5b·T93): 운영진 모두 보고, 내가 쓴 메모만 고치거나 지운다 */
export function DayNotes({
  cohortId,
  studentId,
  day,
  notes,
  canWrite,
}: {
  cohortId: string;
  studentId: string;
  day: string;
  notes: DayNote[];
  canWrite: boolean;
}) {
  const mutations = useDayNotes(cohortId, studentId, day);
  const [editing, setEditing] = useState<string | null>(null);
  const [removing, setRemoving] = useState<string | null>(null);
  const fail = (fallback: string) => (e: Error) =>
    toast.error(errorMessage(e instanceof ApiError ? e.code : undefined, fallback));
  return (
    <div className="flex flex-col gap-3">
      {notes.length ? (
        <ul aria-label="메모" className="flex flex-col gap-3">
          {notes.map((n) => (
            <li
              key={n.id}
              className={cn(
                "flex flex-col gap-1.5 rounded-xl border px-4 py-3",
                n.mine ? "border-primary/30 bg-sidebar-accent/60" : "border-border",
              )}
            >
              <div className="flex items-center gap-2">
                <span className="text-body-strong text-foreground">{n.author_name}</span>
                {n.mine ? <Badge variant="violet">내 메모</Badge> : null}
                <span className="text-caption text-muted-foreground">
                  {formatKst(n.created_at, "M월 d일 HH:mm")}
                  {n.updated_at !== n.created_at ? " · 수정됨" : ""}
                </span>
                <span className="flex-1" />
                {n.mine && canWrite && editing !== n.id ? (
                  <>
                    <Button variant="ghost" size="sm" onClick={() => setEditing(n.id)}>
                      수정
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={mutations.remove.isPending}
                      onClick={() => setRemoving(n.id)}
                    >
                      삭제
                    </Button>
                  </>
                ) : null}
              </div>
              {editing === n.id ? (
                <NoteEditor
                  initial={n.body}
                  submitLabel="저장"
                  pending={mutations.update.isPending}
                  onCancel={() => setEditing(null)}
                  onSubmit={(body, reset) =>
                    mutations.update.mutate(
                      { noteId: n.id, body },
                      {
                        onSuccess: () => {
                          reset();
                          setEditing(null);
                          toast.success("메모를 고쳤어요");
                        },
                        onError: fail("메모를 고치지 못했어요."),
                      },
                    )
                  }
                />
              ) : (
                <p className="text-body text-foreground whitespace-pre-line">{n.body}</p>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className="py-4 text-center text-body-sm text-muted-foreground">이 날의 메모가 없어요</p>
      )}
      {canWrite ? (
        <NoteEditor
          submitLabel="메모 남기기"
          pending={mutations.create.isPending}
          hint="운영진 모두 볼 수 있어요 · 내가 쓴 메모만 수정·삭제"
          onSubmit={(body, reset) =>
            mutations.create.mutate(body, {
              onSuccess: () => {
                reset();
                toast.success("메모를 남겼어요");
              },
              onError: fail("메모를 남기지 못했어요."),
            })
          }
        />
      ) : null}
      <Dialog open={!!removing} onOpenChange={(open) => (open ? undefined : setRemoving(null))}>
        <DialogContent className="flex max-w-110 flex-col gap-4 p-6">
          <DialogTitle className="text-h2 text-foreground">메모를 삭제할까요?</DialogTitle>
          <DialogDescription className="text-body text-muted-foreground">삭제하면 되돌릴 수 없어요.</DialogDescription>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setRemoving(null)}>
              취소
            </Button>
            <Button
              variant="destructive"
              disabled={mutations.remove.isPending}
              onClick={() =>
                removing &&
                mutations.remove.mutate(removing, {
                  onSuccess: () => {
                    setRemoving(null);
                    toast.success("메모를 삭제했어요");
                  },
                  onError: fail("메모를 삭제하지 못했어요."),
                })
              }
            >
              삭제
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function NoteEditor({
  initial = "",
  submitLabel,
  pending,
  hint,
  onCancel,
  onSubmit,
}: {
  initial?: string;
  submitLabel: string;
  pending: boolean;
  hint?: string;
  onCancel?: () => void;
  onSubmit: (body: string, reset: () => void) => void;
}) {
  const [body, setBody] = useState(initial);
  const id = useId();
  const trimmed = body.trim();
  return (
    <div className="flex flex-col gap-2">
      <label htmlFor={id} className="sr-only">
        {onCancel ? "메모 고치기" : "새 메모"}
      </label>
      <Textarea
        id={id}
        value={body}
        maxLength={MAX}
        placeholder="이 날의 메모를 남겨요"
        onChange={(e) => setBody(e.target.value)}
        className="min-h-20"
      />
      <div className="flex items-center gap-3">
        <span className="flex-1 text-caption text-muted-foreground">{hint}</span>
        <span className="text-caption text-muted-foreground tabular-nums">
          {body.length.toLocaleString("ko-KR")} / {MAX.toLocaleString("ko-KR")}
        </span>
        {onCancel ? (
          <Button variant="outline" size="sm" onClick={onCancel}>
            취소
          </Button>
        ) : null}
        <Button
          size="sm"
          disabled={!trimmed || trimmed === initial.trim() || pending}
          onClick={() => onSubmit(trimmed, () => setBody(""))}
        >
          {submitLabel}
        </Button>
      </div>
    </div>
  );
}
