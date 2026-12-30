"""The business address clients write to, locked with each submission

Until now replies went to the owner's account email. Sends that already started keep the address they
used, because a retry must be the same email. Everything else stays empty, and can't be sent until it is
submitted again with the business address.

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("submissions", sa.Column("contact_email", sa.Text()))
    op.execute(
        """
        UPDATE submissions s SET contact_email = u.email
        FROM proposals p JOIN users u ON u.id = p.owner_id
        WHERE p.id = s.proposal_id
          AND p.status IN ('DELIVERING', 'DELIVERY_UNCERTAIN', 'SENT')
          AND EXISTS (SELECT 1 FROM deliveries d WHERE d.submission_id = s.id)
        """
    )


def downgrade() -> None:
    op.drop_column("submissions", "contact_email")
