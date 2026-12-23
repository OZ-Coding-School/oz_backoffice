# 외부 준비물 설정 가이드

개발에 필요한 외부 서비스 설정을 모았다. 운영 서버 배포 설정은 [`production_notes.md`](production_notes.md)에 따로 정리한다.
값(키·시크릿)은 이 문서나 저장소에 적지 않는다. `apps/backend/.env`(로컬)나 운영 비밀 저장소에만 넣는다.

| # | 준비물 | 필요한 단계 | 담당 | 상태 (2026-11-12) |
| --- | --- | --- | --- | --- |
| 1 | Google 서비스 계정 + 도메인 전체 위임(DWD) — Gmail 발송 | P7 (구현 완료, 실발송 미확인) | GCP 관리자 + Workspace 관리자 | **위임 확인(11-12)**: `gmail.send` 위임 토큰 발급 성공(1-5). 실발송(`send-test-mail`)은 미확인 |
| 2 | DWD에 Meet·Drive 범위 추가 + 녹화 폴더 공유 | P12, P13 | Workspace 관리자 | **완료(11-13)**: 위임 네 범위(gmail.send·Meet 2개·drive) 확인, 폴더 공유·공유 드라이브 멤버, 이동·중계 실제 확인 |
| 3 | Google Cloud API 사용 설정 + Pub/Sub 토픽·구독 | P12 | GCP 관리자 | 미착수 |
| 4 | SMS 발송 업체 계약·발신번호 등록 | P7 어댑터(별도 PR) | 사용자 | 업체 미정 (현재 console 드라이버) |
| 5 | Google OAuth 클라이언트 (운영진 로그인) | P2 (구현 완료) | GCP 관리자 | 로컬 등록 완료, 운영 URI는 배포 때 |
| 6 | Airtable 토큰 | P5 (구현 완료) | 사용자 | 완료 |
| 8 | 공공데이터포털 특일 정보 API 서비스 키 (법정공휴일) | BE-3n (구현 완료) | 사용자 | 미신청 (로컬은 `HOLIDAY_DRIVER=fixed`) |
| 9 | Slack 앱 + Discord 봇 (출결 감시) | AT-2·AT-10·AT-13 (구현 완료): Slack 이벤트·버튼 수신 주소, Slack 알림, 수강생 Discord DM | Slack 워크스페이스 관리자 + 사용자 | 미착수 (로컬은 `SLACK_DRIVER=console`·`DISCORD_DRIVER=console`) |
| 10 | HRD-Net(고용24) 훈련기관 API 인증키 (출결) | AT-7b (구현 완료) | 사용자 | **로컬 확인(12-15)**: 수강생 출결 상태·월별 출결 실제 조회 |
| 7 | AWS S3 운영 버킷·IAM | 운영 배포 | AWS 관리자 | 배포 때 ([운영 참고](production_notes.md#3-aws-s3)) |

---

## 1. Google 서비스 계정 + 도메인 전체 위임 (Gmail 발송)

백엔드는 서비스 계정이 회사 계정(`GMAIL_SENDER`)을 대신해 Gmail API로 메일을 보낸다(decisions A8·A29·B13). 범위는 `https://www.googleapis.com/auth/gmail.send` 하나다.

### 1-1. 서비스 계정과 키 (GCP 콘솔)
1. [Google Cloud Console](https://console.cloud.google.com/)에서 회사 Workspace 조직에 속한 프로젝트를 고른다(없으면 만든다).
2. **API 및 서비스 → 라이브러리**에서 **Gmail API**를 사용 설정한다.
3. **IAM 및 관리자 → 서비스 계정 → 서비스 계정 만들기**. 이름 예: `oz-backoffice`. 프로젝트 역할은 주지 않아도 된다(Gmail 발송에는 IAM 역할이 필요 없다).
4. 만든 서비스 계정 → **세부정보** 탭에서 **고유 ID(숫자 21자리, OAuth 2 클라이언트 ID)** 를 복사해 둔다. 1-2에서 쓴다.
5. **키 → 키 추가 → 새 키 만들기 → JSON**. 내려받은 파일은 저장소 밖에 보관한다.
   - 조직 정책 `iam.disableServiceAccountKeyCreation`이 켜져 있으면 키를 만들 수 없다. 조직 관리자가 이 프로젝트만 예외로 둬야 한다.
6. `.env`에는 JSON을 한 줄로 바꿔 작은따옴표로 감싸 넣는다.
   ```bash
   python3 -c "import json,sys; print(json.dumps(json.load(open(sys.argv[1]))))" key.json
   # → GOOGLE_SERVICE_ACCOUNT_JSON='{"type": "service_account", ...}'
   ```

### 1-2. 도메인 전체 위임 (Workspace 관리 콘솔, 최고 관리자 권한 필요)
1. [admin.google.com](https://admin.google.com/) → **보안 → 액세스 및 데이터 관리 → API 제어 → 도메인 전체 위임 관리**.
2. **새로 추가**:
   - 클라이언트 ID: 1-1의 **고유 ID(숫자)**. 서비스 계정 이메일이 아니다.
   - OAuth 범위: `https://www.googleapis.com/auth/gmail.send`
3. **승인**. 반영까지 보통 몇 분, 길면 24시간 걸린다.

### 1-3. 발신 계정
- `GMAIL_SENDER`는 Workspace의 **실제 사용자 계정**이어야 한다(라이선스가 있고 Gmail 서비스가 켜진 계정). 그룹 주소나 별칭은 대신할 수 없다.
- 발신 표시 이름은 `MAIL_SENDER_NAME`(기본 "오즈코딩스쿨")이다.

### 1-4. 확인
```bash
docker compose exec api python -m app.cli send-test-mail <받는주소>
```
- `MAIL_DRIVER=gmail`, `GMAIL_SENDER`, `GOOGLE_SERVICE_ACCOUNT_JSON`이 있어야 한다.

### 1-5. `unauthorized_client`가 날 때 확인할 것
**2026-11-12 진단:** 범위별로 위임 토큰만 발급해 봤다(메일 발송 없음, 키 값 출력 없음).
- 처음에는 `.env`에 다른 프로젝트의 키가 들어 있어 네 범위 모두 `unauthorized_client`였다. 범위가 하나도 통과하지 않으면 범위 오타보다 **키(클라이언트 ID)가 위임 등록과 다른 경우**를 먼저 의심한다.
- 키 교체 후(프로젝트 `ozcodingschool-web-developer`, 고유 ID 끝 6자리 `835476`) `gmail.send`는 **성공**했다. `meetings.space.created`·`meetings.space.readonly`·`drive.readonly`는 아직 `unauthorized_client`다 → 2번대로 같은 클라이언트 ID에 Meet 두 범위를 추가한다(Drive는 위임 대신 폴더 공유, A47).

이 오류는 키는 맞지만 **위임이 등록·반영되지 않았다**는 뜻이다. 아래를 차례로 확인한다.
1. 1-2에 넣은 클라이언트 ID가 **지금 쓰는 키 파일의 `client_id`** 와 같은가. 키 JSON의 `client_id` 값과 관리 콘솔에 등록된 ID를 비교한다. 서비스 계정을 새로 만들었다면 ID가 바뀐다.
2. 범위 문자열이 정확히 `https://www.googleapis.com/auth/gmail.send`인가. 앞뒤 공백, 쉼표 구분, `http` 오타가 흔하다. 코드가 요청하는 범위와 **완전히 같아야** 한다(등록 범위보다 많이 요청하면 거부된다).
3. 등록 후 충분히 기다렸는가(최대 24시간).
4. 서비스 계정이 속한 프로젝트가 회사 Workspace 조직 밖(개인 계정 프로젝트)이어도 위임은 가능하다. 다만 조직 정책으로 외부 위임을 막아 두었는지 Workspace 관리자에게 확인한다.
5. `GMAIL_SENDER`가 위임을 등록한 Workspace 도메인의 사용자인가.

---

## 2. 도메인 전체 위임에 Meet 범위 추가 + 녹화 폴더 공유 (P12·P13)

Meet REST API는 사용자 인증만 지원해 서비스 계정은 위임으로만 호출할 수 있다. Drive 파일은 위임 없이 **폴더 공유**로 서비스 계정 자신의 권한으로 읽는다(decisions A47).

### 2-1. 위임 범위 (P12)
1-2에서 등록한 같은 클라이언트 ID의 범위를 **편집**해 아래 세 개를 쉼표로 구분해 한 줄로 넣는다.
```text
https://www.googleapis.com/auth/gmail.send,https://www.googleapis.com/auth/meetings.space.created,https://www.googleapis.com/auth/meetings.space.readonly
```

| 범위 | 용도 |
| --- | --- |
| `https://www.googleapis.com/auth/gmail.send` | 메일 발송 (기존) |
| `https://www.googleapis.com/auth/meetings.space.created` | 멘토링 세션용 Meet 공간 생성·설정 |
| `https://www.googleapis.com/auth/meetings.space.readonly` | 회의 기록(참가·녹화·전사) 조회, Workspace Events 구독 |

### 2-2. 녹화 정리 (P13, A53·A54)
녹화·전사·스마트 메모는 Meet이 주최 계정 Drive의 `Google Meet` 폴더(회의별 하위 폴더)에 만든다. 백엔드가 이를 공유 드라이브 `멘토링 녹화/과정명/N기/멘토 실명/YYYY-MM`으로 옮기고 중계한다.
1. **위임 범위에 `drive` 추가:** 개인 Drive 파일을 공유 드라이브로 옮기는 것은 소유자만 할 수 있어 주최 계정을 대신해 옮긴다(`drive.metadata`로는 공유 드라이브 이동 불가). 2-1의 범위 끝에 `,https://www.googleapis.com/auth/drive`를 붙인다.
2. **주최 계정을 공유 드라이브 멤버로:** `멘토링 녹화` 공유 드라이브에 `GMAIL_SENDER`를 **콘텐츠 관리자** 이상으로 추가한다.
3. **서비스 계정 공유:** 주최 계정 Drive의 `Google Meet` 폴더와 공유 드라이브 `멘토링 녹화`(또는 그 공유 드라이브)에 서비스 계정 이메일을 **편집자**로 추가한다. 폴더 만들기·파일 정보·중계는 서비스 계정 자신의 권한으로 한다.
4. `.env`에 `MEET_RECORDINGS_FOLDER_ID=<멘토링 녹화 폴더 ID>`를 넣는다.
- 2026-11-13 확인: 편집자 공유만으로는 이동이 거부된다(`canMoveItemOutOfDrive=false`). 서비스 계정은 공유 드라이브에서 영구 삭제 권한이 없어 휴지통으로만 옮긴다.
- 백엔드는 Meet API가 알려 준 세션 파일만 옮기고 읽는다. 주최 계정의 다른 회의 파일도 같은 폴더에 있으므로, 장기적으로는 멘토링 전용 주최 계정을 따로 두는 것이 깔끔하다.

### 2-3. 함께 확인할 것
- **자동 녹화 조건(2026-11-13 확인):** 자동 녹화·전사·메모는 주최자나 공동 주최자가 웹으로 들어와야 시작된다. 백엔드가 공간을 만들 때 주최자 관리를 켜고 담당 멘토의 가입 이메일을 공동 주최자로 등록한다(A52). 멘토는 그 이메일의 Google 계정으로 로그인해 들어와야 한다.
- Meet 공간 주최 계정은 **`GMAIL_SENDER`** 다(A46). 녹화 파일은 이 계정 Drive의 `Google Meet` 폴더 아래 회의별 하위 폴더에 쌓인다(Google 도움말 기준, 위치는 바꿀 수 없음). 다른 저장소로 옮길지는 P13에서 정한다.
- 그 계정의 **Workspace 버전이 Meet 녹화·전사를 지원**하는지 확인한다(Business Standard 이상 등). 관리 콘솔 → **앱 → Google Workspace → Google Meet → Meet 동영상 설정**에서 녹화가 허용돼 있어야 한다.
- 자동 녹화·전사·스마트 메모(공간 설정으로 회의 시작 시 생성, A46)를 해당 버전에서 지원하는지 P12 전에 확인한다.

---

## 3. Google Cloud API 사용 설정 + Pub/Sub (P12)

Meet 회의 시작·종료·녹화 생성 이벤트를 Workspace Events API → Pub/Sub 토픽으로 받고, 워커가 **pull 구독**으로 가져온다(구현 계획 P12).

### 3-1. API 사용 설정 (1-1과 같은 프로젝트, 현재 `ozcodingschool-web-developer`)
**API 및 서비스 → 라이브러리**에서 다음을 사용 설정한다.
- Google Meet REST API
- Google Workspace Events API
- Google Drive API
- Cloud Pub/Sub API

### 3-2. 토픽과 구독
```bash
gcloud config set project <PROJECT_ID>
gcloud pubsub topics create oz-meet-events
gcloud pubsub subscriptions create oz-meet-events-pull \
  --topic=oz-meet-events \
  --ack-deadline=60 \
  --message-retention-duration=7d \
  --expiration-period=never
```
- 이름은 예시다. `.env`에 전체 경로로 넣는다: `MEET_PUBSUB_TOPIC=projects/<PROJECT_ID>/topics/oz-meet-events`, `MEET_PUBSUB_SUBSCRIPTION=projects/<PROJECT_ID>/subscriptions/oz-meet-events-pull`, `MEET_DRIVER=google`, `MEET_ORGANIZER_USER_ID=<주최 계정 사용자 ID>`(관리 콘솔 → 디렉터리 → 사용자 → `GMAIL_SENDER` 계정 → 주소창 `admin.google.com/ac/users/<숫자>`의 숫자, A51).
- 구독 방식은 pull 그대로다. 백엔드 worker가 이 구독을 **streaming pull**로 실시간 수신한다(A50).
- 로컬·운영을 나누려면 토픽·구독을 환경별로 따로 만든다(예: `oz-meet-events-local`).

### 3-3. 권한
1. **Meet 이벤트 발행 권한:** Workspace Events가 토픽에 메시지를 넣을 수 있게 Google 시스템 계정에 발행 권한을 준다.
   ```bash
   gcloud pubsub topics add-iam-policy-binding oz-meet-events \
     --member="serviceAccount:meet-api-event-push@system.gserviceaccount.com" \
     --role="roles/pubsub.publisher"
   ```
2. **구독 읽기 권한:** 백엔드 서비스 계정(1-1)이 구독에서 메시지를 가져오게 한다.
   ```bash
   gcloud pubsub subscriptions add-iam-policy-binding oz-meet-events-pull \
     --member="serviceAccount:oz-backoffice@<PROJECT_ID>.iam.gserviceaccount.com" \
     --role="roles/pubsub.subscriber"
   ```
   - Pub/Sub은 위임이 아니라 **서비스 계정 자신의 IAM 권한**으로 호출한다.
3. Workspace Events 구독은 백엔드가 **주최 계정(`GMAIL_SENDER`) 하나를 대상으로** 만들고 6시간마다 갱신한다(위임, 2번의 Meet 범위, A49). 별도 콘솔 작업은 없다.

### 3-3a. 콘솔 화면으로 만들기 (명령어 대신)
3-2·3-3과 같은 결과를 Google Cloud 콘솔에서 만든다(프로젝트 선택 후).
1. **Pub/Sub → 주제 → 주제 만들기**: 주제 ID `oz-meet-events`, "기본 구독 추가"는 해제 → 만들기.
2. 만든 주제 → **권한 → 주 구성원 추가**: `meet-api-event-push@system.gserviceaccount.com`, 역할 **Pub/Sub 게시자** → 저장.
3. **Pub/Sub → 구독 → 구독 만들기**: 구독 ID `oz-meet-events-pull`, 주제는 1번, 전송 유형 **가져오기(Pull)**, 확인 기한 60초, 메시지 보관 7일, 만료 기간 **만료되지 않음** → 만들기.
4. 만든 구독 → **권한 → 주 구성원 추가**: 백엔드 서비스 계정 이메일(`…@<PROJECT_ID>.iam.gserviceaccount.com`), 역할 **Pub/Sub 구독자** → 저장.
5. `.env`에 전체 경로로 넣는다(3-2 참고).

### 3-4. 확인 (P12 구현 후)
- 위임 등록 후 worker 로그에 `Meet 이벤트 구독: created`와 `Meet 이벤트 실시간 수신 시작`이 보이는지 확인한다(구독 작업은 6시간마다라 처음에는 수동으로 한 번 실행한다).
- 멘토링 세션 공간에서 회의를 열고 닫은 뒤 세션 응답의 진행 상태·실제 시각이 바뀌는지 본다. worker를 멈춘 상태라면 `gcloud pubsub subscriptions pull oz-meet-events-pull --limit=5`로 메시지가 쌓이는지 볼 수 있다(ack하지 않는다).

---

## 4. SMS 발송 업체 (P7 어댑터, 별도 PR)

지금은 `SMS_DRIVER=console`로 인증번호를 로그에만 남긴다(A29). 운영(`ENVIRONMENT=production`)에서 console이면 SMS 발송은 503(`sms_not_configured`)이다.

### 4-1. 업체 결정 (사용자 결정 필요)
국내 문자 API 예: NHN Cloud Notification(SMS), Naver Cloud SENS, 솔라피(Solapi), 알리고. 비교할 항목은 다음과 같다.
- 단문(SMS) 건당 단가, 최소 충전·월 기본료
- REST API 인증 방식(API 키·시크릿, HMAC 서명), 발송 IP 허용 목록 요구 여부
- 발송 결과 조회·웹훅, 대량 발송 제한, 장애 이력
- 회사가 이미 쓰는 클라우드·계약이 있으면 그 업체가 정산·관리에 유리하다

### 4-2. 업체가 정해지면 할 일
1. **사업자 회원 가입**과 충전·결제 수단 등록.
2. **발신번호 사전 등록**(전기통신사업법상 필수): 회사 대표번호 등 발신번호를 등록하고, 업체가 요구하는 서류(통신서비스 이용증명원, 사업자등록증 등)를 제출한다. 승인까지 보통 1~3영업일.
3. **API 키·시크릿 발급**. 업체가 IP 허용 목록을 요구하면 로컬 개발 IP와 운영 서버의 고정 출구 IP를 등록한다.
4. 개발팀에 전달: 업체 이름, API 문서 주소, 키·시크릿(비밀 저장소로), 등록된 발신번호. 이후 어댑터 PR에서 `SMS_DRIVER`에 업체 값을 추가하고 설정 키를 `.env.example`에 더한다.
5. 문구는 `[오즈코딩스쿨] 인증번호 123456 (10분 이내 입력)`(A29)로 SMS 한 건 길이 안이다.

---

## 5. Google OAuth 클라이언트 (운영진 로그인)

로컬은 등록돼 있다. 운영 배포 때 아래를 추가한다(A15: 콜백은 백엔드가 받는다).
1. GCP 콘솔 → **API 및 서비스 → 사용자 인증 정보** → 기존 OAuth 2.0 클라이언트 ID(웹 애플리케이션) 편집.
2. **승인된 리디렉션 URI**에 운영 백엔드 콜백 추가: `https://<API 도메인>/api/v1/auth/google/callback`
3. **OAuth 동의 화면**은 사용자 유형 **내부**(회사 Workspace 계정만)로 둔다. `GOOGLE_ALLOWED_DOMAIN`(기본 `nextrunners.co.kr`)으로 한 번 더 막는다.
4. 운영 환경 변수: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`(2의 값).

---

## 6. Airtable (완료)

- Personal Access Token 범위: `data.records:read`, `schema.bases:read`. 대상 Base: KDT 학생관리툴.
- 디스코드 역할부여(DB-11a, decisions G21)도 같은 토큰을 쓴다. 베이스캠프 단계가 과정별 **CRM 모집 Base**의 '최종선발' 테이블을 읽고 '디코' 칸을 체크하므로, 토큰에 `data.records:write` 범위와 **과정별 CRM 모집 Base 접근**을 더한다. CRM Base ID는 과정마다 학사 > 과정·기수의 'CRM Base ID'에 넣는다.
- 환경 변수: `AIRTABLE_TOKEN`, `AIRTABLE_BASE_ID`, `AIRTABLE_STUDENT_TABLE_ID`, `AIRTABLE_BOOTCAMP_TABLE_ID`.
- 토큰을 다시 발급하면 운영 비밀 저장소의 값도 바꾼다.

## 8. 공공데이터포털 특일 정보 API (법정공휴일)

법정공휴일(대체공휴일·선거일·임시공휴일 포함)을 매일 받아 DB에 저장한다(decisions A95·B16).

1. [공공데이터포털](https://www.data.go.kr)에 로그인하고 **'한국천문연구원_특일 정보'** 를 검색해 [활용신청]한다(개발계정, 자동 승인). 쓰는 기능은 **국경일·공휴일 정보 조회(`getRestDeInfo`)** 하나다.
2. 마이페이지 → 데이터 활용 → 그 API의 **일반 인증키(Decoding)** 를 복사한다. 승인 직후에는 키가 동기화되기까지 1~2시간 `SERVICE_KEY_IS_NOT_REGISTERED_ERROR`가 날 수 있다.
3. 환경 변수: `HOLIDAY_DRIVER=data_go_kr`, `HOLIDAY_API_KEY=<Decoding 키>`(Encoding 키를 넣어도 백엔드가 디코딩해 쓴다, decisions T68). 키 값은 비밀 저장소에 둔다.
4. 확인: 운영진 화면 설정 > 공휴일에서 [지금 가져오기] → 올해·내년 건수와 동기화 시각이 나오면 된다. 실패하면 503 `holiday_sync_failed`이고 worker 로그에 실패 원인(예외 종류)이 남는다.
5. 개발계정 트래픽은 하루 10,000건이다. 정기 작업은 하루 2건(올해·내년)만 부른다.

## 9. Slack 앱 + Discord 봇 (출결 감시)

출결 감시(Auto_monitor 이전, decisions T1·T5·T10·T17)는 ZEP 로그 채널의 새 메시지를 **Slack Events API로 실시간 수신**하고(채널 이력은 읽지 않음), 과정 Slack 알림 채널과 수강생 Discord DM으로 알린다. 토큰은 환경 변수에만 둔다.

### 9-1. Slack 앱
1. [api.slack.com/apps](https://api.slack.com/apps)에서 앱을 만든다(기존 Auto_monitor 앱을 그대로 써도 된다. 예전 예시 파일에 토큰이 들어간 이력이 있어 **토큰 재발급을 권장**한다). Slack CLI로 만드는 워크플로우용 앱(Deno 함수)이 아니라 일반 앱이어야 Request URL을 넣을 수 있다. **Request URL은 앱마다 하나**라 개발용(터널 주소)과 운영용 앱을 따로 만든다.
2. **OAuth & Permissions → Bot Token Scopes**: `channels:history`, `groups:history`(로그 채널 메시지 이벤트를 받는 데 필요. 채널을 읽어 오지는 않는다), `channels:read`, `groups:read`, `users:read`, `chat:write`, `groups:write`(화면에서 비공개 알림·ZEP 로그 채널 만들기, T27). 워크스페이스에 설치하고 **Bot User OAuth Token**(`xoxb-…`)을 복사한다.
3. **Basic Information → Signing Secret**을 복사한다. 워크스페이스 ID(`T…`)는 연결 상태 화면(`GET /api/v1/admin/attendance/connection`)의 `team_id`로도 확인할 수 있다.
4. **Event Subscriptions**(ZEP 로그 수신): 켜고 Request URL `https://<백엔드>/api/v1/integrations/slack/events`(AT-10. Slack이 `url_verification`으로 확인하므로 백엔드가 떠 있어야 저장된다), **Subscribe to bot events**에 `message.channels`·`message.groups`.
5. **Interactivity & Shortcuts**(알림 버튼): 켜고 Request URL `https://<백엔드>/api/v1/integrations/slack/interactions`(재설계 R-3b, decisions T88. 1회 휴식 제한 초과 알림의 [제재 없음]·[경고 처리] 버튼과 제재 없음 사유 창). 두 주소 모두 바꾸면 앱을 다시 설치한다.
6. **ZEP 로그 채널**과 **과정별 Slack 알림 채널**에 봇을 초대한다(`/invite @봇`). 출결 설정 화면의 [채널 만들기]로 만든 채널에는 봇이 이미 들어가 있다. 봇은 들어간 채널의 새 메시지만 받는다. 채널 ID(`C…`)는 채널 정보 맨 아래에서 복사해 기수 감시 설정·과정 알림 채널에 넣는다.
7. 환경 변수: `SLACK_DRIVER=slack`, `SLACK_BOT_TOKEN`, `SLACK_SIGNING_SECRET`, `SLACK_WORKSPACE_ID`.
8. 알림의 조교·매니저 태그와 버튼을 누른 사람 확인은 직원 정보의 **Slack 멤버 ID**(`U…`)로 한다. 버튼은 그 기수 출결 관리 권한(`attendance.monitor.manage`)이 있는 직원만 처리할 수 있다.

### 9-2. Discord 봇 (디스코드 관리와 공유, T10)
1. [Discord Developer Portal](https://discord.com/developers/applications)에서 앱 → Bot을 만들고 **토큰**을 복사한다.
2. **Privileged Gateway Intents → SERVER MEMBERS INTENT**를 켠다(서버 멤버 목록으로 수강생 Discord 계정을 연결한다).
3. 기수 Discord 서버에 봇을 초대한다(메시지 보내기·채널 보기 권한). 기수의 서버는 학사 기수의 Discord 서버(`cohorts.discord_guild_id`)를 쓴다. 수강생 DM은 봇과 같은 서버에 있고 서버 멤버의 DM을 막지 않은 수강생에게만 간다(막았으면 발송 실패로 기록).
4. 환경 변수: `DISCORD_DRIVER=discord`, `DISCORD_BOT_TOKEN`.

### 9-3. 확인
- 설정 > 외부 연결 화면(FA-2) 또는 `GET /api/v1/admin/attendance/connection`: Slack `connected`·`team_matches: true`, Discord `connected`이면 된다. 실패하면 `state: error`와 오류 코드(`invalid_auth`, `http_401` 등)가 나온다.
- 수신(AT-10): 서명(`SLACK_SIGNING_SECRET`, ±300초)이 틀리면 401, 다른 워크스페이스(`team_id` ≠ `SLACK_WORKSPACE_ID`)면 403. 진행 중이고 그날이 감시일인 기수의 ZEP 로그 채널 메시지 중 수강 중 수강생의 것만 판정하고(T53), 나머지(다른 채널·수정·삭제·입장 알림·ZEP 형식이 아닌 글·모르는 닉네임)는 200으로 받고 버린다. 판정되면 수강생 현재 상태(`attendance_presences`)·휴식 구간(`attendance_breaks`)·히스토리(`attendance_histories`)가 쌓인다. `attendance_days`는 HRD-Net 값만 담는다(T53).
- 감시 켜기·끄기는 없다(T53). ZEP 로그 채널을 지정한 진행 중 기수는 바로 감시한다. Slack 연결 상태는 설정 점검에서 본다.
- **알림은 기수마다 켜야 나간다.** 기수 출결 설정의 `slack_alerts_enabled`(운영진 Slack 알림·아침 요약)와 `student_dm_enabled`(수강생 Discord DM)는 기본 꺼짐이다(T58 ⑨).
- 버튼(AT-13b-1): 과정 알림 채널의 확인 필요 알림에서 [정정 불필요]를 누르면 사유 창이 뜨고, 저장하면 알림의 버튼이 처리 줄로 바뀐다. 직원 Slack 멤버 ID가 없거나 그 기수 `attendance.monitor.manage` 권한이 없으면 본인에게만 안내가 뜬다.
- 아침 요약(AT-13b-2): 매일 08:00 알림을 켠 기수 중 전날이 감시일인 기수에 전날 확인 대기 요약이 올라온다.
- 수강생 DM(AT-13c-2a): 출결 설정 화면의 시험 DM(`POST …/attendance/discord/test`)은 고른 문구를 예시 값으로 채워 운영진 **본인**에게 `[시험]`을 붙여 보낸다. `DISCORD_DRIVER=console`이면 보내지 않고 문구만 돌려준다.

## 10. HRD-Net 훈련기관 API (출결)

공식 출결은 HRD-Net 수강생 출결 API로 확인하고(decisions T38), 수강생과는 훈련생 ID로 연결한다. 훈련생 ID는 Airtable 수강생 정보의 `고유 ID`를 명단 동기화가 저장한다(T50).

1. 훈련기관 담당자가 발급받은 **HRD-Net(고용24) 훈련기관 API 인증키**를 쓴다. 쓰는 API는 `HRDPOA60_4.jsp` 하나다(수강생 출결 상태 정보, `srchTorgId=student_detail`이면 월별 출결정보). 요청 주소는 실제 API 주소로 302를 보내고 클라이언트가 따라간다.
2. 환경 변수: `HRD_DRIVER=http`, `HRD_API_KEY=<인증키>`. 키 값은 `.env`나 비밀 저장소에만 둔다. 키는 쿼리 파라미터로 가므로 백엔드는 httpx 요청 로그에서 `authKey` 값을 `***`로 가린다. 로컬 기본값은 `console`(고정 자료, 외부 호출 없음)이다.
3. 기수마다 학사 > HRD 과정의 **HRD 과정 ID**와 회차가 있어야 한다. 없으면 404 `hrd_course_missing`.
4. 확인: `docker compose exec api python -m app.cli hrd-check <기수 ID>` — HRD 훈련생 수와 저장된 훈련생 ID의 일치 수, 이번 달 출결 행 수, 오늘 입실·퇴실 수와 코드 분포를 건수로만 보여 준다(이름·생년월일은 출력하지 않음). `HRD_DRIVER`가 console이면 `-e HRD_DRIVER=http`로 그 명령만 바꿔 실행할 수 있다.
5. 당일 반영(2026-12-15 확인): 입실·퇴실 시각은 당일 조회에 나오지만 출결 코드는 퇴실 전까지 `02`(결석)이고 일찍 나가면 `05`(조퇴)다. 확정 코드는 다음 날 다시 조회한다(AT-8).
