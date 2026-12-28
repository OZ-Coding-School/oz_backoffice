# 122. 화면 안 탭을 밑줄 탭으로 통일

- 상태: 완료
- 관련 PR: #384
- 계획: [출결 재설계 구현계획](../../implement_plans/attendance_redesign.md) §7 순서 6 (FE 탭 통일)
- 결정: decisions F173
- 이전 기록: [121 FR-3 히스토리 표·패널](121_attendance_fr3_history.md)

## 배경

FA-6 발송 이력 Figma 초안을 다듬으며 사용자가 화면 안의 탭 전환 모양을 밑줄 탭 하나로 통일하라고 했다(F173). 이미 밑줄 탭을 쓰던 화면이 많았지만 알약·상자 모양 탭이 다섯 곳 남아 있었다. FA-6 화면 PR 전에 공용 부품을 먼저 만들어 바꾼다.

## 구현 내용

### 공용 부품

- `src/lib/underline-tab.ts`: `UNDERLINE_TAB_LIST`(아래 경계선 줄)와 `underlineTabClass(active, size)`.
  - 고른 탭은 보라 글자 + 2px 보라 밑줄, 나머지는 회색 글자(hover 시 진하게).
  - 크기 `md`(높이 40, 본문 글자)·`sm`(높이 32, 라벨 글자).
  - 라우터 `Link`로 만든 탭도 같은 모양을 쓰도록 클래스 함수로 뒀다.
- `src/components/underline-tabs.tsx`: `UnderlineTabList`(`role="tablist"`)·`UnderlineTab`(`role="tab"`, `aria-selected`).

### 바꾼 화면 (다섯 곳)

| 화면 | 탭 | 비고 |
| --- | --- | --- |
| 출결 › 실시간 현황 (`live-page.tsx`) | 전체 · 확인 필요 | `Link` + `underlineTabClass`, 검색 칸은 오른쪽 그대로 |
| 출결 › 수강생 출결 상세 (`student-day.tsx`) | 히스토리 · 휴식 기록 · 메모 | 전체/확인 필요 세그먼트 버튼은 그대로 |
| 회원 관리 › 가입 승인 운영진 탭 (`registrations-page.tsx`) | 대기 · 승인 · 반려 | `Link` + `underlineTabClass` |
| 멘토 세션 기록 카드 (`record-card.tsx`) | 작성 · 미리보기 | `sm` 크기 |
| 수강생 신청 내용 단계, 휴대폰 (`content-step.tsx`) | 작성 · 미리보기 | `sm` 크기, 아이콘 유지 |

- 상태 필터 칩과 세그먼트 버튼(`ui/segmented.tsx`)은 탭이 아니므로 그대로 뒀다(F173).

## 주요 결정

- F173: 화면 안 탭 전환은 모두 밑줄 탭 하나로. 남은 알약·상자 탭 다섯 곳은 FA-6 전에 별도 PR로 공용 부품으로 바꾼다. 상태 필터 칩·세그먼트 버튼은 그대로.

## 검증

- `npm run lint`, `format:check`, `typecheck`, `npm test`(98 파일·697개), `build`, `e2e`(65개) 통과.
- E2E 화면에서 다섯 곳을 라이트·다크로 찍어 밑줄·글자 색을 확인했다.

- CI(#384) 프론트엔드 검사·E2E 통과, 사용자 확인 후 병합.

## 남은 작업

- FA-6 발송 이력 화면(다음 기록)은 이 부품으로 Slack 알림 · 수강생 DM 탭을 만든다.
