"""leads table

Revision ID: 0001
Revises:
"""
import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "leads",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.String(50), nullable=False),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("category", sa.String(30), nullable=False),
        sa.Column("name", sa.String(200)),
        sa.Column("contact", sa.String(200)),
        sa.Column("budget_amount", sa.Float()),
        sa.Column("budget_currency", sa.String(10)),
        sa.Column("deadline", sa.String(200)),
        sa.Column("need", sa.Text(), nullable=False),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("score_reasons", sa.JSON(), nullable=False),
        sa.Column("needs_review", sa.Boolean(), nullable=False),
        sa.Column("review_reason", sa.String(300)),
        sa.Column("injection_suspected", sa.Boolean(), nullable=False),
        sa.Column("draft_reply", sa.Text(), nullable=False),
        sa.Column("provider", sa.String(30), nullable=False),
    )
    op.create_index("ix_leads_status", "leads", ["status"])
    op.create_index("ix_leads_score", "leads", ["score"])


def downgrade() -> None:
    op.drop_index("ix_leads_score", "leads")
    op.drop_index("ix_leads_status", "leads")
    op.drop_table("leads")
