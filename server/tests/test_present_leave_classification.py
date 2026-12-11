import pytest
import pytest_asyncio
from datetime import date, datetime
from decimal import Decimal
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy import select, and_

from server.database.connection import Base, get_db
from server.main import app
from server.models import (
    Employee,
    Attendance,
    AttendanceStatus,
    Leave,
    LeaveStatus,
    LeaveType,
    Holiday,
    LateAmendment,
    AmendmentStatus,
)
from server.dependencies.auth import get_current_user, require_admin
from server.services.reconciliation_service import (
    reconcile_employee_period,
    calculate_leave_balance_for_employee,
    resolve_effective_attendance_status,
)
from server.services.payroll_service import calculate_employee_payroll


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_maker() as session:
        yield session

    await engine.dispose()


async def _seed_users(db: AsyncSession, emp_id: int = 2, name: str = "Test Employee"):
    admin = await db.get(Employee, 1)
    if not admin:
        admin = Employee(
            employee_id=1,
            employee_code="ADM001",
            name="Admin",
            email="admin@test.com",
            salary=Decimal("50000.00"),
            role="admin",
            is_active=True,
            joining_date=date(2025, 1, 1),
        )
        db.add(admin)
    emp = Employee(
        employee_id=emp_id,
        employee_code=f"EMP{emp_id:03d}",
        name=name,
        email=f"emp{emp_id}@test.com",
        department="Engineering",
        salary=Decimal("26000.00"),
        role="employee",
        is_active=True,
        joining_date=date(2026, 1, 1),
    )
    db.add(emp)
    await db.commit()
    await db.refresh(admin)
    await db.refresh(emp)
    return admin, emp


def _override_deps(db: AsyncSession, user: Employee):
    async def _get_db():
        yield db

    async def _get_user():
        return user

    app.dependency_overrides[get_db] = _get_db
    app.dependency_overrides[get_current_user] = _get_user
    app.dependency_overrides[require_admin] = _get_user


# 1. Present employee with an overlapping approved leave record (including legacy LEAVE+check_in)
@pytest.mark.asyncio
async def test_present_employee_with_overlapping_approved_leave_classified_as_present(db_session: AsyncSession):
    admin, emp = await _seed_users(db_session)
    # Day 1: Present with check_in/out, and approved leave overlaps it
    d1 = date(2026, 10, 5)
    db_session.add(Attendance(
        employee_id=emp.employee_id,
        date=d1,
        check_in=datetime(2026, 10, 5, 8, 55),
        check_out=datetime(2026, 10, 5, 17, 5),
        working_hours=Decimal("7.17"),
        overtime_hours=Decimal("0.17"),
        late_minutes=0,
        status=AttendanceStatus.LEAVE,  # legacy corrupted status
        source="manual",
    ))
    # Day 2: Approved leave with NO attendance
    d2 = date(2026, 10, 3)
    db_session.add(Attendance(
        employee_id=emp.employee_id,
        date=d2,
        check_in=None,
        check_out=None,
        working_hours=Decimal("0.00"),
        status=AttendanceStatus.LEAVE,
        source="manual",
    ))
    db_session.add(Leave(
        employee_id=emp.employee_id,
        leave_type=LeaveType.CASUAL,
        start_date=date(2026, 10, 3),
        end_date=date(2026, 10, 5),
        approval_status=LeaveStatus.APPROVED,
    ))
    await db_session.commit()

    rec = await reconcile_employee_period(emp, date(2026, 10, 3), date(2026, 10, 5), db_session)
    assert rec["present_days"] == 1.0
    assert rec["approved_leave_days"] == 1
    assert rec["absent_days"] == 0.0

    # API history (/api/attendance/my) must return 'present' for d1 and 'leave' for d2
    _override_deps(db_session, emp)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            res = await client.get("/api/attendance/my", params={"month": 10, "year": 2026})
            assert res.status_code == 200
            by_date = {r["date"]: r["status"] for r in res.json()}
            assert by_date["2026-10-05"] == "present"
            assert by_date["2026-10-03"] == "leave"
    finally:
        app.dependency_overrides.clear()


# 2. Employee with approved full-day leave and no attendance
@pytest.mark.asyncio
async def test_approved_leave_without_attendance_classified_as_leave(db_session: AsyncSession):
    _, emp = await _seed_users(db_session)
    d = date(2026, 10, 6)
    db_session.add(Leave(
        employee_id=emp.employee_id,
        leave_type=LeaveType.SICK,
        start_date=d,
        end_date=d,
        approval_status=LeaveStatus.APPROVED,
    ))
    await db_session.commit()

    rec = await reconcile_employee_period(emp, d, d, db_session)
    assert rec["approved_leave_days"] == 1
    assert rec["present_days"] == 0.0
    assert rec["absent_days"] == 0.0


