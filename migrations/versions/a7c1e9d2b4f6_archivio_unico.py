"""Archivio unico dei soggetti: legami con le schede di SalesFlow e stato dell'allineamento.

Revision ID: a7c1e9d2b4f6
Revises: 31aaa495db1d
"""
from alembic import op
import sqlalchemy as sa

revision = "a7c1e9d2b4f6"
down_revision = "31aaa495db1d"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "subject_links",
        sa.Column("partner_id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id")),
        sa.Column("economic_subject_id", sa.Integer(), sa.ForeignKey("economic_subjects.id")),
        sa.Column("doubt_id", sa.Integer(), sa.ForeignKey("economic_subjects.id")),
        sa.Column("code", sa.String(60), nullable=False),
        sa.Column("name", sa.String(300), nullable=False),
    )
    op.create_index("ix_subject_links_company_id", "subject_links", ["company_id"])
    op.create_index("ix_subject_links_economic_subject_id", "subject_links", ["economic_subject_id"])
    op.create_table(
        "archive_state",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("version", sa.String(40)),
        sa.Column("checked_at", sa.DateTime()),
        sa.Column("error", sa.String(300)),
        sa.Column("auto_from", sa.Integer()),
    )


def downgrade():
    op.drop_table("archive_state")
    op.drop_table("subject_links")
