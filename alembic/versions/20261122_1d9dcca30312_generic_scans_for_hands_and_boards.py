"""generic scans for hands and boards

Revision ID: 1d9dcca30312
Revises: 4521567443b7
Create Date: 2026-11-22 19:23:00.524075

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '1d9dcca30312'
down_revision: Union[str, Sequence[str], None] = '4521567443b7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# (kind, table, old name, new name) renamed after the tables/columns are renamed.
_RENAMES = [
    ("index", None, "ix_board_scans_user_id", "ix_scans_user_id"),
    ("index", None, "ix_board_scan_photos_board_scan_id", "ix_scan_photos_scan_id"),
    ("index", None, "ix_llm_jobs_board_scan_id", "ix_llm_jobs_scan_id"),
    ("constraint", "scans", "pk_board_scans", "pk_scans"),
    ("constraint", "scans", "fk_board_scans_user_id_users", "fk_scans_user_id_users"),
    ("constraint", "scan_photos", "pk_board_scan_photos", "pk_scan_photos"),
    ("constraint", "scan_photos", "board_scan_photos_scan_position", "scan_photos_scan_position"),
    ("constraint", "scan_photos", "fk_board_scan_photos_board_scan_id_board_scans", "fk_scan_photos_scan_id_scans"),
    ("constraint", "llm_jobs", "fk_llm_jobs_board_scan_id_board_scans", "fk_llm_jobs_scan_id_scans"),
]


def _rename_objects(reverse: bool) -> None:
    for kind, table, old, new in _RENAMES:
        src, dst = (new, old) if reverse else (old, new)
        if kind == "index":
            op.execute(f"ALTER INDEX {src} RENAME TO {dst}")
        else:
            tbl = {"scans": "board_scans", "scan_photos": "board_scan_photos"}.get(table, table) if reverse else table
            op.execute(f"ALTER TABLE {tbl} RENAME CONSTRAINT {src} TO {dst}")


def upgrade() -> None:
    """Board scans become generic scans so hands get the same multi-photo + questions flow."""
    op.rename_table("board_scans", "scans")
    op.rename_table("board_scan_photos", "scan_photos")
    op.alter_column("scan_photos", "board_scan_id", new_column_name="scan_id")
    op.alter_column("llm_jobs", "board_scan_id", new_column_name="scan_id")
    _rename_objects(reverse=False)

    op.add_column("scans", sa.Column("kind", sa.String(length=16), nullable=False, server_default="board"))
    op.alter_column("scans", "kind", server_default=None)
    op.add_column(
        "scans",
        sa.Column("context", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
    )
    op.alter_column("scans", "team_names", nullable=True)
    op.alter_column("scan_photos", "taken_from_team", nullable=True)


def downgrade() -> None:
    op.execute("DELETE FROM scans WHERE kind <> 'board'")
    op.alter_column("scan_photos", "taken_from_team", nullable=False)
    op.alter_column("scans", "team_names", nullable=False)
    op.drop_column("scans", "context")
    op.drop_column("scans", "kind")

    op.rename_table("scans", "board_scans")
    op.rename_table("scan_photos", "board_scan_photos")
    op.alter_column("board_scan_photos", "scan_id", new_column_name="board_scan_id")
    op.alter_column("llm_jobs", "scan_id", new_column_name="board_scan_id")
    _rename_objects(reverse=True)
