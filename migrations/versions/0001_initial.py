"""Initial schema: users, clothes, outfits, outfit_items, rate_limits.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-03
"""
import sqlalchemy as sa
from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("username", sa.String(100), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("session_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_users_username", "users", ["username"], unique=True)

    op.create_table(
        "clothes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("color", sa.String(50), nullable=True),
        sa.Column("size", sa.String(40), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("image_url", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "outfits",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("occasion", sa.String(120), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_outfits_user_id", "outfits", ["user_id"])

    op.create_table(
        "outfit_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("outfit_id", sa.Integer(), sa.ForeignKey("outfits.id", ondelete="CASCADE"), nullable=False),
        sa.Column("clothing_id", sa.Integer(), sa.ForeignKey("clothes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("placement", sa.String(50), nullable=True),
        sa.UniqueConstraint("outfit_id", "clothing_id", name="uq_outfit_items_outfit_clothing"),
    )
    op.create_index("ix_outfit_items_outfit_id", "outfit_items", ["outfit_id"])
    op.create_index("ix_outfit_items_clothing_id", "outfit_items", ["clothing_id"])

    op.create_table(
        "rate_limits",
        sa.Column("key", sa.String(200), primary_key=True),
        sa.Column("hits", sa.Integer(), nullable=False),
        sa.Column("window_started", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_rate_limits_window_started", "rate_limits", ["window_started"])


def downgrade() -> None:
    op.drop_table("rate_limits")
    op.drop_table("outfit_items")
    op.drop_table("outfits")
    op.drop_table("clothes")
    op.drop_index("ix_users_username", table_name="users")
    op.drop_table("users")
