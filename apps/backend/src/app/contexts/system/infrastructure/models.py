"""system 컨텍스트 Tortoise 모델 (단일 app `models`).

DBML: docs/database_schema_v2.dbml — integration_statuses
"""

from tortoise import fields, models


class IntegrationStatusModel(models.Model):
    # slack·discord·hrd·google·airtable·data_go_kr (CHECK는 마이그레이션)
    kind = fields.CharField(max_length=20, primary_key=True)
    last_success_at = fields.DatetimeField(null=True)
    last_success_detail = fields.CharField(max_length=200, null=True)
    last_failure_at = fields.DatetimeField(null=True)
    last_failure_detail = fields.CharField(max_length=200, null=True)
    last_failure_error = fields.CharField(max_length=100, null=True)
    updated_at = fields.DatetimeField(auto_now=True)

    class Meta:
        table = "integration_statuses"
