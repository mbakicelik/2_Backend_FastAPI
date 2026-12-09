"""MSSQL schema alignment: unique (BoxID, ProductID), NVARCHAR(MAX) DetailsJson

Revision ID: 0002_mssql_alignment
Revises: 0001_initial_schema
Create Date: 2026-12-08 00:00:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_mssql_alignment"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    inspector = sa.inspect(bind)

    existing_uqs = {uq.get("name") for uq in inspector.get_unique_constraints("BoxItems")}
    if "uq_boxitems_box_product" not in existing_uqs and "UQ_BoxItems_BoxProduct" not in existing_uqs:
        if dialect == "sqlite":
            with op.batch_alter_table("BoxItems") as batch_op:
                batch_op.create_unique_constraint("uq_boxitems_box_product", ["BoxID", "ProductID"])
        else:
            op.create_unique_constraint("uq_boxitems_box_product", "BoxItems", ["BoxID", "ProductID"])

    if dialect == "mssql":
        op.alter_column(
            "AuditLogs",
            "DetailsJson",
            existing_type=sa.Text(),
            type_=sa.Unicode(None),
            existing_nullable=True,
        )


def downgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    inspector = sa.inspect(bind)

    existing_uqs = {uq.get("name") for uq in inspector.get_unique_constraints("BoxItems")}
    if "uq_boxitems_box_product" in existing_uqs:
        if dialect == "sqlite":
            with op.batch_alter_table("BoxItems") as batch_op:
                batch_op.drop_constraint("uq_boxitems_box_product", type_="unique")
        else:
            op.drop_constraint("uq_boxitems_box_product", "BoxItems", type_="unique")
