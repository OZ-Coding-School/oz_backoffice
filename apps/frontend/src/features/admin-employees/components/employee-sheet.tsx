import { zodResolver } from "@hookform/resolvers/zod";
import { useBlocker } from "@tanstack/react-router";
import { useId, useMemo, useState } from "react";
import { Controller, useForm, useWatch, type UseFormReturn } from "react-hook-form";
import { toast } from "sonner";

import { ApiError } from "@/api/errors";
import { PanelHead, PanelList, PanelRow as Row, PanelSection as Section } from "@/components/panel";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { Switch } from "@/components/ui/switch";
import { withAllCohorts } from "@/features/admin-staff-registrations/api";
import { EMPLOYMENT_TYPE_LABELS } from "@/features/auth/messages";
import { bootcampCohorts, NO_TEAM, scopeOf, teamsOf, type StaffOptions } from "@/features/auth/staff-api";
import { staffFormValues } from "@/features/auth/staff-form";
import { hasPermission, type StaffAccess } from "@/features/staff/api";
import { cn } from "@/lib/utils";

import { assignmentName, DATA_SCOPE_LABELS, useUpdateEmployee, type Employee } from "../api";
import { employeeFormSchema as schema, payload, type Editable, type EmployeeFormValues as Values } from "../form";
import { NO_TEAM_LABEL } from "../groups";

const SCOPE_TITLES = { COURSE: "담당 과정", COHORT: "담당 기수" } as const;
const DISCORD_HELP =
  "디스코드 메시지의 {운영 매니저}·{조교} 태그가 이 사용자를 멘션해요. 디스코드 개발자 모드에서 프로필을 우클릭해 'ID 복사'로 얻어요.";
const SLACK_HELP =
  "출결 알림에서 이 직원을 태그하고, 출결 Slack 채널을 만들 때 초대해요. Slack에서 프로필을 열고 ⋯ → '멤버 ID 복사'로 얻어요.";
const SUPER_ADMIN_HELP = "직위와 상관없이 모든 권한과 모든 데이터를 볼 수 있어요. 최고 관리자만 바꿀 수 있어요.";
const DATA_SCOPE_HELP =
  "직위에 따라 정해져요. '담당 과정·기수만'이면 담당한 과정·기수의 데이터만, '모든 과정·기수'면 전체를 볼 수 있어요.";
const POSITION_HELP =
  "직위를 바꾸면 권한·데이터 범위·담당 방식이 바뀌어요. 담당 방식이 달라지면 담당을 다시 골라야 해요.";
const superAdminLabel = (on: boolean) => (on ? "지정됨" : "지정 안 됨");

