"""Backup models and provider health

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("model_settings", sa.Column("fallback_model", sa.Text()))
    op.add_column("model_settings", sa.Column("fallback_effort", sa.Text()))
    op.execute(
        "UPDATE model_settings SET fallback_model = 'gpt-6.2-sol', fallback_effort = 'medium' "
        "WHERE provider = 'anthropic'"
    )
    op.create_table(
        "provider_health",
        sa.Column("provider", sa.Text(), primary_key=True),
        sa.Column("failures", sa.Integer(), nullable=False),
        sa.Column("paused_until", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.Text(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("provider_health")
    op.drop_column("model_settings", "fallback_effort")
    op.drop_column("model_settings", "fallback_model")
