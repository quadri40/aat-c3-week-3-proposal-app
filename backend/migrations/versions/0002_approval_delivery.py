"""approval, delivery and section edits

Revision ID: 0002
Revises: 0001
"""

import hashlib
import json

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

UTC_NOW = sa.text("now()")
WHEN = sa.DateTime(timezone=True)
AI_INPUTS = (
    "client_needs_summary",
    "project_scope",
    "goals_and_objectives",
    "recommended_services",
    "client_name",
    "company_name",
    "salesperson_name",
)


def _hash(value) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def upgrade() -> None:
    op.add_column("proposals", sa.Column("revision_of", sa.Uuid(), nullable=True))
    op.add_column(
        "proposals", sa.Column("revision", sa.Integer(), server_default=sa.text("1"), nullable=False)
    )
    op.create_foreign_key(
        "proposals_revision_of_fkey", "proposals", "proposals", ["revision_of"], ["id"], ondelete="SET NULL"
    )
    op.create_index("ix_proposals_status_updated", "proposals", ["status", "updated_at"])
    op.create_index("ix_proposals_revision_of", "proposals", ["revision_of"])

    op.alter_column("proposal_contents", "intake_hash", new_column_name="source_hash")
    op.add_column(
        "proposal_contents", sa.Column("change", sa.Text(), server_default="generated", nullable=False)
    )
    # The fingerprint now covers only what the AI reads. Drafts that matched before must still match.
    connection = op.get_bind()
    rows = connection.execute(
        sa.text(
            "SELECT c.id, c.source_hash, p.intake FROM proposal_contents c JOIN proposals p ON p.id = c.proposal_id"
        )
    ).all()
    for content_id, old, intake in rows:
        if old == _hash(intake):
            connection.execute(
                sa.text("UPDATE proposal_contents SET source_hash = :new WHERE id = :id"),
                {"new": _hash({field: intake.get(field, "") for field in AI_INPUTS}), "id": content_id},
            )

    op.add_column(
        "jobs",
        sa.Column("payload", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
    )
    op.drop_index("uq_jobs_live", table_name="jobs")
    op.create_index(
        "uq_jobs_live",
        "jobs",
        ["proposal_id", "kind"],
        unique=True,
        postgresql_where=sa.text("status IN ('QUEUED', 'RUNNING') AND kind <> 'notify'"),
    )

    op.create_table(
        "submissions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "proposal_id", sa.Uuid(), sa.ForeignKey("proposals.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("state", sa.Text(), server_default="PENDING", nullable=False),
        sa.Column(
            "content_id", sa.Uuid(), sa.ForeignKey("proposal_contents.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("document_date", sa.Date(), nullable=False),
        sa.Column("document_hash", sa.Text(), nullable=False),
        sa.Column("template_version", sa.Text(), nullable=False),
        sa.Column("recipient_email", sa.Text(), nullable=False),
        sa.Column("recipient_name", sa.Text(), nullable=False),
        sa.Column("company_name", sa.Text(), nullable=False),
        sa.Column("salesperson_name", sa.Text(), nullable=False),
        sa.Column("submitted_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("decided_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("decided_at", WHEN, nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("created_at", WHEN, server_default=UTC_NOW, nullable=False),
        sa.CheckConstraint(
            "state IN ('PENDING', 'APPROVED', 'REJECTED', 'WITHDRAWN', 'CANCELLED')",
            name="ck_submissions_state",
        ),
        # Whatever the application does, nobody signs off their own work.
        sa.CheckConstraint("decided_by <> submitted_by", name="ck_submissions_no_self_approval"),
    )
    op.create_index("ix_submissions_proposal_created", "submissions", ["proposal_id", "created_at"])
    op.create_index(
        "uq_submissions_pending",
        "submissions",
        ["proposal_id"],
        unique=True,
        postgresql_where=sa.text("state = 'PENDING'"),
    )
    op.create_table(
        "deliveries",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "proposal_id", sa.Uuid(), sa.ForeignKey("proposals.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "submission_id", sa.Uuid(), sa.ForeignKey("submissions.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("state", sa.Text(), server_default="SENDING", nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("provider_email_id", sa.Text(), nullable=True),
        sa.Column("maybe_sent", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("first_attempt_at", WHEN, nullable=True),
        sa.Column("accepted_at", WHEN, nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("last_event", sa.Text(), nullable=True),
        sa.Column("last_event_at", WHEN, nullable=True),
        sa.Column("link_expires_at", WHEN, nullable=False),
        sa.Column("link_revoked_at", WHEN, nullable=True),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", WHEN, server_default=UTC_NOW, nullable=False),
        sa.UniqueConstraint("submission_id", "number"),
        sa.CheckConstraint(
            "state IN ('SENDING', 'ACCEPTED', 'FAILED', 'UNCERTAIN')", name="ck_deliveries_state"
        ),
    )
    op.create_index(op.f("ix_deliveries_proposal_id"), "deliveries", ["proposal_id"])
    op.create_index(op.f("ix_deliveries_provider_email_id"), "deliveries", ["provider_email_id"])
    op.create_table(
        "link_accesses",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "delivery_id", sa.Uuid(), sa.ForeignKey("deliveries.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("at", WHEN, server_default=UTC_NOW, nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("browser", sa.Text(), nullable=False),
        sa.Column("ip", sa.Text(), nullable=False),
    )
    op.create_index("ix_link_accesses_delivery_at", "link_accesses", ["delivery_id", "at"])
    op.create_index(op.f("ix_link_accesses_at"), "link_accesses", ["at"])
    op.create_table(
        "webhook_events",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("at", WHEN, server_default=UTC_NOW, nullable=False),
    )
    op.execute(
        "INSERT INTO model_settings (task, provider, model, effort) "
        "SELECT 'regeneration', provider, model, effort FROM model_settings WHERE task = 'generation'"
    )


def downgrade() -> None:
    op.execute("DELETE FROM model_settings WHERE task = 'regeneration'")
    for table in ("webhook_events", "link_accesses", "deliveries", "submissions"):
        op.drop_table(table)
    op.execute("DELETE FROM jobs WHERE kind NOT IN ('generate')")
    op.drop_index("uq_jobs_live", table_name="jobs")
    op.create_index(
        "uq_jobs_live",
        "jobs",
        ["proposal_id", "kind"],
        unique=True,
        postgresql_where=sa.text("status IN ('QUEUED', 'RUNNING')"),
    )
    op.drop_column("jobs", "payload")
    op.drop_column("proposal_contents", "change")
    op.alter_column("proposal_contents", "source_hash", new_column_name="intake_hash")
    op.drop_index("ix_proposals_revision_of", table_name="proposals")
    op.drop_index("ix_proposals_status_updated", table_name="proposals")
    op.drop_constraint("proposals_revision_of_fkey", "proposals")
    op.drop_column("proposals", "revision")
    op.drop_column("proposals", "revision_of")