/** 직원 상세·수정 슬라이드 패널 (F67). 수정은 같은 패널에서 조회와 같은 섹션·줄 구성으로 한다 */
export function EmployeeSheet({
  employee,
  options,
  access,
  onClose,
}: {
  employee: Employee;
  options: StaffOptions;
  access: StaffAccess;
  onClose: () => void;
}) {
  const editable: Editable = {
    org: hasPermission(access, "org.employee.manage"),
    assign: hasPermission(access, "staff.assignment.manage"),
    superAdmin: access.is_super_admin,
  };
  const canEdit = editable.org || editable.assign || editable.superAdmin;
  const [editing, setEditing] = useState(false);
  const name = employee.user?.name ?? "직원";

  return (
    <Sheet open onOpenChange={(open) => (open ? undefined : onClose())}>
      <SheetContent aria-describedby={undefined}>
        <PanelHead
          title={name}
          description={employee.user?.email ?? "—"}
          badges={
            <>
              {employee.is_super_admin ? <Badge variant="primary">최고 관리자</Badge> : null}
              {editing ? <Badge variant="info">수정 중</Badge> : null}
            </>
          }
          actions={
            canEdit && !editing ? (
              <Button variant="outline" size="sm" onClick={() => setEditing(true)}>
                수정
              </Button>
            ) : null
          }
          onClose={onClose}
        />
        {editing ? (
          <EmployeeForm
            employee={employee}
            options={options}
            access={access}
            editable={editable}
            onDone={() => setEditing(false)}
          />
        ) : (
          <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-6">
            <EmployeeView employee={employee} options={options} />
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
}

function names(options: StaffOptions, e: Pick<Employee, "department_id" | "team_id" | "position_id">) {
  return {
    department: options.departments.find((d) => d.id === e.department_id)?.name ?? "—",
    team: e.team_id ? (options.teams.find((t) => t.id === e.team_id)?.name ?? "—") : NO_TEAM_LABEL,
    position: options.positions.find((p) => p.id === e.position_id)?.name ?? "—",
  };
}

function EmployeeView({ employee, options }: { employee: Employee; options: StaffOptions }) {
  const n = names(options, employee);
  const scope = scopeOf(options, employee.position_id);
  const assignments = employee.assignments ?? [];
  return (
    <>
      <Section title="소속">
        <Row label="부서">{n.department}</Row>
        <Row label="팀">{n.team}</Row>
        <Row label="고용 형태">{EMPLOYMENT_TYPE_LABELS[employee.employment_type] ?? employee.employment_type}</Row>
      </Section>
      <Section title="직위·권한">
        <Row label="직위">{n.position}</Row>
        <Row label="데이터 범위" help={DATA_SCOPE_HELP}>
          {DATA_SCOPE_LABELS[employee.data_scope]}
        </Row>
        <Row label="최고 관리자" help={SUPER_ADMIN_HELP}>
          {superAdminLabel(employee.is_super_admin)}
        </Row>
      </Section>
      {scope ? (
        <Section title={SCOPE_TITLES[scope]}>
          {assignments.length ? (
            <PanelList
              label={SCOPE_TITLES[scope]}
              items={assignments.map((a) => ({ id: a.staff_id, name: assignmentName(a) }))}
            />
          ) : (
            <p className="text-body text-muted-foreground">담당이 없어요.</p>
          )}
        </Section>
      ) : null}
      <Section title="외부 연동 정보">
        <Row label="디스코드 ID" help={DISCORD_HELP}>
          <span className="break-all">{employee.discord_user_id ?? "—"}</span>
        </Row>
        <Row label="Slack 멤버 ID" help={SLACK_HELP}>
          <span className="break-all">{employee.slack_member_id ?? "—"}</span>
        </Row>
      </Section>
    </>
  );
}

function errorText(e: unknown): string {
  if (e instanceof ApiError && e.code === "employee_discord_id_taken") return "다른 직원이 이미 쓰는 디스코드 ID예요.";
  if (e instanceof ApiError && e.code === "employee_slack_id_taken") return "다른 직원이 이미 쓰는 Slack 멤버 ID예요.";
  return e instanceof ApiError ? e.message : "저장하지 못했어요. 잠시 후 다시 시도해 주세요.";
}

function EmployeeForm({
  employee,
  options: baseOptions,
  access,
  editable,
  onDone,
}: {
  employee: Employee;
  options: StaffOptions;
  access: StaffAccess;
  editable: Editable;
  onDone: () => void;
}) {
  // 지금 담당 기수는 다른 직원이 고를 수 없는 기수라 선택지에 없으니 담당 기수로 보충한다 (A63)
  const options = useMemo(() => {
    const current = employee.assignments?.find((a) => a.cohort_id)?.cohort_id;
    return withAllCohorts(
      baseOptions,
      access.cohorts.filter((c) => c.id === current),
    );
  }, [baseOptions, access.cohorts, employee.assignments]);
  const initial = useMemo<Values>(
    () => ({
      ...staffFormValues(options, {
        department_id: employee.department_id,
        team_id: employee.team_id,
        position_id: employee.position_id,
        employment_type: employee.employment_type,
        assignments: (employee.assignments ?? []).map((a) => ({ bootcamp_id: a.bootcamp_id, cohort_id: a.cohort_id })),
      }),
      is_super_admin: employee.is_super_admin,
      discord_user_id: employee.discord_user_id ?? "",
      slack_member_id: employee.slack_member_id ?? "",
    }),
    [options, employee],
  );
  const form = useForm<Values>({ resolver: zodResolver(schema), defaultValues: initial });
  const update = useUpdateEmployee(employee.id);
  const [error, setError] = useState<string | null>(null);
  const dirty = form.formState.isDirty;

  const blocker = useBlocker({
    shouldBlockFn: () => dirty && !update.isPending,
    enableBeforeUnload: () => dirty,
    withResolver: true,
  });

  const onSubmit = form.handleSubmit(async (v) => {
    setError(null);
    const body = payload(options, initial, v, editable);
    if (Object.keys(body).length === 0) return onDone();
    try {
      await update.mutateAsync(body);
      form.reset(v);
      toast.success(`${employee.user?.name ?? "직원"}님 정보를 저장했어요`);
      onDone();
    } catch (e) {
      setError(errorText(e));
    }
  });

  return (
    <form aria-label="직원 수정" noValidate onSubmit={(e) => void onSubmit(e)} className="flex min-h-0 flex-1 flex-col">
      <div className="flex flex-1 flex-col gap-4 overflow-y-auto p-6">
        <FormSections form={form} options={options} employee={employee} editable={editable} />
        {error ? <Alert variant="error" title={error} /> : null}
      </div>
      <div className="flex justify-end gap-2 border-t border-border px-6 py-3">
        <Button type="button" variant="outline" onClick={onDone}>
          취소
        </Button>
        <Button type="submit" disabled={update.isPending}>
          저장
        </Button>
      </div>
      <Dialog open={blocker.status === "blocked"} onOpenChange={(open) => (open ? undefined : blocker.reset?.())}>
        <DialogContent className="flex max-w-110 flex-col gap-4 p-6">
          <DialogTitle className="text-h2 text-foreground">저장하지 않은 변경이 있어요</DialogTitle>
          <DialogDescription className="text-body text-muted-foreground">
            닫으면 고친 내용이 사라져요.
          </DialogDescription>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => blocker.reset?.()}>
              계속 고치기
            </Button>
            <Button variant="destructive" onClick={() => blocker.proceed?.()}>
              버리고 닫기
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </form>
  );
}

function FormSections({
  form,
  options,
  employee,
  editable,
}: {
  form: UseFormReturn<Values>;
  options: StaffOptions;
  employee: Employee;
  editable: Editable;
}) {
  const id = useId();
  const { errors } = form.formState;
  const [departmentId, positionId, cohortBootcampId, cohortId, superAdmin] = useWatch({
    control: form.control,
    name: ["department_id", "position_id", "cohort_bootcamp_id", "cohort_id", "is_super_admin"],
  });
  const n = names(options, employee);
  const scope = positionId ? scopeOf(options, positionId) : null;
  const clearAssignments = () => {
    form.setValue("bootcamp_ids", [], { shouldDirty: true });
    form.setValue("cohort_bootcamp_id", "", { shouldDirty: true });
    form.setValue("cohort_id", "", { shouldDirty: true });
  };
  const bootcamps = [...options.bootcamps].sort((a, b) => a.name.localeCompare(b.name, "ko"));
  const currentCohort = employee.assignments?.find((a) => a.cohort_id);

  return (
    <>
      <Section title="소속">
        {editable.org ? (
          <>
            <SelectRow
              form={form}
              name="department_id"
              label="부서"
              id={`${id}-department`}
              items={[...options.departments]
                .sort((a, b) => a.name.localeCompare(b.name, "ko"))
                .map((d) => ({ value: d.id, label: d.name }))}
              onChange={() => form.setValue("team_id", "", { shouldDirty: true })}
            />
            <SelectRow
              form={form}
              name="team_id"
              label="팀"
              id={`${id}-team`}
              placeholder="팀을 선택하세요"
              error={errors.team_id?.message}
              items={[
                ...teamsOf(options, departmentId).map((t) => ({ value: t.id, label: t.name })),
                { value: NO_TEAM, label: NO_TEAM_LABEL },
              ]}
            />
            <SelectRow
              form={form}
              name="employment_type"
              label="고용 형태"
              id={`${id}-employment`}
              items={options.employment_types.map((t) => ({ value: t, label: EMPLOYMENT_TYPE_LABELS[t] ?? t }))}
            />
          </>
        ) : (
          <>
            <Row label="부서">{n.department}</Row>
            <Row label="팀">{n.team}</Row>
            <Row label="고용 형태">{EMPLOYMENT_TYPE_LABELS[employee.employment_type] ?? employee.employment_type}</Row>
          </>
        )}
      </Section>
      <Section title="직위·권한">
        {editable.org ? (
          <SelectRow
            form={form}
            name="position_id"
            label="직위"
            id={`${id}-position`}
            help={POSITION_HELP}
            items={options.positions.map((p) => ({ value: p.id, label: p.name }))}
            onChange={clearAssignments}
          />
        ) : (
          <Row label="직위">{n.position}</Row>
        )}
        <Row label="데이터 범위" help={DATA_SCOPE_HELP}>
          {positionId === employee.position_id ? (
            DATA_SCOPE_LABELS[employee.data_scope]
          ) : (
            <span className="text-body text-muted-foreground">저장하면 바뀐 직위의 범위를 따라요</span>
          )}
        </Row>
        {editable.superAdmin ? (
          <Row label="최고 관리자" htmlFor={`${id}-super`} help={SUPER_ADMIN_HELP}>
            <span className="flex h-9 items-center gap-2.5">
              <Switch
                id={`${id}-super`}
                aria-label="최고 관리자"
                checked={superAdmin}
                onCheckedChange={(on) => form.setValue("is_super_admin", on, { shouldDirty: true })}
              />
              <span aria-hidden>{superAdminLabel(superAdmin)}</span>
            </span>
          </Row>
        ) : (
          <Row label="최고 관리자" help={SUPER_ADMIN_HELP}>
            {superAdminLabel(employee.is_super_admin)}
          </Row>
        )}
      </Section>
      {scope === "COURSE" ? (
        <Section title={SCOPE_TITLES.COURSE}>
          <CourseField form={form} bootcamps={bootcamps} editable={editable.assign} employee={employee} />
          {errors.bootcamp_ids?.message ? (
            <p className="text-caption text-destructive-text">{errors.bootcamp_ids.message}</p>
          ) : null}
        </Section>
      ) : null}
      {scope === "COHORT" ? (
        <Section title={SCOPE_TITLES.COHORT}>
          {editable.assign ? (
            <>
              <SelectRow
                form={form}
                name="cohort_bootcamp_id"
                label="과정"
                id={`${id}-cohort-bootcamp`}
                placeholder="과정을 선택하세요"
                items={bootcamps.map((b) => ({ value: b.id, label: b.name }))}
                onChange={() => form.setValue("cohort_id", "", { shouldDirty: true })}
              />
              <SelectRow
                form={form}
                name="cohort_id"
                label="기수"
                id={`${id}-cohort`}
                placeholder={cohortBootcampId ? "기수를 선택하세요" : "과정을 먼저 고르세요"}
                disabled={!cohortBootcampId}
                items={bootcampCohorts(options, cohortBootcampId).map((c) => ({
                  value: c.id,
                  label: `${c.cohort_number}기`,
                }))}
              />
              {currentCohort && !cohortId && positionId === employee.position_id ? (
                <p className="text-caption text-muted-foreground">지금 담당: {assignmentName(currentCohort)}</p>
              ) : null}
            </>
          ) : (
            <Row label="기수">
              {(employee.assignments ?? []).map(assignmentName).join(", ") || (
                <span className="text-body text-muted-foreground">없음</span>
              )}
            </Row>
          )}
        </Section>
      ) : null}
      <Section title="외부 연동 정보">
        <Row label="디스코드 ID" htmlFor={`${id}-discord`} help={DISCORD_HELP}>
          {editable.org ? (
            <>
              <Input
                id={`${id}-discord`}
                inputMode="numeric"
                maxLength={20}
                placeholder="사용자 ID (숫자)"
                aria-invalid={!!errors.discord_user_id}
                className="font-normal"
                {...form.register("discord_user_id")}
              />
              {errors.discord_user_id ? (
                <p className="mt-1 text-caption font-normal text-destructive-text">{errors.discord_user_id.message}</p>
              ) : null}
            </>
          ) : (
            <span className="break-all">{employee.discord_user_id ?? "—"}</span>
          )}
        </Row>
        <Row label="Slack 멤버 ID" htmlFor={`${id}-slack`} help={SLACK_HELP}>
          {editable.org ? (
            <>
              <Input
                id={`${id}-slack`}
                maxLength={32}
                autoCapitalize="characters"
                placeholder="멤버 ID (예: U012AB3CD)"
                aria-invalid={!!errors.slack_member_id}
                className="font-normal"
                {...form.register("slack_member_id")}
              />
              {errors.slack_member_id ? (
                <p className="mt-1 text-caption font-normal text-destructive-text">{errors.slack_member_id.message}</p>
              ) : null}
            </>
          ) : (
            <span className="break-all">{employee.slack_member_id ?? "—"}</span>
          )}
        </Row>
      </Section>
    </>
  );
}

type SelectName = "department_id" | "team_id" | "position_id" | "employment_type" | "cohort_bootcamp_id" | "cohort_id";

function SelectRow({
  form,
  name,
  label,
  id,
  items,
  placeholder = "선택하세요",
  error,
  disabled,
  onChange,
  help,
}: {
  form: UseFormReturn<Values>;
  name: SelectName;
  label: string;
  id: string;
  items: { value: string; label: string }[];
  placeholder?: string;
  error?: string | undefined;
  disabled?: boolean;
  onChange?: () => void;
  help?: string;
}) {
  return (
    <Row label={label} htmlFor={id} {...(help ? { help } : {})}>
      <Controller
        control={form.control}
        name={name}
        render={({ field }) => (
          <Select
            value={field.value}
            disabled={disabled}
            onValueChange={(value) => {
              if (value === field.value) return;
              field.onChange(value);
              onChange?.();
            }}
          >
            <SelectTrigger id={id} aria-invalid={error ? true : undefined} className="font-normal">
              <SelectValue placeholder={placeholder} />
            </SelectTrigger>
            <SelectContent>
              {items.map((item) => (
                <SelectItem key={item.value} value={item.value}>
                  {item.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
      />
      {error ? <p className="mt-1 text-caption font-normal text-destructive-text">{error}</p> : null}
    </Row>
  );
}

/** 과정 담당: 고른 과정을 칩으로, 드롭다운에서 더한다 */
function CourseField({
  form,
  bootcamps,
  editable,
  employee,
}: {
  form: UseFormReturn<Values>;
  bootcamps: StaffOptions["bootcamps"];
  editable: boolean;
  employee: Employee;
}) {
  if (!editable) {
    const items = employee.assignments ?? [];
    return items.length ? (
      <PanelList label="담당 과정" items={items.map((a) => ({ id: a.staff_id, name: assignmentName(a) }))} />
    ) : (
      <p className="text-body text-muted-foreground">담당이 없어요.</p>
    );
  }
  return (
    <Controller
      control={form.control}
      name="bootcamp_ids"
      render={({ field }) => {
        // 선택지에 없는 과정(보관 등)도 직원 응답의 이름으로 보인다
        const chosen = field.value.map((id) => ({
          id,
          name:
            bootcamps.find((b) => b.id === id)?.name ??
            employee.assignments?.find((a) => a.bootcamp_id === id)?.bootcamp_name ??
            "—",
        }));
        const remaining = bootcamps.filter((b) => !field.value.includes(b.id));
        return (
          <>
            {chosen.length ? (
              <PanelList
                label="담당 과정"
                items={chosen}
                onRemove={(id) => field.onChange(field.value.filter((v) => v !== id))}
              />
            ) : (
              <p className="text-body text-muted-foreground">담당이 없어요.</p>
            )}
            <Select value="" onValueChange={(id) => field.onChange([...field.value, id])} disabled={!remaining.length}>
              <SelectTrigger aria-label="담당 과정 추가" className={cn("font-normal")}>
                <SelectValue placeholder={remaining.length ? "담당 과정 추가" : "모든 과정을 추가했어요"} />
              </SelectTrigger>
              <SelectContent>
                {remaining.map((b) => (
                  <SelectItem key={b.id} value={b.id}>
                    {b.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </>
        );
      }}
    />
  );
}
