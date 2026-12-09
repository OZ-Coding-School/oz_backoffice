import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { LayoutDashboard, RefreshCw } from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { formatKst } from "@/lib/datetime";

import { bootcampDashboardQuery } from "../dashboard";
import { CohortPanel, CohortStatusTable } from "./dashboard-cohorts";
import { IssuesCard, SummaryTiles, TodayCard, TrendCard } from "./dashboard-monitoring";
import { UpcomingCard } from "./dashboard-upcoming";

export interface DashboardSearch {
  /** 상단 과정 선택기 (F165) */
  bootcamp?: string;
  /** 기수 패널 */
  cohort?: string;
}

/**
 * 디스코드 › 대시보드 (F164·F165): 고른 과정의 종료 전 기수만.
 * 요약 3칸 → 확인할 문제 → 오늘 실행 | 앞으로 7일 → 최근 14일 추이 → 기수별 현황(행 → 기수 패널).
 */
export function DiscordDashboardPage({ search }: { search: DashboardSearch }) {
  const navigate = useNavigate();
  const bootcampId = search.bootcamp;
  const dashboard = useQuery({ ...bootcampDashboardQuery(bootcampId ?? ""), enabled: !!bootcampId });
  const data = dashboard.data;
  const go = (cohort: string | undefined) =>
    void navigate({ to: "/admin/discord/dashboard", search: { bootcamp: bootcampId, cohort }, replace: !cohort });
  const panelRow = data?.cohorts.find((c) => c.cohort.id === search.cohort);

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        icon={LayoutDashboard}
        title={data ? `${data.bootcamp.name} 대시보드` : "대시보드"}
        description={
          data
            ? `종료 전 기수의 디스코드 서버·봇 작업 현황이에요. ${formatKst(data.generated_at, "HH:mm")} 기준`
            : "과정별 디스코드 운영 현황을 봐요."
        }
        actions={
          data ? (
            <Button
              variant="outline"
              size="sm"
              disabled={dashboard.isFetching}
              onClick={() => void dashboard.refetch()}
            >
              <RefreshCw className={dashboard.isFetching ? "animate-spin" : undefined} />
              새로고침
            </Button>
          ) : null
        }
      />
      {!bootcampId ? (
        <EmptyState
          icon={LayoutDashboard}
          title="볼 수 있는 과정이 없어요"
          description="종료 전 기수가 있는 담당 과정이 생기면 여기에 보여요."
        />
      ) : dashboard.isPending ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : dashboard.isError || !data ? (
        <ErrorState onRetry={() => void dashboard.refetch()} />
      ) : (
        <>
          <SummaryTiles summary={data.summary} />
          {data.issues ? <IssuesCard issues={data.issues} /> : null}
          <div className="grid grid-cols-[minmax(0,3fr)_minmax(0,2fr)] gap-6">
            {data.today ? <TodayCard rows={data.today} now={new Date(data.generated_at)} /> : null}
            <UpcomingCard
              bootcampId={bootcampId}
              onPickCohort={(id) => go(id)}
              className={data.today ? undefined : "col-span-2"}
            />
          </div>
          {data.trend ? <TrendCard trend={data.trend} /> : null}
          <CohortStatusTable rows={data.cohorts} selected={search.cohort} onSelect={(id) => go(id)} />
          {panelRow ? (
            <CohortPanel row={panelRow} bootcampName={data.bootcamp.name} onClose={() => go(undefined)} />
          ) : null}
        </>
      )}
    </div>
  );
}
