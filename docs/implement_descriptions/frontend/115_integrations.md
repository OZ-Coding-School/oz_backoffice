# 115. 설정 › 외부 연결 (FA-2)

- 상태: 완료
- 관련 PR: #349
- 관련 결정: `docs/decisions.md` **T66** (F168·F58)
- 계획: `docs/implement_plans/attendance_frontend.md` FA-2
- 백엔드: [backend/203](../backend/203_integration_status.md) (#348)
- 이전 기록: [114](114_attendance_settings.md)

## 배경
Figma `외부 연결 (FA-2 2차 초안)`을 확정하고(F168) 백엔드 AT-14b(#348)를 먼저 병합했다. 최고 관리자가 외부 연결 6개의 상태·최근 성공/실패·환경 변수를 한 화면에서 본다.

## 구현 내용
- **메뉴** `features/staff/nav.ts`: 설정 모듈(설명 '백오피스 전체')에 '외부 연결' `/admin/settings/integrations`. 메뉴 항목에 `superAdmin` 표시를 더해 최고 관리자에게만 보인다.
- **API** `features/admin-integrations/api.ts`: `GET /admin/integrations`(staleTime 1분, 서버도 1분 재사용), [다시 점검] `POST …/check` 응답으로 캐시를 바꿈.
- **화면** `components/integrations-page.tsx`
  - 머리: 'N개 중 M개 확인 필요 · 점검 시각'(모두 정상이면 초록 체크), [다시 점검](실패는 토스트).
  - 카드 3열: 로고 타일(Figma에서 꺼낸 Slack·Discord·Google·Airtable 브랜드 SVG, HRD-Net·공공데이터포털은 정부 상징), 이름·역할, 상태 배지(정상·확인 필요·오류·설정 안 됨·시험 모드).
  - 오류·확인 필요 카드는 머리 아래 안내 상자(사유 문구).
  - 줄(라벨 폭 88, 왼쪽 정렬): 연결별 값(Slack 워크스페이스·Discord 봇·Google 위임 범위·Airtable Base·공공데이터포털 받은 해, 시험 모드·설정 안 됨이면 '상태' 줄) · 최근 성공 · 최근 실패(무엇을 하다가 · 사유) · 환경 변수(올바름 / 빠진 값 N개 + 이름) · 기능(묶음 이름 + 칩).
  - 사유 코드 → 문구 `labels.ts` `errorText`(예: `http_403` → '권한 없음 (403)', `timeout` → '응답 없음 (timeout)').
- 라우트 `routes/_staff/admin/settings/integrations.tsx`(loader에서 미리 불러옴). 최고 관리자가 아니면 서버 403 → 오류 상태.

## 주요 결정 (사용자)
- 카드 6개·최고 관리자만·연결별 최근 성공/실패·연결 문제만·바로 점검(T66), Figma 2차 초안 그대로.

## 검증
- 단위·컴포넌트(`integrations.test.tsx`): 카드 순서·연결별 값·최근 성공/실패·빠진 환경 변수·기능 칩·시험 모드·오류 안내, [다시 점검] 반영, 403 오류 상태, 메뉴는 최고 관리자만, 사유 문구.
- E2E `e2e/admin-integrations.spec.ts`: 메뉴로 들어가 오류 카드를 [다시 점검]으로 정상으로.
- lint·format·typecheck·test(676)·build·e2e 통과.
- 개발 서버에서 라이트·다크 1440 확인(실제 백엔드 응답).

## 사용자 확인
- 개발 서버 화면 확인 후 병합 승인(2026-12-18). 확인 중 찾은 HRD 점검 대상(#350, T67)·공공데이터포털 인코딩 키(#351, T68)는 백엔드에서 고쳤고, 사유 문구 `course_not_found`를 이 PR에 추가했다.

## 남은 작업
- FA-3 실시간 현황.
