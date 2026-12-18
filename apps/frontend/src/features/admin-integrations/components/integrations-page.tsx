import { useQuery } from "@tanstack/react-query";
import { CircleAlert, CircleCheck, CircleX, Info, RefreshCw, SlidersHorizontal, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";
import { toast } from "sonner";

import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { integrationsQuery, useRecheckIntegrations, type IntegrationItem } from "../api";
import { errorText, INTEGRATIONS, needsAttention, STATE_BADGE } from "../labels";

const when = (at: string) => formatKst(at, "M월 d일 HH:mm");

/** 설정 › 외부 연결 (Figma `외부 연결 (FA-2 2차 초안)`, T66): 연결 6개 카드, 최고 관리자만 */
export function IntegrationsPage() {
  const overview = useQuery(integrationsQuery);
  const recheck = useRecheckIntegrations();
  const items = overview.data?.items ?? [];
  const attention = items.filter(needsAttention).length;

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        icon={SlidersHorizontal}
        title="외부 연결"
        meta={
          overview.data ? (
            <span className="flex items-center gap-1.5">
              {attention ? (
                <TriangleAlert aria-hidden className="size-4 text-warning-text" />
              ) : (
                <CircleCheck aria-hidden className="size-4 text-success-text" />
              )}
              {attention ? `${items.length}개 중 ${attention}개 확인 필요` : `${items.length}개 모두 정상`} · 점검{" "}
              {when(overview.data.checked_at)}
            </span>
          ) : null
        }
        actions={
          <Button
            variant="outline"
            onClick={() =>
              recheck.mutate(undefined, {
                onError: () => toast.error("점검하지 못했어요. 잠시 후 다시 시도해 주세요."),
              })
            }
            disabled={recheck.isPending || overview.isPending}
          >
            <RefreshCw aria-hidden className={cn(recheck.isPending && "animate-spin")} />
            다시 점검
          </Button>
        }
      />
      {overview.isPending ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : overview.isError ? (
        <ErrorState onRetry={() => void overview.refetch()} />
      ) : (
        <div className="grid grid-cols-3 items-start gap-6">
          {items.map((item) => (
            <IntegrationCard key={item.kind} item={item} />
          ))}
        </div>
      )}
    </div>
  );
}

