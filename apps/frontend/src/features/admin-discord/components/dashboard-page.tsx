import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { LayoutDashboard } from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import { PageHeader } from "@/components/page-header";
import { Spinner } from "@/components/ui/spinner";
import { hasPermission, hasPermissionIn, staffAccessQuery } from "@/features/staff/api";

import { rememberDashboardScope, type DashboardDays } from "../dashboard";
import { BootcampDashboardView } from "./dashboard-bootcamp";
import { CohortDashboardView } from "./dashboard-cohort";

export interface DashboardSearch {
  /** 과정 대시보드 ('과정 전체') */
  bootcamp?: string;
  /** 기수 대시보드 */
  cohort?: string;
  /** 과정 대시보드 추이 기간 (기본 14) */
  days?: DashboardDays;
  /** 기수별 현황 표에 종료 기수도 */
  ended?: boolean;
}

/**
 * 디스코드 › 대시보드 (F164): 상단 과정-기수 선택기로 '과정 전체'면 과정 대시보드, 기수면 기수 대시보드.
 */
export function DiscordDashboardPage({ search }: { search: DashboardSearch }) {
  const navigate = useNavigate();
  const access = useQuery(staffAccessQuery);
  const a = access.data;
  const cohort = a?.cohorts.find((c) => c.id === search.cohort);
  const bootcampName =
    cohort?.bootcamp_name ?? a?.cohorts.find((c) => c.bootcamp_id === search.bootcamp)?.bootcamp_name ?? null;
  const pickCohort = (id: string) => {
    rememberDashboardScope({ cohort: id });
    void navigate({ to: "/admin/discord/dashboard", search: { cohort: id } });
  };

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        icon={LayoutDashboard}
        title="대시보드"
        description={
          cohort
            ? `${cohort.bootcamp_name} ${cohort.cohort_number}기의 디스코드 서버·봇 작업 현황이에요.`
            : bootcampName
              ? `${bootcampName} 과정 기수들의 디스코드 운영 현황이에요.`
              : "과정·기수별 디스코드 운영 현황을 봐요."
        }
      />
      {!a ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : search.cohort ? (
        <CohortDashboardView
          key={search.cohort}
          cohortId={search.cohort}
          bootcampId={cohort?.bootcamp_id ?? null}
          can={{
            guild: cohort ? hasPermissionIn(a, "discord.guild.read", cohort) : hasPermission(a, "discord.guild.read"),
            task: cohort ? hasPermissionIn(a, "discord.task.read", cohort) : hasPermission(a, "discord.task.read"),
            template: hasPermission(a, "discord.guild_template.read"),
          }}
        />
      ) : search.bootcamp ? (
        <BootcampDashboardView
          key={search.bootcamp}
          bootcampId={search.bootcamp}
          search={{ days: search.days, ended: search.ended }}
          canReadTasks={hasPermission(a, "discord.task.read")}
          onSearch={(next) =>
            void navigate({
              to: "/admin/discord/dashboard",
              search: { bootcamp: search.bootcamp, ...next },
              replace: true,
            })
          }
          onPickCohort={pickCohort}
        />
      ) : (
        <EmptyState
          icon={LayoutDashboard}
          title="볼 수 있는 과정이 없어요"
          description="담당 과정·기수가 생기면 여기에 보여요."
        />
      )}
    </div>
  );
}
