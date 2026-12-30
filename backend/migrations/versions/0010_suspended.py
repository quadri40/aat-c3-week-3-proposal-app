"""Tell a suspended account from one that was turned off for good

Revision ID: 0010
Revises: 0009
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users", sa.Column("is_suspended", sa.Boolean(), server_default=sa.text("false"), nullable=False)
    )
    # Accounts could be turned off with work left over. These only count as suspended until it is dealt with.
    op.execute(
        """
        UPDATE users SET is_suspended = true
        WHERE NOT is_active AND EXISTS (
            SELECT FROM proposals p WHERE p.owner_id = users.id AND (
                p.status <> 'SENT' OR EXISTS (
                    SELECT FROM deliveries d WHERE d.proposal_id = p.id AND d.state <> 'FAILED'
                    AND d.link_revoked_at IS NULL AND d.link_expires_at > now()
                )
            )
        )
        """
    )


def downgrade() -> None:
    op.drop_column("users", "is_suspended")
