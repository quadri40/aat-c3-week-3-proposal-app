"""Offer end dates, confirmed sections and outcomes

Prices and milestones live in proposals.intake, which is JSON, so they need no change here.
Older proposals keep their typed price and timeline, now shown as notes.

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "proposals",
        sa.Column("checks", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
    )
    op.add_column("proposals", sa.Column("outcome", sa.Text()))
    op.add_column("proposals", sa.Column("outcome_reason", sa.Text()))
    op.add_column("proposals", sa.Column("outcome_at", sa.DateTime(timezone=True)))
    op.create_check_constraint(
        "ck_proposals_outcome",
        "proposals",
        "outcome IS NULL OR (status = 'SENT' AND outcome IN ('WON', 'LOST', 'NO_DECISION'))",
    )
    op.add_column("submissions", sa.Column("valid_until", sa.Date()))


def downgrade() -> None:
    op.drop_column("submissions", "valid_until")
    op.drop_constraint("ck_proposals_outcome", "proposals", type_="check")
    for column in ("outcome_at", "outcome_reason", "outcome", "checks"):
        op.drop_column("proposals", column)
