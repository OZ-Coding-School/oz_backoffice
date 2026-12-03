# 79. FD-0 학사·직원 패널의 디스코드 칸

- 상태: 완료
- 관련 PR: #256
- 관련 결정: `docs/decisions.md` F116(선 구현 → 피드백 → 최종 Figma), G5(모집 시작일), G6(CRM Base ID), G13(직원 디스코드 ID), G24(취업운영시트 과정명 없앰), F68(패널), F117(외부 연동 정보 섹션)
- 관련 계획: `docs/implement_plans/discord_frontend.md` FD-0
- 이전 기록: [78. 운영진 Figma 마무리](78_admin_figma_wrapup.md), 백엔드 [133. DB-2](../backend/133_discord_academy_fields.md), [137. DB-5a](../backend/137_message_variables.md), [152. 취업운영시트 과정명 삭제](../backend/152_remove_employment_sheet_alias.md)

## 배경
디스코드 봇 작업이 쓰는 값 세 가지(과정 CRM 모집 Base ID, 기수 모집 시작일, 직원 디스코드 ID)는 백엔드(DB-2·DB-5a)에 칸과 API가 있지만 화면이 없었다. 운영진이 전환 때 직접 등록하므로(G23) 디스코드 화면보다 먼저 넣는다. F116에 따라 지금 디자인 규칙으로 먼저 구현하고, 사용자 피드백 뒤 최종 디자인을 Figma에 넣는다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `apps/frontend/src/features/admin-academy/components/bootcamp-sheet.tsx` | 과정 패널에 **외부 연동 정보** 섹션 · 'CRM 모집 Base ID'(조회·같은 자리 수정, `app` + 영문·숫자 14자, 틀리면 바로 안내하고 저장 안 함, 비우면 null) |
| `apps/frontend/src/features/admin-academy/components/cohort-sheet.tsx` | 기수 패널 운영 섹션에 '모집 시작일'(날짜 입력, 개강일 이후면 오류 — 백엔드와 같이 개강일 당일까지 허용, 비우면 null, 설명 `?`). 기존 '디스코드 서버'는 이름을 '디스코드 서버 ID'로 바꿔 새 **외부 연동 정보** 섹션으로 옮김 |
| `apps/frontend/src/features/admin-academy/components/bootcamps-page.tsx` | 기수 표 머리 '디스코드 서버' → '디스코드 서버 ID' |
| `apps/frontend/src/features/admin-academy/api.ts` | `BootcampChanges`·`CohortChanges` 형 |
| `apps/frontend/src/features/admin-employees/components/employee-sheet.tsx` | 직원 패널 맨 아래 **외부 연동 정보** 섹션 · '디스코드 ID'(조회·수정, 소속을 고칠 수 있을 때만 입력), 409 `employee_discord_id_taken`은 '다른 직원이 이미 쓰는 디스코드 ID예요.' |
| `apps/frontend/src/features/admin-employees/form.ts` | 폼에 `discord_user_id`(숫자 17~20자리), 바뀌면 앞뒤 공백 빼고 보냄·비우면 null, 권한은 `org.employee.manage` |
| 테스트 | `academy.test.tsx`(모집 시작일 검증·전송, CRM 형식·전송), `employees.test.tsx`(디스코드 ID 형식·409 안내), `groups.test.ts`(본문) |

## 주요 결정
- F116 (사용자): 모든 프론트 작업은 지금 디자인 시스템·규칙으로 먼저 구현 → 사용자 피드백 → 수정 → Figma에는 최종 디자인.
- 피드백 (사용자): 디스코드 관련 칸은 '외부 연동 정보' 섹션으로 묶는다. 과정은 CRM Base ID만, 기수는 디스코드 서버만 이 섹션으로 옮기고 모집 시작일·Airtable 기수 별칭은 운영 섹션에 둔다.
- F117 (사용자): 기수의 디스코드 칸은 숫자 서버 ID라 이름을 '디스코드 서버 ID'로 한다. 서버 이름 표시·목록 고르기는 FD-1에서 정한다.
- G24 (사용자): '취업운영시트 과정명'은 화면에서 빼고 칸도 없앤다(백엔드 #255에서 먼저 처리).

## 검증
- 프론트 lint·format·typecheck·단위 테스트(485)·build·E2E(60) 통과.
- 로컬 개발 DB 확인용 값: 과정 '백엔드' CRM Base ID `appMockCrmBase001`, '1인창업 8기' 모집 시작일 2026-10-27, 직원 '임대용' 디스코드 ID `100000000000000001`(확인 뒤 지워도 된다).
- 사용자 확인(섹션 이름·라벨 피드백 반영) 후 CI 통과하면 병합.

### Figma (`OZ 백오피스` 파일, F116 최종 디자인)
- 로컬 개발 DB 값으로 띄운 미리보기(4180)를 Playwright로 열어 1440 라이트·다크 캡처.
- Admin - 학사 관리: 과정·기수 표, 과정 패널, 기수 패널, 기수 패널 수정(라이트·다크). 예전 과정·기수 표·기수 패널은 '이전 화면 (참고용)'으로.
- Admin - 조직 관리: 직원 패널, 직원 패널 수정(라이트·다크). 섹션을 라이트·다크로 나누고 예전 직원 패널은 '이전 화면 (참고용)'으로.

## 남은 작업
- 서버 이름 표시·목록에서 고르기는 FD-1에서 정한다(F117).
