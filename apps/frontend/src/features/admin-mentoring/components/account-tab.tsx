import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { CalendarRange, History, Plus, SlidersHorizontal, Wallet } from "lucide-react";
import { useState } from "react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { LoadMore } from "@/components/load-more";
import { SectionCard, SettingRow } from "@/components/section-card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { cohortSettingsQuery } from "@/features/admin-academy/api";
import { deltaText, remainingDelta, typeLabel } from "@/features/balances/labels";
import { formatKst, formatMinutes } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { teamLedgerQuery, type TeamTransaction } from "../team-detail-api";
import type { AdminTeam } from "../teams-api";
import { GrantSheet } from "./grant-sheet";
import { AdjustSheet, ValiditySheet, type AccountOwner } from "./team-sheets";

type Account = NonNullable<AdminTeam["account"]>;

const COPY = {
  team: {
    title: "팀 계좌",
    description: "팀원 누구나 이 계좌의 시간으로 팀 멘토링을 신청해요.",
    empty: "아직 팀 시간을 지급하지 않았어요",
    emptyHint: "시간을 지급하면 팀 계좌가 생기고 팀원이 팀 멘토링을 신청할 수 있어요.",
  },
  student: {
    title: "1:1 계좌",
    description: "이 수강생이 1:1 멘토링을 신청할 때 쓰는 시간이에요.",
    empty: "아직 1:1 시간을 지급하지 않았어요",
    emptyHint: "시간을 지급하면 1:1 계좌가 생기고 1:1 멘토링을 신청할 수 있어요.",
  },
} as const;

/**
 * 시간 계좌 탭 (F99·F101·A40): 팀 계좌 또는 수강생 1:1 계좌.
 * 계좌 요약 · [지급·차감 조정] · [기간 수정] · 원장. 계좌가 없으면 [시간 지급]
 */
export function AccountTab({
  kind,
  ownerId,
  label,
  account,
  cohortId,
  cohortTitle,
  canManage,
}: {
  kind: "team" | "student";
  ownerId: string;
  /** 팀 이름 또는 수강생 이름 */
  label: string;
  account: Account | null;
  cohortId: string;
  cohortTitle: string;
  canManage: boolean;
}) {
  const settings = useQuery(cohortSettingsQuery(cohortId));
  const [granting, setGranting] = useState(false);
  const copy = COPY[kind];
  if (!account) {
    return (
      <>
        <EmptyState
          icon={Wallet}
          title={copy.empty}
          description={
            <span className="flex flex-col items-center gap-4">
              {copy.emptyHint}
              {canManage ? (
                <Button onClick={() => setGranting(true)}>
                  <Plus aria-hidden />
                  시간 지급
                </Button>
              ) : null}
            </span>
          }
        />
        {granting ? (
          <GrantSheet
            kind={kind}
            cohortId={cohortId}
            cohortTitle={cohortTitle}
            targets={[{ id: ownerId, label }]}
            allCount={1}
            defaultMinutes={
              (kind === "team" ? settings.data?.default_team_minutes : settings.data?.default_1on1_minutes) ?? 0
            }
            onClose={() => setGranting(false)}
          />
        ) : null}
      </>
    );
  }
  return <AccountView kind={kind} owner={{ label, account }} cohortId={cohortId} canManage={canManage} />;
}

