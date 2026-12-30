# 백엔드 구현 기록

| 번호 | 작업 | 상태 |
| --- | --- | --- |
| 01 | [백엔드 프로젝트 세팅과 CI](01_backend_project_setup.md) | 완료 (#3) |
| 02 | [docker compose 로컬 개발 환경과 S3 에뮬레이터](02_local_docker_compose_and_s3.md) | 완료 (#4) |
| 03 | [P1-1 identity·audit 모델과 첫 마이그레이션](03_p1_1_identity_audit_models.md) | 완료 (#6) |
| 04 | [docker compose 백엔드 마운트 수정](04_fix_compose_backend_mount.md) | 완료 (#7) |
| 05 | [P1-2 academy 모델](05_p1_2_academy_models.md) | 완료 (#8) |
| 06 | [P1-3 organization 모델](06_p1_3_organization_models.md) | 완료 (#9) |
| 07 | [수강생 명단(student_rosters)을 students에 합침](07_merge_student_rosters_into_students.md) | 완료 (#10) |
| 08 | [P2-1 인증 기반과 운영진 Google 로그인](08_p2_1_auth_google_login.md) | 완료 (#11) |
| 09 | [P2-2 운영진 최초 정보 입력](09_p2_2_staff_registration.md) | 완료 (#12) |
| 10 | [P3-1 역할·권한 모델과 최고 관리자 CLI](10_p3_1_roles_super_admin_cli.md) | 완료 (#13) |
| 11 | [Google OAuth 콜백을 백엔드가 받도록 변경](11_oauth_backend_callback.md) | 완료 (#14) |
| 12 | [테스트 DB를 격리된 TortoiseContext와 전용 DB로 관리](12_isolated_test_database.md) | 완료 (#15) |
| 13 | [P3-2a 권한 판정과 require_permission 의존성](13_p3_2a_permission_checks.md) | 완료 (#16) |
| 14 | [P3-2b 운영진 가입 신청 승인·반려](14_p3_2b_staff_registration_review.md) | 완료 (#17) |
| 15 | [P3-3a 과정·기수 담당자 관리 API](15_p3_3a_staff_assignment_api.md) | 완료 (#18) |
| 16 | [P3-3b 회원 역할 관리 API](16_p3_3b_user_role_api.md) | 완료 (#19) |
| 17 | [P4-1 조직(부서·직위·직원) 관리 API](17_p4_1_organization_admin_api.md) | 완료 (#20) |
| 18 | [P4-2 학사(HRD 과정·회차, 운영과정, 기수) 관리 API](18_p4_2_academy_admin_api.md) | 완료 (#21) |
| 19 | [P5-1 과정 별칭 컬럼과 Airtable 클라이언트](19_p5_1_airtable_client.md) | 완료 (#22) |
| 20 | [P5-2a Airtable 명단 레코드 해석과 동기화 서비스](20_p5_2a_roster_sync_service.md) | 완료 (#23) |
| 21 | [P5-2b 명단 동기화 동시 실행 락과 taskiq 작업](21_p5_2b_roster_sync_worker.md) | 완료 (#24) |
| 22 | [P5-2c 명단 동기화 관리 API](22_p5_2c_roster_sync_api.md) | 완료 (#25) |
| 23 | [P5-3 과정-기수 테이블로 학사 마스터 동기화](23_p5_3_cohort_master_sync.md) | 완료 (#26) |
| 24 | [워커 Redis 읽기 타임아웃으로 인한 반복 종료 수정](24_fix_worker_redis_socket_timeout.md) | 완료 (#27) |
| 25 | [P5-4 수강생 테이블 실구조 확인과 레코드 링크 매핑](25_p5_4_student_link_mapping.md) | 완료 (#28) |
| 26 | [P6-1 S3 어댑터와 S3 시나리오 통합 테스트](26_p6_1_s3_adapter.md) | 완료 (#29) |
| 27 | [P6-2 멘토·강사·계약·계약서 모델](27_p6_2_educator_models.md) | 완료 (#30) |
| 28 | [P6-3 계약서 업로드와 계약 관리 API](28_p6_3_contract_api.md) | 완료 (#31) |
| 29 | [P6-4 계약 수동 연결과 멘토 프로필 API](29_p6_4_contract_link_mentor_profile.md) | 완료 (#32) |
| 30 | [P7-1 메일·SMS 발송 기반과 Gmail 드라이버](30_p7_1_notification_senders.md) | 완료 (#34) |
| 31 | [P7-2 수강생·멘토 가입 (인증코드·레이트 리밋·가입 신청)](31_p7_2_member_signup.md) | 완료 (#35) |
| 32 | [P7-3 가입 자동 매칭과 승인 알림 메일](32_p7_3_signup_auto_matching.md) | 완료 (#36) |
| 33 | [P7-4 수강생·멘토 로그인, 잠금, 비밀번호 재설정](33_p7_4_password_login_reset.md) | 완료 (#37) |
| 34 | [P7-5 수강생·멘토 가입 승인 관리와 재신청](34_p7_5_signup_approvals.md) | 완료 (#38) |
| 35 | [P8-1 기수 멘토링 설정·금지 시간대·추가 휴일](35_p8_1_mentoring_settings.md) | 완료 (#39) |
| 36 | [P8-2 기수 멘토 배정·멘토 활성화·팀리드 권한](36_p8_2_cohort_mentors.md) | 완료 (#40) |
| 37 | [P9-1 멘토 불가 시간·신청 받기·기수 운영시간](37_p9_1_mentor_schedule.md) | 완료 (#42) |
| 38 | [P9-2 신청 가능 시간 계산·조회](38_p9_2_available_times.md) | 완료 (#43) |
| 39 | [P10-1 멘토링 팀 구성](39_p10_1_mentoring_teams.md) | 완료 (#44) |
| 40 | [P10-2a 멘토링 시간 계좌·지급·조정·조회](40_p10_2a_balance_accounts.md) | 완료 (#45) |
| 41 | [P10-2b 명단 동기화 후 수강 종료 처리](41_p10_2b_enrollment_ended.md) | 완료 (#46) |
| 42 | [멘토링 유형(평시/프로젝트) 제거](42_remove_mentoring_period_type.md) | 완료 (#47) |
| 43 | [P11-1 멘토링 신청·시간 보류·조회·승인 전 취소·대기 만료](43_p11_1_mentoring_requests.md) | 완료 (#48) |
| 44 | [P11-2 멘토링 승인·반려·세션 생성](44_p11_2_mentoring_approval.md) | 완료 (#49) |
| 45 | [P11-3a 승인 후 취소·운영진 취소·변경](45_p11_3a_mentoring_cancel_change.md) | 완료 (#50) |
| 46 | [P11-3b 신청 연동 (불가 시간 충돌·멘토 변화·수강 종료)](46_p11_3b_mentoring_integrations.md) | 완료 (#51) |
| 47 | [P12-1 Google Meet 공간 생성·막기](47_p12_1_meet_spaces.md) | 완료 (#52) |
| 48 | [P12-2 Meet 이벤트 구독·실시간 수신·처리](48_p12_2_meet_events.md) | 완료 (#53) |
| 49 | [P12-3 Meet 멘토 공동 주최자 등록](49_p12_3_meet_cohost.md) | 완료 (#54) |
| 50 | [P13-1 세션 기록·내부 메모·미제출 목록](50_p13_1_session_records.md) | 완료 (#55) |
| 51 | [P13-2 녹화·전사·요약 수집·폴더 정리·중계](51_p13_2_meet_artifacts.md) | 완료 (#56) |
| 52 | [P14-1 정산 집계·조회·마감](52_p14_1_settlements.md) | 완료 (#57) |
| 53 | [P14-2 정산 CSV 내보내기·멘토 정산 조회](53_p14_2_settlement_export.md) | 완료 (#58) |
| 54 | [P15-1 채팅방·메시지·읽음·운영진 열람](54_p15_1_chat.md) | 완료 (#59) |
| 55 | [P15-2 채팅 실시간 수신(SSE)·멘토링 이벤트 안내](55_p15_2_chat_stream_notices.md) | 완료 (#60) |
| 56 | [운영진 신청·세션·채팅방 목록 필터](56_admin_list_filters.md) | 완료 (#63) |
| 57 | [운영진 멘티 목록·신청·세션 수 집계](57_mentee_list.md) | 완료 (#64) |
| 58 | [refresh 재사용 유예 시간](58_refresh_reuse_grace.md) | 완료 (#73) |
| 59 | [계정 종류(account_type)와 운영진 로그인 실패 경로](59_account_type.md) | 완료 (#75) |
| 60 | [조직 구조: 부서·팀과 직위 담당 방식](60_org_teams.md) | 완료 (#79) |
| 61 | [조교 담당 기수는 비어 있는 기수만](61_cohort_assistant_filter.md) | 완료 (#80) |
| 62 | [수강생 멘토링 신청 준비 API (BE-1)](62_student_mentoring_prep.md) | 완료 (#81) |
| 63 | [계정 종류를 수강생·멘토·운영진으로 나눔](63_account_type_member_split.md) | 완료 (#82) |
| 64 | [신청 응답 보완: 단건 조회·확정 세션·취소 주체·차감 상태](64_request_response_supplement.md) | 완료 (#84) |
| 65 | [신청 목록 상태 여러 개 필터와 상태별 건수](65_request_list_counts.md) | 완료 (#85) |
| 66 | [세션 응답 보완: 실제 진행 시각·참여자·취소·차감·상태별 건수 (BE-2a)](66_session_response_supplement.md) | 완료 (#91) |
| 67 | [녹화 서명 링크와 스마트 메모 마크다운 (BE-2b)](67_artifact_link_markdown.md) | 완료 (#92) |
| 68 | [Meet 전사 문장 저장·조회 (BE-2c)](68_transcript_entries.md) | 완료 (#93) |
| 69 | [세션 목록 상태 여러 개 필터 (BE-2d)](69_session_list_statuses.md) | 완료 (#94) |
| 70 | [녹화 끝 시각 (BE-2e)](70_artifact_recording_end.md) | 완료 (#96) |
| 71 | [내 정보 비밀번호 변경 링크 (BE-2f)](71_password_change_link.md) | 완료 (#98) |
| 72 | [내 팀 응답 보완 (BE-2g)](72_my_team_summary.md) | 완료 (#101) |
| 73 | [채팅 자격을 신청 이력 기준으로 (BE-2h)](73_chat_request_history.md) | 완료 (#103) |
| 74 | [세션 목록 정렬 (BE-2i)](74_session_list_order.md) | 완료 (#106) |
| 75 | [멘토 받은 신청 보완 (BE-2j)](75_mentor_request_cohort.md) | 완료 (#108) |
| 76 | [멘토 세션 목록 탭·기수 필터 (BE-2k)](76_mentor_session_views.md) | 완료 (#111) |
| 77 | [기록 제출 시 잔여 부족 처리 (BE-2l)](77_record_overtime_shortfall.md) | 완료 (#113) |
| 78 | [불가 시간 충돌 응답에 주제·신청자 (BE-2m)](78_schedule_conflict_detail.md) | 완료 (#116) |
| 79 | [정산 응답에 기수·항목 상대·주제 (BE-2n)](79_settlement_labels.md) | 완료 (#119) |
| 80 | [CI 시간 줄이기](80_ci_speedup.md) | 완료 (#121) |
| 81 | [CI 변경 감지: 이전 커밋이 통과했을 때만 건너뛰기](81_ci_change_base_fix.md) | 완료 (#123) |
| 82 | [운영진 유효 권한·담당 기수 (BE-3)](82_staff_access.md) | 완료 (#125) |
| 83 | [가입 수동 승인 후보 (BE-3b)](83_approval_candidates.md) | 완료 (#127) |
| 84 | [직원 목록 검색·팀 필터·담당 (BE-3c)](84_employee_list_assignments.md) | 완료 (#130) |
| 85 | [역할별 권한 DB 판정·역할 관리 API (BE-3d)](85_role_permission_management.md) | 완료 (#132) |
| 86 | [권한 엔터티 × 조회/관리 세분화 (BE-3f)](86_entity_permissions.md) | 완료 (#134) |
| 87 | [직위 = 역할, 최고 관리자 필드, 데이터 범위 (BE-3g)](87_positions_as_roles.md) | 완료 (#135) |
| 88 | [담당 역할 칸 제거·직원 수정에서 담당 지정 (BE-3h)](88_staff_assignments_without_role.md) | 완료 (#136) |
| 89 | [직원 목록 전체·최고 관리자 함께 수정 (BE-3i)](89_employee_list_all.md) | 완료 (#139) |
| 90 | [직원 응답에 직위 데이터 범위 (BE-3j)](90_employee_data_scope.md) | 완료 (#140) |
| 91 | [부서·팀 직원 수 (BE-3k)](91_org_employee_counts.md) | 완료 (#142) |
| 92 | [부서·팀·직위 영향 조회 (BE-3l)](92_org_impact.md) | 완료 (#143) |
| 93 | [전체 회원 API (BE-3m)](93_member_users.md) | 완료 (#146) |
| 94 | [법정공휴일 동기화 (BE-3n)](94_public_holiday_sync.md) | 완료 (#148) |
| 95 | [기수 요약 API (BE-3o)](95_cohort_summary.md) | 완료 (#150) |
| 96 | [과정·기수 응답에 HRD 값 (BE-3p)](96_academy_hrd_fields.md) | 완료 (#151) |
| 97 | [HRD 연결 정보 (BE-3q)](97_hrd_links.md) | 완료 (#153) |
| 98 | [수강생 상세 API (BE-3r)](98_student_detail.md) | 완료 (#156) |
| 99 | [멘토 목록 보완 (BE-3s)](99_mentor_list_fields.md) | 완료 (#159) |
| 100 | [멘토 단위 배정 조회 (BE-3t)](100_mentor_assignments.md) | 완료 (#160) |
| 101 | [멘토 단건 조회 (BE-3u)](101_mentor_detail.md) | 완료 (#161) |
| 102 | [계약 화면 보완 (BE-3v)](102_contract_people.md) | 완료 (#163) |
| 103 | [가입 전 멘토와 멘토 계약 (BE-3w)](103_pending_mentors.md) | 완료 (#164) |
| 104 | [가입 전 멘토의 가입 연결 (BE-3x)](104_pending_mentor_signup.md) | 완료 (#165) |
| 105 | [운영진 멘토별 세션 조회 (BE-3y)](105_admin_mentor_sessions.md) | 완료 (#170) |
| 106 | [달력 참고용 휴일 조회 (BE-3z)](106_calendar_holidays.md) | 완료 (#172) |
| 107 | [운영진 팀 목록 집계 (BE-3z2)](107_admin_team_stats.md) | 완료 (#183) |
| 108 | [계약 개편 (BE-4a)](108_contract_redesign.md) | 완료 (#186) |
| 109 | [배정의 근거 계약 (BE-4b)](109_assignment_contract_basis.md) | 완료 (#187) |
| 110 | [계약 목록 종류별 건수·과정 공통 함께 보기 (BE-4c)](110_contract_list_counts.md) | 완료 (#188) |
| 111 | [계약서 원본과 서명본 나눠 보관 (BE-4d)](111_signed_contract_file.md) | 완료 (#190) |
| 112 | [멘토 계약은 다른 멘토로 옮기지 않음 (BE-4e)](112_mentor_contract_no_move.md) | 완료 (#191) |
| 113 | [새 사람의 멘토는 계약 완료 때 (BE-4f)](113_mentor_on_sign.md) | 완료 (#192) |
| 114 | [운영진 팀 단건 조회 (BE-3z3)](114_admin_team_detail.md) | 완료 (#195) |
| 115 | [운영진 멘티 단건 조회 (FE-20 선행)](115_admin_mentee_detail.md) | 완료 (#198) |
| 116 | [운영진 예약(신청) 목록 보완 (FE-21 선행)](116_admin_request_list_filters.md) | 완료 (#199) |
| 117 | [수강생 내 예약 보기 (F103 선행)](117_me_reservation_views.md) | 완료 (#201) |
| 118 | [정산 계산을 기존 툴에 맞춤 (BE-5a, FE-22 선행)](118_settlement_legacy_calc.md) | 완료 (#205) |
| 119 | [정산 다시 열기·일괄 마감 (BE-5b, FE-22 선행)](119_settlement_reopen_bulk_close.md) | 완료 (#206) |
| 120 | [정산 목록 합계가 0으로 보이던 문제 수정](120_settlement_list_totals.md) | 완료 (#209) |
| 121 | [멘토링 대시보드 집계 API (BE-6a, FE-23 선행)](121_mentoring_dashboard_api.md) | 완료 (#211) |
| 122 | [대시보드 할 일·달력 멘토 필터 (BE-6b, FE-23 선행)](122_mentoring_dashboard_todos.md) | 완료 (#212) |
| 123 | [운영진 홈 처리할 일 API (BE-7a, FE-14b 선행)](123_admin_home_api.md) | 완료 (#215) |
| 124 | [정산 명세 항목에 예약 id (BE-8a, F110 선행)](124_settlement_item_request.md) | 완료 (#217) |
| 125 | [운영진 예약 단건 조회 (BE-8a2, F110 선행)](125_admin_request_detail.md) | 완료 (#218) |
| 126 | [채팅 안내 메시지에 안내 정보 (BE-8c, F112 선행)](126_chat_notice_meta.md) | 완료 (#220) |
| 127 | [채팅 안내에 예약 요약 (BE-8d, A128 보완)](127_chat_notice_summary.md) | 완료 (#221) |
| 128 | [기본 지급 시간 설정 폐기 (A130)](128_remove_default_grant.md) | 완료 (#224) |
| 129 | [기수 운영시간 폐지, 금지 시간대를 날 종류별로 (A131·F114)](129_block_days_no_hours.md) | 완료 (#225) |
| 130 | [출결 모델·마이그레이션·권한 코드 (AT-1)](130_attendance_models.md) | 완료 (#229) |
| 131 | [Slack·Discord 어댑터와 연결 상태 (AT-2)](131_attendance_integrations.md) | 완료 (#230) |
| 132 | [디스코드 모델·마이그레이션·권한 코드 (DB-1)](132_discord_models.md) | 완료 (#233) |
| 133 | [학사 응답·수정에 디스코드 칸 (DB-2)](133_discord_academy_fields.md) | 완료 (#234) |
| 134 | [디스코드 서버 API (DB-3)](134_discord_guilds.md) | 완료 (#237) |
| 135 | [디스코드 채널·카테고리·역할 관리 (DB-4)](135_discord_guild_resources.md) | 완료 (#238) |
| 136 | [직원 디스코드 사용자 ID (DB-5a)](136_employee_discord_id.md) | 완료 (#239) |
| 137 | [메시지 변수 엔진·템플릿·변수 목록·미리보기 (DB-5b)](137_discord_message_templates.md) | 완료 (#240) |
| 138 | [기수 대상 봇 작업 정의·대상 기수 (DB-6a)](138_discord_bot_tasks.md) | 완료 (#241) |
| 139 | [서버 대상 봇 작업 (DB-6b)](139_discord_guild_tasks.md) | 완료 (#242) |
| 140 | [봇 작업 실행 이력·수동 실행 요청 (DB-7a)](140_discord_executions.md) | 완료 (#243) |
| 141 | [워커 실행 틀·예약 메시지 실행기·즉시 발송 (DB-7b)](141_discord_execution_worker.md) | 완료 (#244) |
| 142 | [디스코드 정기 실행 스케줄러 (DB-8)](142_discord_scheduler.md) | 완료 (#245) |
| 143 | [기수 서버 템플릿 CRUD·구성 검증 (DB-9a)](143_discord_guild_templates.md) | 완료 (#246) |
| 144 | [기수 서버 템플릿 적용 미리보기 (DB-9b)](144_discord_guild_template_plans.md) | 완료 (#247) |
| 145 | [기수 서버 템플릿 적용·이력 (DB-9c)](145_discord_guild_template_applications.md) | 완료 (#248) |
| 146 | [디스코드 대시보드 — 과정 운영 (DB-10a)](146_discord_dashboard_course.md) | 완료 (#249) |
| 147 | [디스코드 대시보드 — 수료생·취업지원 (DB-10b)](147_discord_dashboard_alumni.md) | 완료 (#250) |
| 148 | [디스코드 대시보드 — 서비스 운영 (DB-10c)](148_discord_dashboard_service.md) | 완료 (#251) |
| 149 | [기수 서버 역할부여 실행기 (DB-11a)](149_discord_role_automation.md) | 완료 (#252) |
| 150 | [수료생 서버 역할부여 실행기 (DB-11b)](150_discord_alumni_role_automation.md) | 완료 (#253) |
| 151 | [디스코드 관리 전환 절차 (DB-12)](151_discord_cutover_procedure.md) | 완료 (#254) |
| 152 | [취업운영시트 과정명 칸 없앰](152_remove_employment_sheet_alias.md) | 완료 (#255) |
| 153 | [수료생·취업지원 서버 종류 하나로](153_merge_alumni_internship_guild.md) | 완료 (#257) |
| 154 | [메시지 템플릿 목록 보완 (DB-5c)](154_discord_message_template_list.md) | 완료 (#262) |
| 155 | [미리보기 담당자 이름 (DB-5d)](155_discord_preview_user_names.md) | 완료 (#263) |
| 156 | [봇 작업 목록 보완 (DB-6c)](156_discord_bot_task_list.md) | 완료 (#266) |
| 157 | [담당자 변수가 비면 이름 글자 그대로 (DB-5e)](157_discord_staff_variable_fallback.md) | 완료 (#267) |
| 158 | [역할부여 작업 실행 허용 누락 수정](158_discord_role_runnable.md) | 완료 (#270) |
| 159 | [서버 템플릿 목록 보완 (DB-9d)](159_discord_guild_template_list.md) | 완료 (#272) |
| 160 | [서버 템플릿 구성 형식 개편 (DB-9e)](160_discord_guild_template_repeat_format.md) | 완료 (#279) |
| 161 | [서버 템플릿 적용 구성 조정 (DB-9f)](161_discord_guild_template_apply_content.md) | 완료 (#280) |
| 162 | [서버 템플릿 카테고리 안 채널의 전용 역할 수정](162_discord_guild_template_inner_channel_own_role.md) | 완료 (#282) |
| 163 | [서버 템플릿 펼쳐 보기 API (DB-9g)](163_discord_guild_template_expansion.md) | 완료 (#284) |
| 164 | [서버 템플릿 구성 조정 없앰 (DB-9h)](164_discord_guild_template_remove_adjustment.md) | 완료 (#286) |
| 165 | [서버 템플릿 유형·그룹형 구성 (DB-9i)](165_discord_guild_template_kinds.md) | 완료 (#290) |
| 166 | [서버 템플릿 그룹 역할 이름 템플릿 (DB-9j)](166_discord_guild_template_group_role_names.md) | 완료 (#293) |
| 167 | [서버 템플릿 그룹별 역할 설정 (DB-9k)](167_discord_guild_template_group_overrides.md) | 완료 (#297) |
| 168 | [그룹형 템플릿 공통 역할 없음 (DB-9l)](168_discord_guild_template_group_no_common_roles.md) | 완료 (#299) |
| 169 | [서버 템플릿 그룹별 역할 설정 폐기 (DB-9m)](169_discord_guild_template_remove_group_overrides.md) | 완료 (#302) |
| 170 | [과정별 디스코드 대시보드 API (DB-10d)](170_discord_bootcamp_dashboard.md) | 완료 (#306) |
| 171 | [과정 대시보드 다시 설계 (DB-10e)](171_discord_bootcamp_dashboard_redesign.md) | 완료 (#308) |
| 172 | [디스코드 대시보드 API 삭제 (DB-10f)](172_discord_dashboard_removal.md) | 완료 (#310) |
| 173 | [출결 테이블 정리·감시 설정·시작/중지·과정 알림 채널 (AT-3a)](173_attendance_settings.md) | 완료 (#313) |
| 174 | [출결 설정 변경 이력·설정 점검 (AT-3b)](174_attendance_settings_history.md) | 완료 (#314) |
| 175 | [출결 Slack 채널 만들기 (AT-3c)](175_attendance_slack_channel_create.md) | 완료 (#316) |
| 176 | [출결 수강생 연결 목록·수정 (AT-4a)](176_attendance_roster.md) | 완료 (#317) |
| 177 | [출결 디스코드 서버 멤버·시험 DM (AT-4b)](177_attendance_discord_tools.md) | 완료 (#318) |
| 178 | [수강생 ZEP 닉네임 자동 채우기 (AT-4c)](178_attendance_zep_nickname_auto.md) | 완료 (#319) |
| 179 | [출결 판정 도메인 ① ZEP 로그 파서·닉네임 조회·감시 구간 (AT-5a)](179_attendance_zep_log_parser.md) | 완료 |
| 180 | [출결 판정 도메인 ② 상태 전이·판정·DM 문구 (AT-5b)](180_attendance_judgement.md) | 완료 |
| 181 | [출결 설정 칸 정리·시각 계산 (AT-6)](181_attendance_settings_schedule.md) | 완료 (#323) |
| 182 | [수강생 생년월일·HRD 훈련생 ID 칸 (AT-7a)](182_student_birth_date_hrd_trainee.md) | 완료 (#324) |
| 183 | [HRD 클라이언트·수강생 연결 (AT-7b)](183_attendance_hrd_link.md) | 완료 (#325) |
| 184 | [출결 기록 테이블 3개 (AT-8a)](184_attendance_record_tables.md) | 완료 (#326) |
| 185 | [HRD 출결 조회 작업 (AT-8b)](185_attendance_hrd_poll.md) | 완료 (#327) |
| 186 | [HRD 훈련생 ID를 Airtable `고유 ID`로 (AT-7c)](186_hrd_trainee_id_from_airtable.md) | 완료 (#328) |
| 187 | [출결 판정 도메인 (AT-9)](187_attendance_judgement.md) | 완료 (#329) |
| 188 | [ZEP 로그 수신 연결 (AT-10)](188_attendance_zep_receive.md) | 완료 (#330) |
| 189 | [출결 감시 켜기 삭제·수신 때 감시 조건 확인 (AT-10b)](189_attendance_monitor_switch.md) | 완료 (#331) |
| 190 | [출결 기록 테이블 재구성·수강생 현재 상태 (AT-10c)](190_attendance_record_restructure.md) | 완료 (#332) |
| 191 | [출결 1분 작업·하루 마감·수강 준비 완료 (AT-11)](191_attendance_tick.md) | 완료 (#333) |
| 192 | [출결 히스토리 조회·확인 (AT-12a)](192_attendance_history_check.md) | 완료 (#334) |
| 193 | [출결 정정 기록 (AT-12b)](193_attendance_correction.md) | 완료 (#335) |
| 194 | [출결 Slack 즉시 알림·발송 큐 (AT-13a)](194_attendance_slack_alert.md) | 완료 (#336) |
| 195 | [출결 Slack 알림 버튼·사유 창 (AT-13b-1)](195_attendance_slack_buttons.md) | 완료 (#337) |
| 196 | [출결 Slack 아침 요약 (AT-13b-2)](196_attendance_morning_summary.md) | 완료 (#338) |
| 197 | [출결 판정 보완 (AT-13c-1)](197_attendance_judgement_refine.md) | 완료 (#339) |
| 198 | [출결 재입실 기준: 카메라 ON까지 (AT-13c-1b)](198_attendance_reentry_camera.md) | 완료 (#340) |
| 199 | [출결 수강생 즉시 DM (AT-13c-2a)](199_attendance_student_dm_instant.md) | 완료 (#341) |
| 200 | [출결 처리 결과 수강생 DM (AT-13c-2b-1)](200_attendance_dm_check_result.md) | 완료 (#342) |
| 201 | [출결 정정 수강생 DM (AT-13c-2b-2)](201_attendance_dm_correction.md) | 완료 (#343) |
| 202 | [출결 설정 화면 보완: 하루 기준 시각·추천 채널 이름 (AT-14a)](202_attendance_settings_guide.md) | 완료 (#346) |
| 203 | [설정 › 외부 연결: 연결 상태·최근 성공/실패 (AT-14b)](203_integration_status.md) | 완료 (#348) |
| 204 | [HRD-Net 연결 점검: 회차가 없는 기수는 건너뛰기](204_hrd_probe_target.md) | 완료 (#350) |
| 205 | [공공데이터포털 인코딩 키도 받기](205_holiday_key_encoding.md) | 완료 (#351) |
| 206 | [출결 실시간 현황 API (AT-14c)](206_attendance_live_status.md) | 완료 (#352) |
| 207 | [수강생 출결 상세 API·히스토리 처리 개편 (AT-14d)](207_attendance_student_detail.md) | 완료 (#354) |
| 208 | [출결 정정 요청 출결 여러 개·요청 시각·메모 없앰](208_attendance_correction_codes.md) | 완료 (#357) |
| 209 | [실시간 현황의 HRD-Net 미입실·결석](209_attendance_live_hrd_absent.md) | 완료 (#358) |
| 210 | [오늘 일정 응답에 정상 퇴실 시작 시각](210_attendance_normal_checkout_from.md) | 완료 (#359) |
| 211 | [ZEP 미입실 유예를 HRD 입실 QR 마감 기준으로](211_attendance_zep_grace_from_hrd.md) | 완료 (#360) |
| 212 | [출결 Slack 알림을 색 띠 카드로](212_attendance_slack_alert_layout.md) | 완료 (#361) |
| 213 | [출결 Slack 즉시 알림을 한 블록 줄 목록으로](213_attendance_slack_alert_lines.md) | 완료 (#362) |
| 214 | [출결 Slack 아침 요약을 건수·대상 인원으로](214_attendance_slack_summary_counts.md) | 완료 (#363) |
| 215 | [출결 아침 요약 대상 인원 이름 5명까지](215_attendance_summary_name_cap.md) | 완료 (#364) |
| 216 | [출결 재설계 R-1: 정정·확인 처리·아침 요약·퇴실 마감 걷어내기](216_attendance_redesign_r1_remove.md) | 완료 (#366) |
| 217 | [출결 재설계 R-2: 휴식 통합·1일 제한·불참·결석 대상 판정](217_attendance_redesign_r2_judgement.md) | 완료 (#367) |
| 218 | [출결 재설계 R-3a: 입실 점검·휴식 알림·수강생 DM](218_attendance_redesign_r3a_alerts.md) | 완료 (#368) |
| 219 | [출결 재설계 R-3b: 1회 휴식 초과 경고 결정·경고 확정·외출 처리 대상](219_attendance_redesign_r3b_warning.md) | 완료 (#369) |
| 220 | [출결 재설계 R-4: 종료 요약·09:00 미퇴실 공유·미퇴실 자동 결석 DM](220_attendance_redesign_r4_summary.md) | 완료 (#370) |
| 221 | [출결 재설계 R-5a: 설정 하루 흐름 보완·이전 기수 설정 복사](221_attendance_redesign_r5a_settings.md) | 완료 (#371) |
| 222 | [출결 재설계 R-5b: 실시간 현황·수강생 상세 보완과 날짜 메모](222_attendance_redesign_r5b_live_notes.md) | 완료 (#372) |
| 223 | [출결 재설계 R-5c: 알림 종류별 미리보기·시험 발송](223_attendance_redesign_r5c_notice_previews.md) | 완료 (#373) |
| 224 | [출결 재설계 R-5d: 실시간 현황 HRD-Net 출결·ZEP 수강 상태](224_attendance_redesign_r5d_live_status.md) | 완료 (#375) |
| 225 | [출결 재설계 R-5e: 휴식 기록의 불참 시작·경고 순번·DM 보낸 시각](225_attendance_redesign_r5e_break_details.md) | 완료 (#377) |
| 226 | [출결 재설계 R-6a: 입실 점검·외출 처리 예정 DM을 히스토리 없이](226_attendance_redesign_r6a_notice_anchors.md) | 완료 (#379) |
| 227 | [출결 재설계 R-6b: 히스토리 유형 10가지·알림·확인 필요](227_attendance_redesign_r6b_history_types.md) | 완료 (#380) |
| 228 | [출결 재설계 R-6c: 히스토리 단건 응답에 보낸 알림 문구](228_attendance_redesign_r6c_delivery_content.md) | 완료 (#381) |
| 229 | [출결 발송 이력 API (FA-6 백엔드)](229_attendance_delivery_log_api.md) | 완료 (#383) |
| 230 | [출결 발송 이력 내용 칸에서 제목 그림 문자 빼기](230_attendance_delivery_preview_emoji.md) | 완료 (#386) |
| 231 | [휴가 신청 VA-1: 테이블·권한·단위기간·휴가 수 계산](231_vacation_va1_model.md) | 완료 (#388) |
| 232 | [휴가 신청 VA-2: 하루 단위 저장과 수강생 신청·취소·PDF API](232_vacation_va2_student_api.md) | 완료 (#389) |
| 233 | [휴가 신청 VA-3a: 운영진 승인·반려·취소·HRD 처리 완료 API](233_vacation_va3a_admin_api.md) | 완료 (#390) |
| 234 | [휴가 신청 VA-3b-1: 휴가 알림 발송 큐·문구·스위치 종류](234_vacation_va3b1_notices.md) | 완료 (#391) |
| 235 | [휴가 신청 VA-3b-2 백엔드: 발송 이력·알림 미리보기·시험 발송에 휴가 종류](235_vacation_va3b2_notice_api.md) | 완료 (#392) |
| 236 | [발송 이력 내용 칸: 날짜 범위 `~`·Discord 작은 글씨 줄](236_delivery_preview_tilde_subtext.md) | 완료 (#393) |
| 237 | [휴가 신청 VA-3c-1: 승인된 휴가 날 출결 알림 끄기](237_vacation_va3c1_alert_suppression.md) | 완료 (#395) |
| 238 | [휴가 신청 VA-3c-2 백엔드: 승인된 휴가 날 자동 감시 제외·휴가 표시 API](238_vacation_va3c2_monitoring_exclusion.md) | 완료 (#396) |
| 239 | [휴가 신청 FV-1 보완 백엔드: 신청서 값·휴가 현황 칸·기간 확인·휴가신청서 PDF 맞춤](239_vacation_fv1_api.md) | 완료 (#398) |
| 240 | [휴가 신청 FV-1b 보완 백엔드: 수강생 내 출결현황 API](240_vacation_fv1b_my_attendance_api.md) | 완료 (#400) |