# 3. Employee absent without leave
@pytest.mark.asyncio
async def test_absent_without_leave(db_session: AsyncSession):
    _, emp = await _seed_users(db_session)
    d = date(2026, 10, 7)
    db_session.add(Attendance(employee_id=emp.employee_id, date=d, status=AttendanceStatus.ABSENT))
    await db_session.commit()

    rec = await reconcile_employee_period(emp, d, d, db_session)
    assert rec["absent_days"] == 1.0
    assert rec["present_days"] == 0.0
    assert rec["approved_leave_days"] == 0


# 4. Half-day attendance preserved even with overlapping approved leave
@pytest.mark.asyncio
async def test_half_day_attendance_with_overlapping_leave_preserved(db_session: AsyncSession):
    _, emp = await _seed_users(db_session)
    d = date(2026, 10, 8)
    db_session.add(Attendance(
        employee_id=emp.employee_id,
        date=d,
        check_in=datetime(2026, 10, 8, 9, 0),
        check_out=datetime(2026, 10, 8, 13, 0),
        working_hours=Decimal("4.00"),
        status=AttendanceStatus.HALF_DAY,
    ))
    db_session.add(Leave(
        employee_id=emp.employee_id,
        leave_type=LeaveType.CASUAL,
        start_date=d,
        end_date=d,
        approval_status=LeaveStatus.APPROVED,
    ))
    await db_session.commit()

    rec = await reconcile_employee_period(emp, d, d, db_session)
    assert rec["half_day_days"] == 1
    assert rec["present_days"] == 0.5
    assert rec["absent_days"] == 0.5
    assert rec["approved_leave_days"] == 0


# 5, 6, 7. Pending, Rejected, Cancelled leave do not override attendance or consume balance
@pytest.mark.asyncio
async def test_pending_rejected_cancelled_leave_do_not_override_attendance(db_session: AsyncSession):
    _, emp = await _seed_users(db_session)
    for idx, st in enumerate([LeaveStatus.PENDING, LeaveStatus.REJECTED, LeaveStatus.CANCELLED], start=12):
        d = date(2026, 10, idx)
        db_session.add(Attendance(
            employee_id=emp.employee_id,
            date=d,
            check_in=datetime(2026, 10, idx, 9, 0),
            check_out=datetime(2026, 10, idx, 17, 0),
            working_hours=Decimal("7.00"),
            status=AttendanceStatus.PRESENT,
        ))
        db_session.add(Leave(
            employee_id=emp.employee_id,
            leave_type=LeaveType.CASUAL,
            start_date=d,
            end_date=d,
            approval_status=st,
        ))
    await db_session.commit()

    rec = await reconcile_employee_period(emp, date(2026, 10, 12), date(2026, 10, 14), db_session)
    assert rec["present_days"] == 3.0
    assert rec["approved_leave_days"] == 0
    assert rec["absent_days"] == 0.0

    bal = await calculate_leave_balance_for_employee(emp.employee_id, 2026, db_session)
    assert bal["casual"] == 12


# 8. Leave date-range boundaries
@pytest.mark.asyncio
async def test_leave_date_range_boundaries(db_session: AsyncSession):
    _, emp = await _seed_users(db_session)
    # Leave Oct 15 to Oct 17; employee present on Oct 14, Oct 16, Oct 19
    db_session.add(Leave(
        employee_id=emp.employee_id,
        leave_type=LeaveType.PAID,
        start_date=date(2026, 10, 15),
        end_date=date(2026, 10, 17),
        approval_status=LeaveStatus.APPROVED,
    ))
    for day_num in (14, 16, 19):
        db_session.add(Attendance(
            employee_id=emp.employee_id,
            date=date(2026, 10, day_num),
            check_in=datetime(2026, 10, day_num, 9, 0),
            check_out=datetime(2026, 10, day_num, 17, 0),
            working_hours=Decimal("7.00"),
            status=AttendanceStatus.PRESENT,
        ))
    await db_session.commit()

    rec = await reconcile_employee_period(emp, date(2026, 10, 14), date(2026, 10, 19), db_session)
    # Oct 18 is Sunday
    assert rec["sundays_and_holidays"] == 1
    assert rec["present_days"] == 3.0
    assert rec["approved_leave_days"] == 2  # Oct 15 and Oct 17 only (Oct 16 was present!)
    assert rec["absent_days"] == 0.0


