import sqlalchemy as sa
from alembic import command
from alembic.config import Config

from app.db import ROOT, Base, run_migrations


def _cfg(url):
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.attributes["url"] = url
    return cfg


def test_migrations_match_models(tmp_path):
    url = f"sqlite:///{tmp_path}/m.db"
    run_migrations(url)
    insp = sa.inspect(sa.create_engine(url))
    cols = {c["name"] for c in insp.get_columns("leads")}
    assert cols == set(Base.metadata.tables["leads"].columns.keys())
    assert any(ix["unique"] and ix["column_names"] == ["text_hash"] for ix in insp.get_indexes("leads"))


def test_upgrade_is_idempotent_and_downgradable(tmp_path):
    url = f"sqlite:///{tmp_path}/m.db"
    run_migrations(url)
    run_migrations(url)
    command.downgrade(_cfg(url), "0001")
    cols = {c["name"] for c in sa.inspect(sa.create_engine(url)).get_columns("leads")}
    assert "text_hash" not in cols


def test_migration_0002_backfills_existing_rows(tmp_path):
    url = f"sqlite:///{tmp_path}/m.db"
    command.upgrade(_cfg(url), "0001")
    eng = sa.create_engine(url)
    with eng.begin() as conn:
        for _ in range(2):  # одинаковый текст в старых данных не ломает UNIQUE
            conn.execute(sa.text(
                "INSERT INTO leads (created_at, source, raw_text, status, category, need, score, score_reasons,"
                " needs_review, injection_suspected, draft_reply, provider) VALUES"
                " ('2026-01-01', 'api', 'same', 'new', 'other', '', 0, '[]', 0, 0, '', 'mock')"))
    command.upgrade(_cfg(url), "head")
    with eng.connect() as conn:
        hashes = conn.execute(sa.text("SELECT text_hash FROM leads")).scalars().all()
    assert len(set(hashes)) == 2
