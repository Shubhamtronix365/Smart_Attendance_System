import calendar
import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional, Set, Tuple
from sqlalchemy import select, and_, delete
from sqlalchemy.ext.asyncio import AsyncSession

from server.models import (
    Attendance,
    AttendanceStatus,
    Employee,
    Holiday,
    Leave,
    LeaveStatus,
    LeaveType,
    Payroll,
)
from server.utils.time_utils import get_current_local_date
from server.utils.logger import log_info, log_warning

CASUAL_LEAVE_QUOTA = 12
SICK_LEAVE_QUOTA = 10
PAID_LEAVE_QUOTA = 15


async def get_holiday_dates_for_range(
    db: AsyncSession,
    start_date: date,
    end_date: date,
) -> Set[date]:
    """Returns all company holiday dates within [start_date, end_date]."""
    stmt = select(Holiday.date).where(
        and_(
            Holiday.date >= start_date,
            Holiday.date <= end_date,
        )
    )
    res = await db.execute(stmt)
    return set(r[0] for r in res.all())


def is_non_working_date(d: date, holiday_dates: Set[date]) -> bool:
    """Returns True if date is a Sunday (weekly off) or a configured company holiday."""
    return d.weekday() == 6 or d in holiday_dates


def has_valid_attendance(att: Optional[Attendance]) -> bool:
    """
    Returns True if the attendance record represents actual physical/logged attendance
    (a recorded check-in, positive working hours, or an explicit attended status such as
    PRESENT, LATE, HALF_DAY, or WFH).
    """
    if att is None:
        return False
    if att.check_in is not None:
        return True
    if att.working_hours is not None and Decimal(str(att.working_hours)) > Decimal("0.00"):
        return True
    if att.status in (
        AttendanceStatus.PRESENT,
        AttendanceStatus.LATE,
        AttendanceStatus.HALF_DAY,
        AttendanceStatus.WFH,
    ):
        return True
    return False


def resolve_effective_attendance_status(
    att: Optional[Attendance],
    *,
    is_approved_leave: bool = False,
    is_waived_late: bool = False,
    holiday_dates: Optional[Set[date]] = None,
) -> AttendanceStatus:
    """
    Centralized authoritative classification for a single (employee, date) attendance record.
    - Valid attendance (check_in or working_hours > 0) ALWAYS takes precedence over full-day LEAVE.
    - HALF_DAY attendance is preserved.
    - Approved leave applies only when there is no valid attendance.
    """
    if has_valid_attendance(att):
        if att.status == AttendanceStatus.HALF_DAY:
            return AttendanceStatus.HALF_DAY
        if att.status in (
            AttendanceStatus.PRESENT,
            AttendanceStatus.LATE,
            AttendanceStatus.WFH,
            AttendanceStatus.WEEKLY_OFF,
            AttendanceStatus.HOLIDAY,
        ):
            if att.status == AttendanceStatus.LATE and is_waived_late:
                return AttendanceStatus.PRESENT
            return att.status

        # Misclassified LEAVE / ABSENT with actual check-in / working hours
        if att.date.weekday() == 6:
            return AttendanceStatus.WEEKLY_OFF
        if holiday_dates and att.date in holiday_dates:
            return AttendanceStatus.HOLIDAY

        from server.services.attendance_service import calculate_late_minutes
        late_mins = att.late_minutes or 0
        if late_mins == 0 and att.check_in is not None:
            late_mins = calculate_late_minutes(att.check_in.time(), att.date)
        if late_mins > 0 and not is_waived_late:
            return AttendanceStatus.LATE
        return AttendanceStatus.PRESENT

    if att is not None:
        if att.date.weekday() == 6:
            return AttendanceStatus.WEEKLY_OFF
        if holiday_dates and att.date in holiday_dates:
            return AttendanceStatus.HOLIDAY
        if is_approved_leave:
            return AttendanceStatus.LEAVE
        return att.status

    return AttendanceStatus.LEAVE if is_approved_leave else AttendanceStatus.ABSENT


def _pick_authoritative_attendance(existing: Attendance, candidate: Attendance) -> Attendance:
    """
    Resolves rare duplicate attendance rows for the same (employee_id, date).
    Priority: actual check-in > LEAVE > latest attendance_id.
    """
    existing_has_in = existing.check_in is not None
    candidate_has_in = candidate.check_in is not None
    if candidate_has_in != existing_has_in:
        return candidate if candidate_has_in else existing
    if (candidate.status == AttendanceStatus.LEAVE) != (existing.status == AttendanceStatus.LEAVE):
        return candidate if candidate.status == AttendanceStatus.LEAVE else existing
    return candidate if (candidate.attendance_id or 0) > (existing.attendance_id or 0) else existing


