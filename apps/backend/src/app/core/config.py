"""애플리케이션 설정 (환경변수 / .env)."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "oz-backoffice"
    environment: Literal["local", "test", "staging", "production"] = "local"
    debug: bool = False
    log_level: str = "INFO"
    api_prefix: str = "/api/v1"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])
    # X-Forwarded-For를 믿을 프록시 주소(IP·CIDR). 비우면 직접 연결 주소만 쓴다 (A30)
    trusted_proxies: list[str] = Field(default_factory=list)
    # 로그인 후 돌려보낼 프론트엔드 주소 (성공: /, 실패: /login?error=<code>)
    frontend_base_url: str = "http://localhost:5173"

    # PostgreSQL (Tortoise 형식: postgres://user:pass@host:port/db)
    database_url: str = "postgres://oz:oz@localhost:5432/oz_backoffice"

    # Redis
    redis_url: str = "redis://localhost:6379/0"
    taskiq_redis_url: str = "redis://localhost:6379/1"

    # JWT
    jwt_secret_key: SecretStr = SecretStr("change-me-in-env")
    jwt_algorithm: str = "HS256"
    access_token_ttl_seconds: int = 15 * 60
    refresh_token_ttl_seconds: int = 14 * 24 * 60 * 60
    # 회전 직후 이 시간 안에 같은 refresh가 다시 오면 탈취로 보지 않고 access만 준다
    # (여러 탭의 동시 갱신·네트워크 재전송 대비, decisions A60)
    refresh_reuse_grace_seconds: int = 10
    # refresh 쿠키 Secure 속성.
    # 브라우저는 http://localhost도 보안 출처로 보므로 로컬에서도 true로 둔다
    refresh_cookie_secure: bool = True

    # Google OAuth2 (운영진 로그인)
    google_client_id: str = ""
    google_client_secret: SecretStr = SecretStr("")
    # Google이 인가 code를 돌려보낼 백엔드 콜백 (Google Cloud Console에 같은 값을 등록한다)
    google_redirect_uri: str = "http://localhost:8000/api/v1/auth/google/callback"
    google_allowed_domain: str = "nextrunners.co.kr"

    # Airtable 수강생 명단 (P5). 토큰은 읽기 범위(data.records:read, schema.bases:read)만
    airtable_token: SecretStr = SecretStr("")
    airtable_base_id: str = ""
    # 같은 Base의 두 테이블 (ID tbl... 또는 이름)
    airtable_student_table_id: str = ""  # 수강생 정보
    airtable_bootcamp_table_id: str = ""  # 과정-기수 (기수별 레코드, decisions A20)

    @property
    def airtable_configured(self) -> bool:
        return bool(
            self.airtable_token.get_secret_value()
            and self.airtable_base_id
            and self.airtable_student_table_id
            and self.airtable_bootcamp_table_id
        )

    # AWS S3 (비공개 버킷 1개 + prefix: contracts/, profiles/ ...)
    # 로컬·CI는 S3 에뮬레이터(floci)를 endpoint로 지정한다.
    # 운영은 endpoint 없이 AWS 기본 엔드포인트를 쓴다.
    aws_region: str = "ap-northeast-2"
    # 비워두면 boto 기본 자격 증명 체인(IAM 역할, 환경 프로파일)을 쓴다
    aws_access_key_id: str | None = None
    aws_secret_access_key: SecretStr | None = None
    s3_bucket: str = ""
    # 서버가 S3 API를 호출할 주소 (예: compose 내부 http://s3:4566)
    s3_endpoint_url: str | None = None
    # 브라우저에 주는 presigned URL을 서명할 주소 (예: http://localhost:4566)
    # 없으면 s3_endpoint_url을 쓴다
    s3_public_endpoint_url: str | None = None
    s3_presigned_get_ttl_seconds: int = 10 * 60
    s3_presigned_post_ttl_seconds: int = 10 * 60

    # 메일·SMS 발송 (decisions A4). console은 로그로 출력하는 개발용 드라이버이며,
    # 운영(environment=production)에서는 발송을 거부한다(503).
    mail_driver: Literal["console", "gmail"] = "console"
    sms_driver: Literal["console"] = "console"
    mail_sender_name: str = "오즈코딩스쿨"
    # Gmail API 발송 계정 (도메인 전체 위임으로 이 사용자를 대신해 보낸다, gmail.send)
    gmail_sender: str = ""
    # 서비스 계정 키 JSON 원문 (한 줄). 도메인 전체 위임이 설정된 서비스 계정이어야 한다
    google_service_account_json: SecretStr = SecretStr("")
    # Google Meet (decisions A46·A48). disabled면 공간을 만들지 않는다(주기 작업이 설정 후 채운다).
    # google이면 서비스 계정이 위임(meetings.space.created)으로 GMAIL_SENDER를 대신해 공간을 만든다
    meet_driver: Literal["disabled", "google"] = "disabled"
    # Meet 이벤트 (A49): Workspace Events가 발행할 토픽, 워커가 pull할 구독 (전체 경로)
    meet_pubsub_topic: str = ""  # projects/<PROJECT_ID>/topics/<TOPIC>
    meet_pubsub_subscription: str = ""  # projects/<PROJECT_ID>/subscriptions/<SUBSCRIPTION>
    # 주최 계정(GMAIL_SENDER) Google 사용자 ID (관리 콘솔 사용자 주소의 숫자, A51). 구독 대상
    meet_organizer_user_id: str = ""
    # 녹화 정리 최상위 폴더(공유 드라이브 `멘토링 녹화`) ID (A54). 비우면 수집·정리를 하지 않는다
    meet_recordings_folder_id: str = ""

    # 법정공휴일 (decisions A95·B16). fixed는 2025~2027 고정 자료(개발·테스트),
    # data_go_kr는 공공데이터포털 특일 정보 API를 호출한다(운영)
    holiday_driver: Literal["fixed", "data_go_kr"] = "fixed"
    # 공공데이터포털 서비스 키 (일반 인증키 Decoding 값)
    holiday_api_key: SecretStr = SecretStr("")

    # HRD-Net 출결 API (decisions T38·T47). console은 고정 자료(개발·테스트)이며,
    # 운영(environment=production)에서는 연결 안 됨으로 본다(503). 키는 로그·응답에 남기지 않는다
    hrd_driver: Literal["console", "http"] = "console"
    hrd_api_key: SecretStr = SecretStr("")

    # 출결 감시 Slack·Discord 봇 (decisions T5·T10). console은 호출하지 않는 개발용 드라이버이며,
    # 운영(environment=production)에서는 연결 안 됨으로 본다(503). 토큰은 API로 돌려주지 않는다
    slack_driver: Literal["console", "slack"] = "console"
    slack_bot_token: SecretStr = SecretStr("")
    # Events·Interactivity 요청 서명 검증용
    slack_signing_secret: SecretStr = SecretStr("")
    # 이 워크스페이스의 요청만 받는다 (auth.test의 team_id)
    slack_workspace_id: str = ""
    # 디스코드 관리(D11)와 같은 봇을 쓴다 (T10)
    discord_driver: Literal["console", "discord"] = "console"
    discord_bot_token: SecretStr = SecretStr("")

    # 업무상 날짜 경계 기준 타임존
    business_timezone: str = "Asia/Seoul"


@lru_cache
def get_settings() -> Settings:
    return Settings()