function AccountView({
  kind,
  owner,
  cohortId,
  canManage,
}: {
  kind: "team" | "student";
  owner: AccountOwner;
  cohortId: string;
  canManage: boolean;
}) {
  const [sheet, setSheet] = useState<"adjust" | "validity" | null>(null);
  const a = owner.account;
  return (
    <div className="flex flex-col gap-5">
      <SectionCard
        icon={Wallet}
        title={COPY[kind].title}
        description={COPY[kind].description}
        action={
          canManage ? (
            <div className="flex gap-2">
              <Button variant="outline" onClick={() => setSheet("validity")}>
                <CalendarRange aria-hidden />
                기간 수정
              </Button>
              <Button onClick={() => setSheet("adjust")}>
                <SlidersHorizontal aria-hidden />
                지급·차감 조정
              </Button>
            </div>
          ) : null
        }
        rows
      >
        <SettingRow title="남은 시간">
          <span className="text-h3 text-foreground">{formatMinutes(a.remaining_minutes)}</span>
        </SettingRow>
        <SettingRow title="지급 합계" description="지급·조정을 모두 더한 시간">
          <span className="text-body-strong text-foreground">{formatMinutes(a.total_minutes)}</span>
        </SettingRow>
        <SettingRow title="차감 예정" description="승인 대기·예정 세션에 묶인 시간">
          <span className="text-body-strong text-foreground">{formatMinutes(a.held_minutes)}</span>
        </SettingRow>
        <SettingRow title="사용">
          <span className="text-body-strong text-foreground">{formatMinutes(a.used_minutes)}</span>
        </SettingRow>
        <SettingRow title="사용 기간">
          <span className="inline-flex items-center gap-2 text-body-strong text-foreground">
            {a.valid_from.replaceAll("-", ".")} ~ {a.valid_until.replaceAll("-", ".")}
            {a.is_expired ? <Badge variant="outline">만료</Badge> : null}
          </span>
        </SettingRow>
      </SectionCard>
      <SectionCard icon={History} title="지급·차감 내역" description="최신순" bodyClassName="p-0 md:p-0">
        <Ledger cohortId={cohortId} accountId={a.id} />
      </SectionCard>
      {sheet === "adjust" ? <AdjustSheet owner={owner} cohortId={cohortId} onClose={() => setSheet(null)} /> : null}
      {sheet === "validity" ? <ValiditySheet owner={owner} cohortId={cohortId} onClose={() => setSheet(null)} /> : null}
    </div>
  );
}

function Ledger({ cohortId, accountId }: { cohortId: string; accountId: string }) {
  const list = useInfiniteQuery(teamLedgerQuery(cohortId, accountId));
  const items = list.data?.pages.flat() ?? [];
  if (list.isPending) {
    return (
      <div className="flex justify-center py-10">
        <Spinner />
      </div>
    );
  }
  if (list.isError) return <ErrorState onRetry={() => void list.refetch()} />;
  if (items.length === 0)
    return <p className="px-6 py-8 text-center text-body text-muted-foreground">아직 내역이 없어요.</p>;
  return (
    <>
      <table aria-label="지급·차감 내역" className="w-full text-left">
        <thead className="bg-muted text-caption text-muted-foreground">
          <tr>
            <th scope="col" className="px-6 py-2.5 font-normal">
              일시
            </th>
            <th scope="col" className="px-4 py-2.5 font-normal">
              유형
            </th>
            <th scope="col" className="px-4 py-2.5 font-normal">
              변동
            </th>
            <th scope="col" className="px-4 py-2.5 font-normal">
              남은 시간
            </th>
            <th scope="col" className="px-4 py-2.5 font-normal">
              내용
            </th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {items.map((tx) => (
            <tr key={tx.id} className="text-body text-foreground">
              <td className="px-6 py-3.5 whitespace-nowrap">
                {tx.created_at ? formatKst(tx.created_at, "yyyy.MM.dd HH:mm") : "-"}
              </td>
              <td className="px-4 py-3.5">
                <TypeBadge tx={tx} />
              </td>
              <td className="px-4 py-3.5 whitespace-nowrap">
                <Delta tx={tx} />
              </td>
              <td className="px-4 py-3.5 whitespace-nowrap">{formatMinutes(tx.after_remaining)}</td>
              <td className="px-4 py-3.5">{tx.reason}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {list.hasNextPage ? (
        <LoadMore
          loading={list.isFetchingNextPage}
          label="이전 내역을 불러오는 중…"
          onVisible={() => void list.fetchNextPage()}
        />
      ) : null}
    </>
  );
}

function TypeBadge({ tx }: { tx: TeamTransaction }) {
  const { label, badge } = typeLabel(tx);
  return <Badge variant={badge}>{label}</Badge>;
}

function Delta({ tx }: { tx: TeamTransaction }) {
  const delta = remainingDelta(tx);
  return <span className={cn(delta !== null && delta > 0 && "text-success-text")}>{deltaText(tx)}</span>;
}