async def reconcile_employee_period(
    employee: Employee,
    start_date: date,
    end_date: date,
    db: AsyncSession,
    *,
    as_of_date: Optional[date] = None,
    count_future_unmarked_as_absent: bool = True,
) -> Dict[str, Any]:
    """
    Centralized single-source-of-truth Attendance & Leave reconciliation for an employee
    over [start_date, end_date].

    Core invariants:
    - Every employee has at most ONE effective attendance classification per working date.
    - Absence and approved leave are never double-counted for the same date.
    - Sundays and configured company holidays are excluded from absence & leave deductions.
    - Half-day attendance counts as 0.5 present and 0.5 absent.
    - Pending and rejected leaves do not count as approved leave and do not alter absence.
    """
    if start_date > end_date:
        return {
            "total_days": 0,
            "week_offs": 0,
            "holidays_count": 0,
            "sundays_and_holidays": 0,
            "scheduled_working_days": 0,
            "applicable_working_days": 0,
            "present_days": 0.0,
            "present_days_full": 0,
            "on_time_days": 0,
            "late_days": 0,
            "half_day_days": 0,
            "absent_days": 0.0,
            "approved_leave_days": 0,
            "approved_paid_leave_days": 0,
            "approved_unpaid_leave_days": 0,
            "leave_days": 0,
            "pending_leave_days": 0,
            "rejected_leave_days": 0,
            "overtime_hours": 0.0,
            "standard_records": [],
            "sunday_records": [],
        }

    holiday_dates = await get_holiday_dates_for_range(db, start_date, end_date)

    # Fetch attendance records in range
    att_stmt = (
        select(Attendance)
        .where(
            and_(
                Attendance.employee_id == employee.employee_id,
                Attendance.date >= start_date,
                Attendance.date <= end_date,
            )
        )
        .order_by(Attendance.date.asc(), Attendance.attendance_id.asc())
    )
    att_res = await db.execute(att_stmt)
    all_records = att_res.scalars().all()

    att_by_date: Dict[date, Attendance] = {}
    for rec in all_records:
        if rec.date in att_by_date:
            att_by_date[rec.date] = _pick_authoritative_attendance(att_by_date[rec.date], rec)
        else:
            att_by_date[rec.date] = rec

    # Fetch all leaves overlapping [start_date, end_date]
    leave_stmt = select(Leave).where(
        and_(
            Leave.employee_id == employee.employee_id,
            Leave.start_date <= end_date,
            Leave.end_date >= start_date,
            Leave.approval_status.in_([
                LeaveStatus.APPROVED,
                LeaveStatus.PENDING,
                LeaveStatus.REJECTED,
            ]),
        )
    )
    leave_res = await db.execute(leave_stmt)
    leaves = leave_res.scalars().all()

    approved_leave_dates: Set[date] = set()
    approved_paid_leave_dates: Set[date] = set()
    approved_unpaid_leave_dates: Set[date] = set()
    pending_leave_dates: Set[date] = set()
    rejected_leave_dates: Set[date] = set()

    for lv in leaves:
        d_cur = max(start_date, lv.start_date)
        d_end = min(end_date, lv.end_date)
        while d_cur <= d_end:
            if not is_non_working_date(d_cur, holiday_dates):
                if lv.approval_status == LeaveStatus.APPROVED:
                    approved_leave_dates.add(d_cur)
                    if lv.leave_type == LeaveType.UNPAID:
                        approved_unpaid_leave_dates.add(d_cur)
                    else:
                        approved_paid_leave_dates.add(d_cur)
                elif lv.approval_status == LeaveStatus.PENDING:
                    pending_leave_dates.add(d_cur)
                elif lv.approval_status == LeaveStatus.REJECTED:
                    rejected_leave_dates.add(d_cur)
            d_cur += timedelta(days=1)

    total_days = (end_date - start_date).days + 1
    week_offs = 0
    holidays_count = 0
    scheduled_working_days = 0
    applicable_working_days = 0

    present_days = 0.0
    present_days_full = 0
    on_time_days = 0
    late_days = 0
    half_day_days = 0
    absent_days = 0.0
    approved_leave_days = 0
    approved_paid_leave_days = 0
    approved_unpaid_leave_days = 0

    standard_records: List[Attendance] = []
    sunday_records: List[Attendance] = []
    overtime_hours = 0.0

    joining_date = getattr(employee, "joining_date", None)
    cur = start_date
    while cur <= end_date:
        att = att_by_date.get(cur)
        if att is not None:
            overtime_hours += float(att.overtime_hours or 0)

        if cur.weekday() == 6:
            week_offs += 1
            if att is not None:
                sunday_records.append(att)
            cur += timedelta(days=1)
            continue

        if cur in holiday_dates:
            holidays_count += 1
            cur += timedelta(days=1)
            continue

        # Working day
        if att is not None:
            standard_records.append(att)

        if joining_date and cur < joining_date:
            cur += timedelta(days=1)
            continue

        scheduled_working_days += 1

        is_future_unmarked = (
            as_of_date is not None
            and cur > as_of_date
            and not count_future_unmarked_as_absent
        )
        if is_future_unmarked:
            # Future working day: only count if explicitly covered by approved leave or valid attendance
            if has_valid_attendance(att):
                eff_status = resolve_effective_attendance_status(
                    att, is_approved_leave=(cur in approved_leave_dates), holiday_dates=holiday_dates
                )
                if eff_status == AttendanceStatus.HALF_DAY:
                    applicable_working_days += 1
                    half_day_days += 1
                    present_days += 0.5
                    absent_days += 0.5
                elif eff_status in (AttendanceStatus.PRESENT, AttendanceStatus.LATE, AttendanceStatus.WFH):
                    applicable_working_days += 1
                    present_days += 1.0
                    present_days_full += 1
                    if eff_status == AttendanceStatus.LATE:
                        late_days += 1
                    else:
                        on_time_days += 1
            elif cur in approved_leave_dates:
                applicable_working_days += 1
                approved_leave_days += 1
                if cur in approved_paid_leave_dates:
                    approved_paid_leave_days += 1
                else:
                    approved_unpaid_leave_days += 1
            cur += timedelta(days=1)
            continue

        applicable_working_days += 1

        # Single effective classification per working date:
        # Valid attendance ALWAYS takes precedence over full-day leave.
        if has_valid_attendance(att):
            eff_status = resolve_effective_attendance_status(
                att, is_approved_leave=(cur in approved_leave_dates), holiday_dates=holiday_dates
            )
            if eff_status == AttendanceStatus.HALF_DAY:
                half_day_days += 1
                present_days += 0.5
                absent_days += 0.5
            else:
                present_days += 1.0
                present_days_full += 1
                if eff_status == AttendanceStatus.LATE:
                    late_days += 1
                else:
                    on_time_days += 1
        elif cur in approved_leave_dates or (att is not None and att.status == AttendanceStatus.LEAVE and cur in approved_leave_dates):
            approved_leave_days += 1
            if cur in approved_paid_leave_dates:
                approved_paid_leave_days += 1
            else:
                approved_unpaid_leave_days += 1
        else:
            absent_days += 1.0

        cur += timedelta(days=1)

    # Pending and rejected leave counts (informational, non-overlapping with approved)
    effective_pending = pending_leave_dates - approved_leave_dates
    effective_rejected = rejected_leave_dates - approved_leave_dates - effective_pending

    return {
        "total_days": total_days,
        "week_offs": week_offs,
        "holidays_count": holidays_count,
        "sundays_and_holidays": week_offs + holidays_count,
        "scheduled_working_days": scheduled_working_days,
        "applicable_working_days": applicable_working_days,
        "present_days": round(present_days, 2),
        "present_days_full": present_days_full,
        "on_time_days": on_time_days,
        "late_days": late_days,
        "half_day_days": half_day_days,
        "absent_days": round(absent_days, 2),
        "approved_leave_days": approved_leave_days,
        "approved_paid_leave_days": approved_paid_leave_days,
        "approved_unpaid_leave_days": approved_unpaid_leave_days,
        "leave_days": approved_leave_days,
        "pending_leave_days": len(effective_pending),
        "rejected_leave_days": len(effective_rejected),
        "overtime_hours": round(overtime_hours, 2),
        "standard_records": standard_records,
        "sunday_records": sunday_records,
    }


