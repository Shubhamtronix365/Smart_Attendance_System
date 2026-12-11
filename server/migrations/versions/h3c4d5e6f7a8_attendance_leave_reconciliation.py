"""attendance_leave_reconciliation

Revision ID: h3c4d5e6f7a8
Revises: g2b3c4d5e6f7
Create Date: 2026-12-11 21:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'h3c4d5e6f7a8'
down_revision: Union[str, None] = 'g2b3c4d5e6f7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            op.execute("ALTER TYPE leave_status ADD VALUE IF NOT EXISTS 'cancelled'")

        # Deduplicate any pre-existing (employee_id, date) rows before adding unique constraint.
        # Keep the highest-priority row: actual check-in > leave > latest attendance_id.
        op.execute("""
            DELETE FROM attendance a
            USING attendance b
            WHERE a.employee_id = b.employee_id
              AND a.date = b.date
              AND a.attendance_id <> b.attendance_id
              AND (
                (b.check_in IS NOT NULL AND a.check_in IS NULL)
                OR (
                  (b.check_in IS NOT NULL) = (a.check_in IS NOT NULL)
                  AND b.status = 'leave' AND a.status <> 'leave'
                )
                OR (
                  (b.check_in IS NOT NULL) = (a.check_in IS NOT NULL)
                  AND (b.status = 'leave') = (a.status = 'leave')
                  AND a.attendance_id < b.attendance_id
                )
              )
        """)

    op.create_unique_constraint(
        "uq_attendance_employee_date",
        "attendance",
        ["employee_id", "date"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_attendance_employee_date", "attendance", type_="unique")
