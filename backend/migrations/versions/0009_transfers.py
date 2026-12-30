"""A record of proposals moved from one salesperson to another

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "proposal_transfers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("family_id", sa.Uuid(), sa.ForeignKey("proposals.id", ondelete="CASCADE"), nullable=False),
        sa.Column("from_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("to_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("moved_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("from_id <> to_id", name="ck_proposal_transfers_two_people"),
    )
    op.create_index("ix_proposal_transfers_family_id", "proposal_transfers", ["family_id"])


def downgrade() -> None:
    op.drop_table("proposal_transfers")
