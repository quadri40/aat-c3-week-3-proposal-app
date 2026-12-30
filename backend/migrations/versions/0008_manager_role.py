"""Managers, and role requests that a manager confirms

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_user_roles_role", "user_roles", type_="check")
    op.create_check_constraint(
        "ck_user_roles_role", "user_roles", "role IN ('SALESPERSON', 'APPROVER', 'MANAGER', 'ADMIN')"
    )
    op.create_table(
        "role_requests",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), server_default="PENDING", nullable=False),
        sa.Column("requested_by", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("decided_by", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("reason", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("role IN ('APPROVER', 'MANAGER')", name="ck_role_requests_role"),
        # Two people, whatever the code does.
        sa.CheckConstraint(
            "state <> 'CONFIRMED' OR (decided_by <> requested_by AND decided_by <> user_id)",
            name="ck_role_requests_two_people",
        ),
    )
    op.create_index(
        "uq_role_requests_pending",
        "role_requests",
        ["user_id", "role"],
        unique=True,
        postgresql_where=sa.text("state = 'PENDING'"),
    )


def downgrade() -> None:
    op.drop_table("role_requests")
    op.execute("DELETE FROM user_roles WHERE role = 'MANAGER'")
    op.drop_constraint("ck_user_roles_role", "user_roles", type_="check")
    op.create_check_constraint(
        "ck_user_roles_role", "user_roles", "role IN ('SALESPERSON', 'APPROVER', 'ADMIN')"
    )
