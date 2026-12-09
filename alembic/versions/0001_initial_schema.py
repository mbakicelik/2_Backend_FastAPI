"""Initial schema: Products, BoxTypes, Boxes, BoxItems, BoxPlacements, AuditLogs

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-11-24 00:00:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "Products",
        sa.Column("ProductID", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("ProductCode", sa.Unicode(50), nullable=False, unique=True),
        sa.Column("ProductName", sa.Unicode(150), nullable=False),
        sa.Column("EAN13", sa.String(13), nullable=False, unique=True),
        sa.Column("Width", sa.Numeric(10, 2), nullable=False),
        sa.Column("Height", sa.Numeric(10, 2), nullable=False),
        sa.Column("Length", sa.Numeric(10, 2), nullable=False),
        sa.Column("Volume", sa.Numeric(12, 2), nullable=False),
        sa.Column("Weight", sa.Numeric(10, 2), nullable=True),
        sa.Column("IsActive", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("CreatedAt", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("Width > 0 AND Height > 0 AND Length > 0 AND Volume > 0", name="ck_products_positive_dims"),
        sa.CheckConstraint("Weight IS NULL OR Weight >= 0", name="ck_products_nonneg_weight"),
    )
    op.create_index("ix_Products_EAN13", "Products", ["EAN13"], unique=True)

    op.create_table(
        "BoxTypes",
        sa.Column("BoxTypeID", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("TypeCode", sa.Unicode(50), nullable=False, unique=True),
        sa.Column("TypeName", sa.Unicode(100), nullable=False),
        sa.Column("Width", sa.Numeric(10, 2), nullable=False),
        sa.Column("Height", sa.Numeric(10, 2), nullable=False),
        sa.Column("Length", sa.Numeric(10, 2), nullable=False),
        sa.Column("MaxVolume", sa.Numeric(12, 2), nullable=False),
        sa.Column("MaxWeightCapacity", sa.Numeric(10, 2), nullable=True),
        sa.Column("IsActive", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("CreatedAt", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("Width > 0 AND Height > 0 AND Length > 0 AND MaxVolume > 0", name="ck_boxtypes_positive_dims"),
        sa.CheckConstraint("MaxWeightCapacity IS NULL OR MaxWeightCapacity > 0", name="ck_boxtypes_positive_weight"),
    )

    op.create_table(
        "Boxes",
        sa.Column("BoxID", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("BoxQRCode", sa.String(60), nullable=False, unique=True),
        sa.Column("BoxTypeID", sa.Integer(), sa.ForeignKey("BoxTypes.BoxTypeID"), nullable=False),
        sa.Column("CurrentVolumeUsed", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("CurrentWeight", sa.Numeric(10, 2), nullable=False, server_default="0.00"),
        sa.Column("Status", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("Version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("CreatedAt", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("CurrentVolumeUsed >= 0 AND CurrentWeight >= 0", name="ck_boxes_nonneg_occupancy"),
        sa.CheckConstraint("Status IN (0, 1, 2)", name="ck_boxes_status_enum"),
    )
    op.create_index("ix_Boxes_BoxQRCode", "Boxes", ["BoxQRCode"], unique=True)

    op.create_table(
        "BoxItems",
        sa.Column("BoxItemID", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True, autoincrement=True),
        sa.Column("BoxID", sa.Integer(), sa.ForeignKey("Boxes.BoxID"), nullable=False),
        sa.Column("ProductID", sa.Integer(), sa.ForeignKey("Products.ProductID"), nullable=False),
        sa.Column("Quantity", sa.Integer(), nullable=False),
        sa.Column("AddedAt", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("Quantity > 0", name="ck_boxitems_positive_qty"),
    )
    op.create_index("ix_BoxItems_BoxID", "BoxItems", ["BoxID"])
    op.create_index("ix_BoxItems_ProductID", "BoxItems", ["ProductID"])

    op.create_table(
        "BoxPlacements",
        sa.Column("PlacementID", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("BoxID", sa.Integer(), sa.ForeignKey("Boxes.BoxID"), nullable=False),
        sa.Column("ProductID", sa.Integer(), sa.ForeignKey("Products.ProductID"), nullable=False),
        sa.Column("X", sa.Numeric(10, 2), nullable=False),
        sa.Column("Y", sa.Numeric(10, 2), nullable=False),
        sa.Column("Z", sa.Numeric(10, 2), nullable=False),
        sa.Column("W", sa.Numeric(10, 2), nullable=False),
        sa.Column("L", sa.Numeric(10, 2), nullable=False),
        sa.Column("H", sa.Numeric(10, 2), nullable=False),
    )
    op.create_index("ix_BoxPlacements_BoxID", "BoxPlacements", ["BoxID"])

    op.create_table(
        "AuditLogs",
        sa.Column("AuditID", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True, autoincrement=True),
        sa.Column("EntityType", sa.String(50), nullable=False),
        sa.Column("EntityKey", sa.String(100), nullable=False),
        sa.Column("Action", sa.String(50), nullable=False),
        sa.Column("DetailsJson", sa.Text().with_variant(sa.Unicode(None), "mssql"), nullable=True),
        sa.Column("CreatedAt", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_AuditLogs_Entity", "AuditLogs", ["EntityType", "EntityKey"])


def downgrade() -> None:
    op.drop_table("AuditLogs")
    op.drop_table("BoxPlacements")
    op.drop_table("BoxItems")
    op.drop_table("Boxes")
    op.drop_table("BoxTypes")
    op.drop_table("Products")
