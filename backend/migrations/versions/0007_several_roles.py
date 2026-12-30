"""Several roles per person

Everyone keeps the role they have. users.role is no longer used, and stays only until a later release, so
the version still running during this deployment keeps working.

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_roles",
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("role", sa.Text(), primary_key=True),
        sa.CheckConstraint("role IN ('SALESPERSON', 'APPROVER', 'ADMIN')", name="ck_user_roles_role"),
    )
    op.execute("INSERT INTO user_roles (user_id, role) SELECT id, role FROM users")
    op.alter_column("users", "role", nullable=True)


def downgrade() -> None:
    # Only one role fits in the old column. Keep the one the person's work hangs on.
    op.execute(
        """
        UPDATE users u SET role = (
            SELECT r.role FROM user_roles r WHERE r.user_id = u.id
            ORDER BY array_position(ARRAY['SALESPERSON', 'APPROVER', 'ADMIN'], r.role) LIMIT 1
        )
        """
    )
    op.alter_column("users", "role", nullable=False)
    op.drop_table("user_roles")