async def calculate_leave_balance_for_employee(
    employee_id: int,
    year: int,
    db: AsyncSession,
) -> Dict[str, int]:
    """
    Centralized leave balance calculation for an employee in a calendar year.
    Counts unique working dates covered by APPROVED leaves (excluding Sundays & holidays).
    Pending, rejected, and cancelled leaves never consume balance.
    """
    year_start = date(year, 1, 1)
    year_end = date(year, 12, 31)

    stmt = select(Leave).where(
        and_(
            Leave.employee_id == employee_id,
            Leave.approval_status == LeaveStatus.APPROVED,
            Leave.start_date <= year_end,
            Leave.end_date >= year_start,
        )
    )
    res = await db.execute(stmt)
    leaves = res.scalars().all()

    holiday_dates = await get_holiday_dates_for_range(db, year_start, year_end)

    # Dates where employee actually attended work do not consume full-day leave balance
    att_stmt = select(Attendance).where(
        and_(
            Attendance.employee_id == employee_id,
            Attendance.date >= year_start,
            Attendance.date <= year_end,
        )
    )
    att_res = await db.execute(att_stmt)
    attended_dates: Set[date] = {
        a.date for a in att_res.scalars().all() if has_valid_attendance(a)
    }

    used_dates_by_type: Dict[LeaveType, Set[date]] = {
        LeaveType.CASUAL: set(),
        LeaveType.SICK: set(),
        LeaveType.PAID: set(),
        LeaveType.UNPAID: set(),
    }

    for lv in leaves:
        d_cur = max(year_start, lv.start_date)
        d_end = min(year_end, lv.end_date)
        while d_cur <= d_end:
            if not is_non_working_date(d_cur, holiday_dates) and d_cur not in attended_dates:
                used_dates_by_type.setdefault(lv.leave_type, set()).add(d_cur)
            d_cur += timedelta(days=1)

    used_casual = len(used_dates_by_type[LeaveType.CASUAL])
    used_sick = len(used_dates_by_type[LeaveType.SICK])
    used_paid = len(used_dates_by_type[LeaveType.PAID])
    used_unpaid = len(used_dates_by_type[LeaveType.UNPAID])

    balance_casual = max(CASUAL_LEAVE_QUOTA - used_casual, 0)
    balance_sick = max(SICK_LEAVE_QUOTA - used_sick, 0)
    balance_paid = max(PAID_LEAVE_QUOTA - used_paid, 0)
    total_remaining = balance_casual + balance_sick + balance_paid

    return {
        "employee_id": employee_id,
        "casual": balance_casual,
        "sick": balance_sick,
        "paid": balance_paid,
        "unpaid": used_unpaid,
        "total_remaining": total_remaining,
    }


