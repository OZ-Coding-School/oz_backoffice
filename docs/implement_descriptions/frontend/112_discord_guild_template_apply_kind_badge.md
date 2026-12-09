# 112. 적용 위저드 템플릿 카드 유형 배지 (F163)

- 상태: 완료
- 관련 PR: #305
- 관련 결정: `docs/decisions.md` F163 (F135 보완, F162와 같은 배지)
- 이전 기록: [110. FD-6j [예시 값 바꾸기] 창의 기수·그룹 입력, 그룹 목록은 기본값](110_discord_guild_template_example_dialog.md)

## 배경
서버 템플릿 최종 Figma를 캡처하면서(구현 기록 111) 적용 위저드의 템플릿 카드가 아직 범위('과정'·'공통') 배지와 '그룹마다 만들기' 문구를 쓰는 것을 찾았다. 목록은 F162로 유형 배지를 쓴다.

## 구현 내용
- `components/guild-template-apply-wizard.tsx`: 템플릿 카드 배지를 `GuildTemplateKindBadge`(유형별 색)로, 구성 줄의 '그룹마다 만들기' 제거.
- `guild-template-apply.test.tsx`: 카드에 유형 배지가 있고 '그룹마다 만들기'가 없는지 확인.

## 검증
- `lint`, `format:check`, `typecheck`, `test`(656개), `build`, `e2e`(60개) 통과.
- Figma 'Admin - 디스코드'에 적용 위저드 템플릿 단계(라이트·다크)를 '적용 2 값 입력' 앞에 추가.
- 사용자 확인 후 병합.

## 남은 작업
- FD-7 대시보드.
