# 77. 다크 모드 색 다듬기 (F113)

- 상태: 완료
- 관련 PR: #223
- 관련 결정: `docs/decisions.md` F113 (F18 다크 값 변경)
- 이전 기록: [76. 채팅 안내 카드 (F112)](76_chat_notice_cards.md)

## 배경
다크 모드에서 고른 메뉴·선택 카드·세그먼트·아이콘 타일·'한눈에 보기' 바탕이 진한 보라(#2e1065)라 회색 화면 위에서 무겁고 어색했다. 상태 바탕(#450a0a 등)도 채도가 높았다. 사용자가 '회색 중심 + 엷은 보라 틴트'로 정했다.

## 구현 내용
| 파일 | 내용 |
| --- | --- |
| `src/styles/index.css` | 다크 토큰: accent·sidebar-accent #2c2838, 그 글자 #c4b5fd, primary #8b5cf6(hover #7c3aed), brand-panel #3b2f5c, 상태 바탕 #3a2326·#1f3327·#3a2f1c·#1f2a3d |
| `src/styles/tokens.md` | 대응표 다크 값 |

## 주요 결정
- F113. 라이트 값과 토큰 이름은 그대로라 화면 코드는 바꾸지 않았다.

## 발견한 문제와 해결
- 없음.

## 검증
- lint, format:check, typecheck, vitest, build, E2E 통과.
- 멘토링 설정 1440 다크 화면 확인. CI 통과.
- 사용자 확인 후 병합.

## 남은 작업
- 운영진 Figma 마무리 때 다크 캡처 갱신.