async def sync_leave_attendance_records(
    leave_obj: Leave,
    db: AsyncSession,
    *,
    is_cancelled: bool = False,
) -> None:
    """
    Synchronizes Attendance rows for [leave_obj.start_date, leave_obj.end_date]
    inside the caller's transaction (does not commit).
    - On approval: converts ABSENT / missing working-day records to LEAVE.
    - On cancellation: restores unworked LEAVE records back to ABSENT for elapsed working days
      (or removes future unworked LEAVE placeholders).
    """
    holiday_dates = await get_holiday_dates_for_range(db, leave_obj.start_date, leave_obj.end_date)
    emp = await db.get(Employee, leave_obj.employee_id)
    joining_date = emp.joining_date if emp else None
    today = get_current_local_date()

    current_date = leave_obj.start_date
    while current_date <= leave_obj.end_date:
        if is_non_working_date(current_date, holiday_dates):
            current_date += timedelta(days=1)
            continue

        att_stmt = (
            select(Attendance)
            .where(
                and_(
                    Attendance.employee_id == leave_obj.employee_id,
                    Attendance.date == current_date,
                )
            )
            .order_by(Attendance.attendance_id.asc())
        )
        att_res = await db.execute(att_stmt)
        existing_rows = att_res.scalars().all()
        attendance = existing_rows[0] if existing_rows else None

        if not is_cancelled:
            if attendance:
                if not has_valid_attendance(attendance):
                    attendance.status = AttendanceStatus.LEAVE
                    attendance.source = "manual"
            else:
                db.add(
                    Attendance(
                        employee_id=leave_obj.employee_id,
                        date=current_date,
                        status=AttendanceStatus.LEAVE,
                        source="manual",
                        created_at=datetime.utcnow(),
                    )
                )
        else:
            if attendance and attendance.status == AttendanceStatus.LEAVE and attendance.check_in is None:
                if current_date <= today and (not joining_date or current_date >= joining_date):
                    attendance.status = AttendanceStatus.ABSENT
                    attendance.source = "system"
                else:
                    await db.delete(attendance)

        current_date += timedelta(days=1)


