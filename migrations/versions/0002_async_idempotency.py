"""text_hash для идемпотентности (статус pending используется асинхронной обработкой)

Revision ID: 0002
Revises: 0001
"""
import hashlib

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Добавляем колонку nullable, заполняем существующие строки, затем делаем NOT NULL + UNIQUE.
    op.add_column("leads", sa.Column("text_hash", sa.String(64), nullable=True))
    conn = op.get_bind()
    for row_id, text in conn.execute(sa.text("SELECT id, raw_text FROM leads")).fetchall():
        # Старые строки могли дублироваться по тексту: суффикс id сохраняет уникальность.
        h = hashlib.sha256(f"legacy:{row_id}:{text}".encode()).hexdigest()
        conn.execute(sa.text("UPDATE leads SET text_hash = :h WHERE id = :i"), {"h": h, "i": row_id})
    with op.batch_alter_table("leads") as batch:
        batch.alter_column("text_hash", existing_type=sa.String(64), nullable=False)
        batch.create_index("ix_leads_text_hash", ["text_hash"], unique=True)


def downgrade() -> None:
    with op.batch_alter_table("leads") as batch:
        batch.drop_index("ix_leads_text_hash")
        batch.drop_column("text_hash")
