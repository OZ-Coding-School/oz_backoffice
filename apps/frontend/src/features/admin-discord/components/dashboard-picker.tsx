import { useQuery } from "@tanstack/react-query";
import { useNavigate, useRouterState } from "@tanstack/react-router";
import { BookOpen, Check, ChevronDown } from "lucide-react";
import { Popover as PopoverPrimitive } from "radix-ui";
import { useState } from "react";

import { staffAccessQuery } from "@/features/staff/api";
import { formatKst } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { dashboardBootcamps, rememberDashboardBootcamp } from "../dashboard";

/**
 * 디스코드 대시보드의 과정 선택기 (F164·F165): 상단 막대에 두고 `/admin/discord/dashboard`에서만 보인다.
 * 종료 전 기수가 있는 과정만 고를 수 있다.
 */
export function DiscordBootcampPicker() {
  const location = useRouterState({ select: (s) => s.location });
  const navigate = useNavigate();
  const access = useQuery(staffAccessQuery);
  const [open, setOpen] = useState(false);
  const [today] = useState(() => formatKst(Date.now(), "yyyy-MM-dd"));
  if (location.pathname !== "/admin/discord/dashboard") return null;
  const search = location.search as Record<string, unknown>;
  const value = typeof search.bootcamp === "string" ? search.bootcamp : undefined;
  const list = dashboardBootcamps(access.data?.cohorts ?? [], today);
  const shown = list.find((b) => b.id === value)?.name ?? "과정 고르기";
  return (
    <>
      <PopoverPrimitive.Root open={open} onOpenChange={setOpen}>
        <PopoverPrimitive.Trigger
          aria-label={`과정: ${shown}`}
          className="flex items-center gap-2.5 rounded-lg bg-sidebar-accent py-1.5 pr-2.5 pl-3 text-left text-sidebar-accent-foreground outline-none hover:brightness-95 focus-visible:ring-2 focus-visible:ring-ring"
        >
          <BookOpen aria-hidden className="size-4 shrink-0" />
          <span className="flex flex-col">
            <span className="text-caption">과정</span>
            <span className="text-body-strong">{shown}</span>
          </span>
          <ChevronDown aria-hidden className="size-4 shrink-0" />
        </PopoverPrimitive.Trigger>
        <PopoverPrimitive.Portal>
          <PopoverPrimitive.Content
            align="start"
            sideOffset={6}
            className="z-50 flex max-h-96 w-80 flex-col overflow-y-auto rounded-2xl border border-border bg-popover p-2 shadow-lg"
          >
            {list.length === 0 ? (
              <p className="px-2.5 py-6 text-center text-body-sm text-muted-foreground">
                종료 전 기수가 있는 과정이 없어요.
              </p>
            ) : (
              <ul aria-label="과정" className="flex flex-col">
                {list.map((b) => {
                  const on = b.id === value;
                  return (
                    <li key={b.id}>
                      <button
                        type="button"
                        aria-pressed={on}
                        onClick={() => {
                          rememberDashboardBootcamp(b.id);
                          setOpen(false);
                          void navigate({ to: "/admin/discord/dashboard", search: { bootcamp: b.id } });
                        }}
                        className={cn(
                          "flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring",
                          on && "bg-sidebar-accent text-sidebar-accent-foreground hover:bg-sidebar-accent",
                        )}
                      >
                        <span className="flex min-w-0 flex-1 flex-col">
                          <span className={cn("truncate text-body", on ? "text-body-strong" : "text-foreground")}>
                            {b.name}
                          </span>
                          <span className="text-caption text-muted-foreground">
                            {b.cohorts.map((c) => `${c.cohort_number}기`).join(" · ")}
                          </span>
                        </span>
                        {b.ongoing > 0 ? (
                          <span className="rounded-full bg-success-subtle px-1.5 text-caption-strong text-success-text">
                            진행 {b.ongoing}
                          </span>
                        ) : null}
                        {on ? <Check aria-hidden className="size-4" /> : null}
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </PopoverPrimitive.Content>
        </PopoverPrimitive.Portal>
      </PopoverPrimitive.Root>
      <span aria-hidden className="mx-2 h-6 w-px bg-border" />
    </>
  );
}
