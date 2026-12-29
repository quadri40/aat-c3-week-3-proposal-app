"""Supporting files, search and call notes

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

LIVE = "status IN ('QUEUED', 'RUNNING') AND "


def _live_index(kinds: str) -> None:
    op.drop_index("uq_jobs_live", table_name="jobs")
    op.create_index(
        "uq_jobs_live", "jobs", ["proposal_id", "kind"], unique=True, postgresql_where=sa.text(LIVE + kinds)
    )


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "source_files",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("proposal_id", sa.Uuid(), sa.ForeignKey("proposals.id", ondelete="CASCADE")),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("data", sa.LargeBinary()),
        sa.Column("state", sa.Text(), server_default="PROCESSING", nullable=False),
        sa.Column("embedding_model", sa.Text()),
        sa.Column("error_code", sa.Text()),
        sa.Column("note", sa.Text()),
        sa.Column("uploaded_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("proposal_id", "sha256", postgresql_nulls_not_distinct=True),
    )
    op.create_table(
        "file_passages",
        sa.Column(
            "file_id", sa.Uuid(), sa.ForeignKey("source_files.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("position", sa.Integer(), primary_key=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(1024)),
        sa.Column(
            "words",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('english'::regconfig, text)", persisted=True),
            nullable=False,
        ),
    )
    op.add_column("proposals", sa.Column("call_notes", sa.Text(), server_default="", nullable=False))
    op.add_column("proposals", sa.Column("extraction", postgresql.JSONB()))
    op.add_column(
        "proposal_contents",
        sa.Column("sources", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
    )
    op.alter_column("jobs", "proposal_id", nullable=True)
    _live_index("kind NOT IN ('notify', 'read_file')")
    op.execute(
        "INSERT INTO model_settings (task, provider, model, effort) "
        "SELECT 'extraction', provider, model, effort FROM model_settings WHERE task = 'generation'"
    )


def downgrade() -> None:
    op.execute("DELETE FROM model_settings WHERE task = 'extraction'")
    op.execute("DELETE FROM jobs WHERE kind IN ('read_file', 'extract') OR proposal_id IS NULL")
    _live_index("kind <> 'notify'")
    op.alter_column("jobs", "proposal_id", nullable=False)
    op.drop_column("proposal_contents", "sources")
    op.drop_column("proposals", "extraction")
    op.drop_column("proposals", "call_notes")
    op.drop_table("file_passages")
    op.drop_table("source_files")
    # The extension stays: something else may use it.
