import { useInfiniteQuery } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";

import { ErrorState } from "@/components/error-state";
import { LoadMore } from "@/components/load-more";
import { PanelHead, PanelSection } from "@/components/panel";
import { Badge } from "@/components/ui/badge";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { formatKst } from "@/lib/datetime";

import { attendanceChangesQuery } from "../api";
import { CHANGE_KIND } from "../labels";

/** 설정 변경 이력 패널 (T29): 기수 설정 저장과 과정 알림 채널 변경, 최신순. 복원은 하지 않는다 */
export function ChangesSheet({
  cohortId,
  title,
  open,
  onClose,
}: {
  cohortId: string;
  title: string;
  open: boolean;
  onClose: () => void;
}) {
  return (
    <Sheet open={open} onOpenChange={(next) => !next && onClose()}>
      <SheetContent aria-describedby={undefined}>
        <PanelHead title="변경 이력" description={`${title} 출결 설정`} onClose={onClose} />
        {open ? <ChangeList cohortId={cohortId} /> : null}
      </SheetContent>
    </Sheet>
  );
}

function ChangeList({ cohortId }: { cohortId: string }) {
  const changes = useInfiniteQuery(attendanceChangesQuery(cohortId));
  const items = changes.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <div className="flex flex-1 flex-col gap-3 overflow-y-auto bg-muted/40 p-5">
      {changes.isPending ? (
        <div className="flex justify-center py-8">
          <Spinner />
        </div>
      ) : changes.isError ? (
        <ErrorState onRetry={() => void changes.refetch()} />
      ) : items.length === 0 ? (
        <p className="py-10 text-center text-body text-muted-foreground">아직 바뀐 적이 없어요.</p>
      ) : (
        <>
          {items.map((item) => (
            <PanelSection key={item.id} title={formatKst(item.created_at, "yyyy.M.d HH:mm")}>
              <div className="flex items-center gap-2 text-body-sm text-muted-foreground">
                <Badge variant="default">{CHANGE_KIND[item.kind] ?? item.kind}</Badge>
                <span>{item.actor_name ?? "시스템"}</span>
              </div>
              {item.changes.length ? (
                <ul className="flex flex-col gap-1.5">
                  {item.changes.map((c) => (
                    <li key={c.field} className="grid grid-cols-[7rem_minmax(0,1fr)] items-start gap-2 text-body-sm">
                      <span className="text-muted-foreground">{c.label}</span>
                      <span className="flex flex-wrap items-center gap-1.5 text-foreground">
                        <span className="text-muted-foreground line-through">{c.before ?? "없음"}</span>
                        <ArrowRight aria-label="에서" className="size-3.5 text-muted-foreground" />
                        <span className="text-body-strong">{c.after ?? "없음"}</span>
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-body-sm text-muted-foreground">바뀐 칸 없이 저장했어요.</p>
              )}
            </PanelSection>
          ))}
          {changes.hasNextPage ? (
            <LoadMore
              loading={changes.isFetchingNextPage}
              label="불러오는 중…"
              onVisible={() => void changes.fetchNextPage()}
            />
          ) : null}
        </>
      )}
    </div>
  );
}
