"""vacancy source and external_id

Revision ID: b70d62a774a9
Revises: 10ae93069642
Create Date: 2026-12-06 00:23:53.809165

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b70d62a774a9'
down_revision: Union[str, Sequence[str], None] = '10ae93069642'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """hh_id -> (source, external_id): вакансии теперь приходят из нескольких источников.

    Написано вручную: autogenerate увидел бы "удалена колонка hh_id, добавлена external_id"
    и удалил бы данные. Здесь колонка переименовывается, данные сохраняются.
    """
    op.add_column("vacancies", sa.Column("source", sa.String(length=20), nullable=True))
    # Все вакансии, сохраненные до этой миграции, пришли с hh.ru
    op.execute("UPDATE vacancies SET source = 'hh' WHERE source IS NULL")
    op.alter_column("vacancies", "source", existing_type=sa.String(length=20), nullable=False)

    op.drop_index("ix_vacancies_hh_id", table_name="vacancies")
    op.alter_column(
        "vacancies",
        "hh_id",
        new_column_name="external_id",
        existing_type=sa.String(length=50),
        type_=sa.String(length=100),
        existing_nullable=False,
    )
    op.create_unique_constraint(
        "uq_vacancy_source_external_id", "vacancies", ["source", "external_id"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_vacancy_source_external_id", "vacancies", type_="unique")
    # В старой схеме hh_id уникален глобально, а у разных источников id могут совпадать.
    # Поэтому при откате удаляем вакансии не с hh.ru (откат схемы с потерей этих данных).
    op.execute("DELETE FROM vacancies WHERE source <> 'hh'")
    op.alter_column(
        "vacancies",
        "external_id",
        new_column_name="hh_id",
        existing_type=sa.String(length=100),
        type_=sa.String(length=50),
        existing_nullable=False,
    )
    op.create_index("ix_vacancies_hh_id", "vacancies", ["hh_id"], unique=True)
    op.drop_column("vacancies", "source")
