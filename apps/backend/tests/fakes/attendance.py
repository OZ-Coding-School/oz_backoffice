"""출결 테스트용 대역."""


class RecordingAlertKicker:
    """발송 작업 깨우기를 센다 (TaskiqAlertKicker 대신)."""

    def __init__(self) -> None:
        self.kicks = 0

    async def kick(self) -> None:
        self.kicks += 1
