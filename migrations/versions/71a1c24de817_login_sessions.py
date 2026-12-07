"""Rejestr aktywnych sesji współdzielony przez repliki aplikacji."""
import sqlalchemy as sa
from alembic import op

revision = "71a1c24de817"
down_revision = "b7d3e1a4c2f8"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "login_sessions",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("last_seen", sa.BigInteger(), nullable=False),
        sa.Column("expires_at", sa.BigInteger(), nullable=False),
    )
    for column in ("user_id", "last_seen", "expires_at"):
        op.create_index(f"ix_login_sessions_{column}", "login_sessions", [column])


def downgrade():
    op.drop_table("login_sessions")