function IntegrationCard({ item }: { item: IntegrationItem }) {
  const meta = INTEGRATIONS[item.kind];
  const badge = STATE_BADGE[item.state];
  const role =
    item.kind === "discord" && item.details.guild_count != null
      ? `${meta.role} · 서버 ${item.details.guild_count}개`
      : meta.role;
  return (
    <section
      aria-label={meta.name}
      className="flex flex-col overflow-hidden rounded-2xl border border-border bg-card shadow-sm"
    >
      <header className="flex items-center gap-3 px-5 pt-5 pb-4">
        <span className="inline-flex size-10 shrink-0 items-center justify-center rounded-xl border border-border bg-white">
          <img src={meta.logo} alt="" className="size-6" />
        </span>
        <span className="flex min-w-0 flex-1 flex-col">
          <h2 className="text-h3 text-foreground">{meta.name}</h2>
          <span className="truncate text-caption text-muted-foreground">{role}</span>
        </span>
        <Badge variant={badge.variant}>{badge.label}</Badge>
      </header>
      {item.state === "error" || item.state === "warning" ? <ProblemBox item={item} /> : null}
      <dl className="flex flex-col divide-y divide-border border-t border-border">
        <ValueRow item={item} />
        <Row label="최근 성공">
          {item.last_success ? (
            <Value main={when(item.last_success.at)} sub={item.last_success.detail} />
          ) : (
            <Value main="없음" />
          )}
        </Row>
        <Row label="최근 실패">
          {item.last_failure ? (
            <Value
              main={when(item.last_failure.at)}
              sub={`${item.last_failure.detail} · ${errorText(item.last_failure.error)}`}
            />
          ) : (
            <Value main="없음" />
          )}
        </Row>
        <Row label="환경 변수">
          {item.env.missing.length ? (
            <Value
              icon="warn"
              main={`빠진 값 ${item.env.missing.length}개`}
              sub={
                <span className="flex flex-wrap gap-1 pt-0.5">
                  {item.env.missing.map((name) => (
                    <code key={name} className="rounded bg-muted px-1.5 py-0.5 font-mono text-caption text-foreground">
                      {name}
                    </code>
                  ))}
                </span>
              }
            />
          ) : (
            <Value icon="ok" main="올바름" />
          )}
        </Row>
        <Row label="기능">
          <div className="flex flex-col gap-2">
            {meta.features.map((f) => (
              <div key={f.group} className="flex flex-col gap-1.5">
                <span className="text-caption text-muted-foreground">{f.group}</span>
                <ul aria-label={`${f.group} 기능`} className="flex flex-wrap gap-1.5">
                  {f.items.map((label) => (
                    <li key={label}>
                      <Badge variant="outline">{label}</Badge>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </Row>
      </dl>
    </section>
  );
}

/** 오류·확인 필요 카드 머리 아래 안내 (Figma HRD-Net 카드) */
function ProblemBox({ item }: { item: IntegrationItem }) {
  const error = item.state === "error";
  const Icon = error ? CircleX : TriangleAlert;
  const reason = item.error ? errorText(item.error) : "원인을 알 수 없음";
  return (
    <div
      role="alert"
      className={cn(
        "mx-5 mb-4 flex gap-2 rounded-xl border px-3 py-2.5",
        error ? "border-destructive/35 bg-destructive/10" : "border-warning/45 bg-warning/15",
      )}
    >
      <Icon
        aria-hidden
        className={cn("mt-0.5 size-4 shrink-0", error ? "text-destructive-text" : "text-warning-text")}
      />
      <span className="flex flex-col gap-0.5">
        <span className="text-body-strong text-foreground">{error ? "점검 호출이 실패했어요" : "확인이 필요해요"}</span>
        <span className="text-caption text-muted-foreground">{reason}</span>
      </span>
    </div>
  );
}

/** 연결마다 다른 첫 줄: 워크스페이스·봇·위임 범위·Base·받은 해 (HRD-Net은 없음) */
function ValueRow({ item }: { item: IntegrationItem }) {
  const d = item.details;
  const scopes = d.scopes ?? [];
  const years = d.holiday_years ?? [];
  if (item.state === "test_mode")
    return (
      <Row label="상태">
        <Value icon="info" main="시험 모드" sub={`${item.env.driver ?? ""} 드라이버라 실제로 호출하지 않아요`} />
      </Row>
    );
  if (item.state === "not_configured")
    return (
      <Row label="상태">
        <Value icon="error" main="설정되지 않았어요" sub="환경 변수를 넣은 뒤 다시 점검해 주세요" />
      </Row>
    );
  switch (item.kind) {
    case "slack":
      return d.workspace_name ? (
        <Row label="워크스페이스">
          <Value
            icon={d.workspace_matches ? "ok" : "warn"}
            main={`${d.workspace_name} 워크스페이스`}
            sub={d.workspace_matches ? "설정한 워크스페이스와 같아요" : "설정한 워크스페이스와 달라요"}
          />
        </Row>
      ) : null;
    case "discord":
      return d.bot_name ? (
        <Row label="봇">
          <Value main={d.bot_name} />
        </Row>
      ) : null;
    case "google": {
      if (!scopes.length) return null;
      const names = { mail: "메일", meet: "Meet", drive: "Drive" } as const;
      const denied = scopes.filter((s) => !s.ok).map((s) => names[s.name]);
      const all = scopes.map((s) => names[s.name]).join("·");
      return (
        <Row label="위임 범위">
          {denied.length ? (
            <Value icon="error" main={`${denied.join("·")} 허용 안 됨`} sub={`확인한 범위: ${all}`} />
          ) : (
            <Value icon="ok" main={`${all} 모두 허용`} sub="위임 계정으로 확인했어요" />
          )}
        </Row>
      );
    }
    case "airtable":
      return item.state === "connected" ? (
        <Row label="Base">
          <Value icon="ok" main="명단 Base 읽기 가능" sub="수강생 테이블 확인" />
        </Row>
      ) : null;
    case "data_go_kr":
      return years.length ? (
        <Row label="받은 해">
          <Value
            main={years.map((y) => `${y.year}년`).join(" · ")}
            sub={`공휴일 ${years.map((y) => `${y.holiday_count}일`).join(" · ")}`}
          />
        </Row>
      ) : (
        <Row label="받은 해">
          <Value main="없음" sub="아직 가져온 공휴일이 없어요" />
        </Row>
      );
    default:
      return null;
  }
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex gap-3 px-5 py-3.5">
      <dt className="w-[88px] shrink-0 text-body-strong text-foreground">{label}</dt>
      <dd className="min-w-0 flex-1">{children}</dd>
    </div>
  );
}

const ICONS = {
  ok: { Icon: CircleCheck, className: "text-success-text", label: "정상" },
  warn: { Icon: CircleAlert, className: "text-warning-text", label: "확인 필요" },
  error: { Icon: CircleX, className: "text-destructive-text", label: "오류" },
  info: { Icon: Info, className: "text-info-text", label: "안내" },
} as const;

function Value({ main, sub, icon }: { main: string; sub?: ReactNode; icon?: keyof typeof ICONS }) {
  const mark = icon ? ICONS[icon] : undefined;
  return (
    <div className="flex items-start gap-1.5">
      {mark ? <mark.Icon aria-label={mark.label} className={cn("mt-0.5 size-4 shrink-0", mark.className)} /> : null}
      <span className="flex min-w-0 flex-col break-keep">
        <span className="text-body text-foreground">{main}</span>
        {sub ? <span className="text-caption break-words text-muted-foreground">{sub}</span> : null}
      </span>
    </div>
  );
}