async def recalculate_unpaid_payroll_for_employee_months(
    employee_id: int,
    start_date: date,
    end_date: date,
    db: AsyncSession,
    *,
    reason: str = "leave_reconciliation",
) -> None:
    """
    Recalculates any existing UNPAID (is_paid == False) Payroll records touched by
    [start_date, end_date]. Never modifies finalized/paid (is_paid == True) payroll periods.
    Runs inside caller's transaction (does not commit).
    """
    from server.services.payroll_service import get_employee_monthly_metrics, compute_authoritative_payroll

    affected_months: Set[Tuple[int, int]] = set()
    cur = date(start_date.year, start_date.month, 1)
    end_month = date(end_date.year, end_date.month, 1)
    while cur <= end_month:
        affected_months.add((cur.year, cur.month))
        if cur.month == 12:
            cur = date(cur.year + 1, 1, 1)
        else:
            cur = date(cur.year, cur.month + 1, 1)

    emp = await db.get(Employee, employee_id)
    if not emp:
        return

    for p_year, p_month in sorted(affected_months):
        pay_stmt = select(Payroll).where(
            and_(
                Payroll.employee_id == employee_id,
                Payroll.year == p_year,
                Payroll.month == p_month,
            )
        )
        pay_res = await db.execute(pay_stmt)
        existing_payroll = pay_res.scalar_one_or_none()
        if not existing_payroll:
            continue

        if existing_payroll.is_paid:
            log_info(
                "PAYROLL",
                "FINALIZED_PAYROLL_LOCKED",
                f"Skipped automatic payroll recalculation for employee #{employee_id} ({p_month}/{p_year}) because payroll #{existing_payroll.payroll_id} is finalized/paid.",
                payroll_id=existing_payroll.payroll_id,
                employee_id=str(employee_id),
                period=f"{p_month}/{p_year}",
                reason=reason,
            )
            continue

        try:
            metrics = await get_employee_monthly_metrics(
                emp, p_year, p_month, db, existing_payroll_id=existing_payroll.payroll_id
            )
            calc = compute_authoritative_payroll(
                base_salary=metrics["base_salary"],
                absent_days=metrics["absent_days"],
                absent_rate=existing_payroll.absent_rate or Decimal("0.00"),
                unpaid_leave_days=metrics.get("approved_unpaid_leave_days", 0),
                late_entries=metrics["applicable_late_entries"],
                late_rate=existing_payroll.late_rate or Decimal("0.00"),
                payable_ot_hours=metrics["payable_ot_hours"],
                ot_rate=existing_payroll.ot_rate or Decimal("0.00"),
                reimbursement_amount=metrics["reimbursement_amount"],
                outstanding_advance=metrics["outstanding_advance"],
                advance_recovery_choice="none",
                advance_recovery_amount=existing_payroll.advance_recovered or Decimal("0.00"),
                bonus=existing_payroll.bonus or Decimal("0.00"),
                other_deductions=Decimal("0.00"),
                total_month_days=metrics.get("total_month_days"),
                week_offs=metrics.get("week_offs"),
                holidays_count=metrics.get("holidays_count"),
                expected_working_days=metrics.get("expected_working_days"),
                actual_working_days=Decimal(str(metrics.get("actual_working_days", 0))),
                salary_per_day=metrics.get("salary_per_day"),
                salary_per_hour=metrics.get("salary_per_hour"),
                raw_late_entries=metrics.get("late_entries"),
                amendments_late_entries=metrics.get("amendments_late_entries"),
                payout_working_days=metrics.get("payout_working_days"),
                payout_extra_hours=metrics.get("payout_extra_hours"),
            )
            existing_payroll.working_days = metrics["working_days"]
            existing_payroll.present_days = int(round(metrics["present_days"]))
            existing_payroll.absent_days = int(round(metrics["absent_days"]))
            existing_payroll.leave_days = metrics["leave_days"]
            existing_payroll.late_days = metrics["applicable_late_entries"]
            existing_payroll.absent_deduction = Decimal(str(calc["absent_deduction"]))
            existing_payroll.late_deduction = Decimal(str(calc["late_deduction"]))
            existing_payroll.deductions = Decimal(str(calc["total_deductions"]))
            existing_payroll.final_salary = Decimal(str(calc["final_payable_salary"]))
            if existing_payroll.calculation_snapshot:
                try:
                    snap = json.loads(existing_payroll.calculation_snapshot)
                except Exception:
                    snap = {}
            else:
                snap = {}
            snap.update(metrics)
            snap.update(calc)
            snap["reconciled_reason"] = reason
            existing_payroll.calculation_snapshot = json.dumps(snap, default=str)
        except Exception as ex:
            log_warning("PAYROLL", f"Failed recalculating payroll for emp #{employee_id}: {ex}")