# 9. Multiple employees with overlapping leave dates
@pytest.mark.asyncio
async def test_multiple_employees_overlapping_leave_dates(db_session: AsyncSession):
    _, emp1 = await _seed_users(db_session, emp_id=2, name="Alice")
    _, emp2 = await _seed_users(db_session, emp_id=3, name="Bob")
    d = date(2026, 10, 20)
    db_session.add(Leave(employee_id=emp1.employee_id, leave_type=LeaveType.CASUAL, start_date=d, end_date=d, approval_status=LeaveStatus.APPROVED))
    db_session.add(Leave(employee_id=emp2.employee_id, leave_type=LeaveType.CASUAL, start_date=d, end_date=d, approval_status=LeaveStatus.APPROVED))
    # emp1 actually worked on d; emp2 did not
    db_session.add(Attendance(
        employee_id=emp1.employee_id,
        date=d,
        check_in=datetime(2026, 10, 20, 9, 0),
        check_out=datetime(2026, 10, 20, 17, 0),
        working_hours=Decimal("7.00"),
        status=AttendanceStatus.PRESENT,
    ))
    await db_session.commit()

    r1 = await reconcile_employee_period(emp1, d, d, db_session)
    r2 = await reconcile_employee_period(emp2, d, d, db_session)
    assert r1["present_days"] == 1.0 and r1["approved_leave_days"] == 0
    assert r2["present_days"] == 0.0 and r2["approved_leave_days"] == 1


# 10. Sunday and holiday attendance
@pytest.mark.asyncio
async def test_sunday_and_holiday_attendance_with_leave_overlap(db_session: AsyncSession):
    _, emp = await _seed_users(db_session)
    # 2026-10-02 is holiday, 2026-10-04 is Sunday
    db_session.add(Holiday(name="Gandhi Jayanti", date=date(2026, 10, 2), holiday_type="National"))
    db_session.add(Attendance(
        employee_id=emp.employee_id,
        date=date(2026, 10, 4),
        check_in=datetime(2026, 10, 4, 10, 0),
        check_out=datetime(2026, 10, 4, 14, 0),
        working_hours=Decimal("3.00"),
        status=AttendanceStatus.WEEKLY_OFF,
    ))
    db_session.add(Leave(
        employee_id=emp.employee_id,
        leave_type=LeaveType.CASUAL,
        start_date=date(2026, 10, 2),
        end_date=date(2026, 10, 4),
        approval_status=LeaveStatus.APPROVED,
    ))
    await db_session.commit()

    rec = await reconcile_employee_period(emp, date(2026, 10, 2), date(2026, 10, 4), db_session)
    assert rec["sundays_and_holidays"] == 2
    assert rec["approved_leave_days"] == 1  # Only Oct 3 (Saturday)
    assert rec["absent_days"] == 0.0


# 11 & 12. Monthly report, payroll, and leave balance consistency
@pytest.mark.asyncio
async def test_monthly_report_payroll_and_leave_balance_consistency(db_session: AsyncSession):
    admin, emp = await _seed_users(db_session)
    # Oct 2026: 27 working days (4 Sundays). Approved leave Oct 3-5, but employee worked Oct 5!
    db_session.add(Leave(
        employee_id=emp.employee_id,
        leave_type=LeaveType.CASUAL,
        start_date=date(2026, 10, 3),
        end_date=date(2026, 10, 5),
        approval_status=LeaveStatus.APPROVED,
    ))
    db_session.add(Attendance(
        employee_id=emp.employee_id,
        date=date(2026, 10, 5),
        check_in=datetime(2026, 10, 5, 9, 0),
        check_out=datetime(2026, 10, 5, 17, 0),
        working_hours=Decimal("7.00"),
        status=AttendanceStatus.LEAVE,  # corrupted status
    ))
    await db_session.commit()

    bal = await calculate_leave_balance_for_employee(emp.employee_id, 2026, db_session)
    # Only Oct 3 was actually taken as leave (Oct 4=Sun, Oct 5=worked) -> 12 - 1 = 11
    assert bal["casual"] == 11

    payroll = await calculate_employee_payroll(emp, 2026, 10, db_session)
    assert payroll.present_days == 1
    assert payroll.leave_days == 1
    assert payroll.absent_days == 25  # 27 - 1 present - 1 leave

    _override_deps(db_session, admin)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            rep = await client.get("/api/reports/attendance/monthly", params={"month": 10, "year": 2026, "employee_id": emp.employee_id})
            assert rep.status_code == 200
            row = rep.json()[0]
            assert row["present_days"] == 1.0
            assert row["approved_leave_days"] == 1
    finally:
        app.dependency_overrides.clear()
