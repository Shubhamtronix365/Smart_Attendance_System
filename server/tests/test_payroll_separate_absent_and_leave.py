import pytest
import pytest_asyncio
from datetime import date, datetime
from decimal import Decimal
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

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
)
from server.dependencies.auth import get_current_user, require_admin
from server.services.payroll_service import preview_individual_payroll


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_maker() as session:
        yield session

    await engine.dispose()


async def _seed_employee(db: AsyncSession, emp_id: int = 2, name: str = "Employee", joining_date: date = date(2026, 1, 1)):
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
        salary=Decimal("25000.00"),
        role="employee",
        is_active=True,
        joining_date=joining_date,
    )
    db.add(emp)
    await db.commit()
    await db.refresh(emp)
    return admin, emp


def _oct_working_days():
    # Oct 2026 with Oct 2 and Oct 20 as holidays -> 25 working days
    return [
        date(2026, 10, d)
        for d in range(1, 32)
        if date(2026, 10, d).weekday() != 6 and d not in (2, 20)
    ]


# TEST 1: Normal attendance (25 working days, 25 present)
@pytest.mark.asyncio
async def test_1_normal_attendance(db_session: AsyncSession):
    _, emp = await _seed_employee(db_session)
    db_session.add_all([
        Holiday(name="Gandhi Jayanti", date=date(2026, 10, 2), holiday_type="National"),
        Holiday(name="Dussehra", date=date(2026, 10, 20), holiday_type="Festival"),
    ])
    for d in _oct_working_days():
        db_session.add(Attendance(
            employee_id=emp.employee_id, date=d,
            check_in=datetime(2026, 10, d.day, 9, 0), check_out=datetime(2026, 10, d.day, 17, 0),
            working_hours=Decimal("7.00"), status=AttendanceStatus.PRESENT,
        ))
    await db_session.commit()

    p = await preview_individual_payroll(emp, 2026, 10, db_session)
    assert p["expected_working_days"] == 25
    assert p["present_days"] == 25.0
    assert p["approved_unpaid_leave_days"] == 0
    assert p["absent_days"] == 0
    assert p["actual_working_days"] == 25.0
    assert p["absence_deduction"] == 0.0
    assert p["unpaid_leave_deduction"] == 0.0
    assert p["final_salary"] == Decimal("25000.00")


# TEST 2: Approved unpaid leave + absent separated (20 present, 3 unpaid leave, 2 absent)
@pytest.mark.asyncio
async def test_2_approved_unpaid_leave_and_absent_separated(db_session: AsyncSession):
    _, emp = await _seed_employee(db_session)
    db_session.add_all([
        Holiday(name="Gandhi Jayanti", date=date(2026, 10, 2), holiday_type="National"),
        Holiday(name="Dussehra", date=date(2026, 10, 20), holiday_type="Festival"),
    ])
    wd = _oct_working_days()
    for d in wd[:20]:
        db_session.add(Attendance(
            employee_id=emp.employee_id, date=d,
            check_in=datetime(2026, 10, d.day, 9, 0), check_out=datetime(2026, 10, d.day, 17, 0),
            working_hours=Decimal("7.00"), status=AttendanceStatus.PRESENT,
        ))
    for d in wd[20:23]:
        db_session.add(Leave(
            employee_id=emp.employee_id, leave_type=LeaveType.UNPAID,
            start_date=d, end_date=d, approval_status=LeaveStatus.APPROVED,
        ))
    for d in wd[23:25]:
        db_session.add(Attendance(employee_id=emp.employee_id, date=d, status=AttendanceStatus.ABSENT))
    await db_session.commit()

    p = await preview_individual_payroll(emp, 2026, 10, db_session)
    assert p["expected_working_days"] == 25
    assert p["present_days"] == 20.0
    assert p["approved_unpaid_leave_days"] == 3
    assert p["absent_days"] == 2
    assert p["actual_working_days"] == 20.0
    assert p["unpaid_leave_deduction"] == 3000.0
    assert p["absence_deduction"] == 2000.0
    assert p["final_salary"] == Decimal("20000.00")


# TEST 3: No leave application -> Absent
@pytest.mark.asyncio
async def test_3_no_leave_application_classified_absent(db_session: AsyncSession):
    _, emp = await _seed_employee(db_session)
    db_session.add_all([
        Holiday(name="Gandhi Jayanti", date=date(2026, 10, 2), holiday_type="National"),
        Holiday(name="Dussehra", date=date(2026, 10, 20), holiday_type="Festival"),
    ])
    wd = _oct_working_days()
    for d in wd[:22]:
        db_session.add(Attendance(
            employee_id=emp.employee_id, date=d,
            check_in=datetime(2026, 10, d.day, 9, 0), check_out=datetime(2026, 10, d.day, 17, 0),
            working_hours=Decimal("7.00"), status=AttendanceStatus.PRESENT,
        ))
    await db_session.commit()

    p = await preview_individual_payroll(emp, 2026, 10, db_session)
    assert p["present_days"] == 22.0
    assert p["approved_unpaid_leave_days"] == 0
    assert p["absent_days"] == 3
    assert p["actual_working_days"] == 22.0


# TEST 4: Pending leave application -> Absent, not On Leave
@pytest.mark.asyncio
async def test_4_pending_leave_is_absent_not_on_leave(db_session: AsyncSession):
    _, emp = await _seed_employee(db_session)
    db_session.add_all([
        Holiday(name="Gandhi Jayanti", date=date(2026, 10, 2), holiday_type="National"),
        Holiday(name="Dussehra", date=date(2026, 10, 20), holiday_type="Festival"),
    ])
    wd = _oct_working_days()
    for d in wd[:22]:
        db_session.add(Attendance(
            employee_id=emp.employee_id, date=d,
            check_in=datetime(2026, 10, d.day, 9, 0), check_out=datetime(2026, 10, d.day, 17, 0),
            working_hours=Decimal("7.00"), status=AttendanceStatus.PRESENT,
        ))
    db_session.add(Leave(
        employee_id=emp.employee_id, leave_type=LeaveType.UNPAID,
        start_date=wd[22], end_date=wd[24], approval_status=LeaveStatus.PENDING,
    ))
    await db_session.commit()

    p = await preview_individual_payroll(emp, 2026, 10, db_session)
    assert p["approved_unpaid_leave_days"] == 0
    assert p["absent_days"] == 3
    assert p["actual_working_days"] == 22.0


# TEST 5: Rejected leave application -> Absent
@pytest.mark.asyncio
async def test_5_rejected_leave_is_absent(db_session: AsyncSession):
    _, emp = await _seed_employee(db_session)
    db_session.add_all([
        Holiday(name="Gandhi Jayanti", date=date(2026, 10, 2), holiday_type="National"),
        Holiday(name="Dussehra", date=date(2026, 10, 20), holiday_type="Festival"),
    ])
    wd = _oct_working_days()
    for d in wd[:22]:
        db_session.add(Attendance(
            employee_id=emp.employee_id, date=d,
            check_in=datetime(2026, 10, d.day, 9, 0), check_out=datetime(2026, 10, d.day, 17, 0),
            working_hours=Decimal("7.00"), status=AttendanceStatus.PRESENT,
        ))
    db_session.add(Leave(
        employee_id=emp.employee_id, leave_type=LeaveType.UNPAID,
        start_date=wd[22], end_date=wd[24], approval_status=LeaveStatus.REJECTED,
    ))
    await db_session.commit()

    p = await preview_individual_payroll(emp, 2026, 10, db_session)
    assert p["approved_unpaid_leave_days"] == 0
    assert p["absent_days"] == 3


# TEST 6: Approved unpaid leave -> On Leave, not Absent
@pytest.mark.asyncio
async def test_6_approved_unpaid_leave_is_on_leave_not_absent(db_session: AsyncSession):
    _, emp = await _seed_employee(db_session)
    db_session.add_all([
        Holiday(name="Gandhi Jayanti", date=date(2026, 10, 2), holiday_type="National"),
        Holiday(name="Dussehra", date=date(2026, 10, 20), holiday_type="Festival"),
    ])
    wd = _oct_working_days()
    for d in wd[:22]:
        db_session.add(Attendance(
            employee_id=emp.employee_id, date=d,
            check_in=datetime(2026, 10, d.day, 9, 0), check_out=datetime(2026, 10, d.day, 17, 0),
            working_hours=Decimal("7.00"), status=AttendanceStatus.PRESENT,
        ))
    db_session.add(Leave(
        employee_id=emp.employee_id, leave_type=LeaveType.UNPAID,
        start_date=wd[22], end_date=wd[24], approval_status=LeaveStatus.APPROVED,
    ))
    await db_session.commit()

    p = await preview_individual_payroll(emp, 2026, 10, db_session)
    assert p["approved_unpaid_leave_days"] == 3
    assert p["absent_days"] == 0
    assert p["actual_working_days"] == 22.0


# TEST 7: Attendance and leave overlap -> Present precedence, never double-counted
@pytest.mark.asyncio
async def test_7_attendance_and_leave_overlap_no_double_count(db_session: AsyncSession):
    _, emp = await _seed_employee(db_session)
    db_session.add_all([
        Holiday(name="Gandhi Jayanti", date=date(2026, 10, 2), holiday_type="National"),
        Holiday(name="Dussehra", date=date(2026, 10, 20), holiday_type="Festival"),
    ])
    wd = _oct_working_days()
    for d in wd:
        db_session.add(Attendance(
            employee_id=emp.employee_id, date=d,
            check_in=datetime(2026, 10, d.day, 9, 0), check_out=datetime(2026, 10, d.day, 17, 0),
            working_hours=Decimal("7.00"), status=AttendanceStatus.PRESENT,
        ))
    # Overlapping approved unpaid leave on 3 worked days
    db_session.add(Leave(
        employee_id=emp.employee_id, leave_type=LeaveType.UNPAID,
        start_date=wd[0], end_date=wd[2], approval_status=LeaveStatus.APPROVED,
    ))
    await db_session.commit()

    p = await preview_individual_payroll(emp, 2026, 10, db_session)
    assert p["present_days"] == 25.0
    assert p["approved_unpaid_leave_days"] == 0
    assert p["absent_days"] == 0
    assert p["actual_working_days"] == 25.0


# TEST 8: Weekly offs and holidays excluded
@pytest.mark.asyncio
async def test_8_weekly_offs_and_holidays_excluded(db_session: AsyncSession):
    _, emp = await _seed_employee(db_session)
    db_session.add(Holiday(name="Gandhi Jayanti", date=date(2026, 10, 2), holiday_type="National"))
    # Leave spans Oct 1 (Thu), Oct 2 (Holiday), Oct 3 (Sat), Oct 4 (Sun), Oct 5 (Mon) -> 3 working days
    db_session.add(Leave(
        employee_id=emp.employee_id, leave_type=LeaveType.UNPAID,
        start_date=date(2026, 10, 1), end_date=date(2026, 10, 5), approval_status=LeaveStatus.APPROVED,
    ))
    await db_session.commit()

    p = await preview_individual_payroll(emp, 2026, 10, db_session)
    assert p["approved_unpaid_leave_days"] == 3


# TEST 9 & 10: Multiple employees across historical and current periods
@pytest.mark.asyncio
async def test_9_and_10_multiple_employees_and_months(db_session: AsyncSession):
    _, emp1 = await _seed_employee(db_session, emp_id=2, name="Alice")
    _, emp2 = await _seed_employee(db_session, emp_id=3, name="Bob")
    # Nov 2026: 25 working days
    nov_wd = [date(2026, 11, d) for d in range(1, 31) if date(2026, 11, d).weekday() != 6]
    for d in nov_wd[:23]:
        db_session.add(Attendance(
            employee_id=emp1.employee_id, date=d,
            check_in=datetime(2026, 11, d.day, 9, 0), check_out=datetime(2026, 11, d.day, 17, 0),
            working_hours=Decimal("7.00"), status=AttendanceStatus.PRESENT,
        ))
    db_session.add(Leave(
        employee_id=emp1.employee_id, leave_type=LeaveType.UNPAID,
        start_date=nov_wd[23], end_date=nov_wd[24], approval_status=LeaveStatus.APPROVED,
    ))
    for d in nov_wd[:20]:
        db_session.add(Attendance(
            employee_id=emp2.employee_id, date=d,
            check_in=datetime(2026, 11, d.day, 9, 0), check_out=datetime(2026, 11, d.day, 17, 0),
            working_hours=Decimal("7.00"), status=AttendanceStatus.PRESENT,
        ))
    await db_session.commit()

    p1 = await preview_individual_payroll(emp1, 2026, 11, db_session)
    p2 = await preview_individual_payroll(emp2, 2026, 11, db_session)
    assert p1["present_days"] == 23.0 and p1["approved_unpaid_leave_days"] == 2 and p1["absent_days"] == 0
    assert p2["present_days"] == 20.0 and p2["approved_unpaid_leave_days"] == 0 and p2["absent_days"] == 5


# TEST 11: Employee joining mid-month excludes pre-joining dates from absent
@pytest.mark.asyncio
async def test_11_mid_month_joining_excludes_pre_joining_dates(db_session: AsyncSession):
    # Joins on Oct 16, 2026; attends every working day from Oct 16 to Oct 31
    _, emp = await _seed_employee(db_session, emp_id=4, name="New Joiner", joining_date=date(2026, 10, 16))
    db_session.add_all([
        Holiday(name="Gandhi Jayanti", date=date(2026, 10, 2), holiday_type="National"),
        Holiday(name="Dussehra", date=date(2026, 10, 20), holiday_type="Festival"),
    ])
    for d in _oct_working_days():
        if d >= date(2026, 10, 16):
            db_session.add(Attendance(
                employee_id=emp.employee_id, date=d,
                check_in=datetime(2026, 10, d.day, 9, 0), check_out=datetime(2026, 10, d.day, 17, 0),
                working_hours=Decimal("7.00"), status=AttendanceStatus.PRESENT,
            ))
    await db_session.commit()

    p = await preview_individual_payroll(emp, 2026, 10, db_session)
    assert p["absent_days"] == 0
    assert p["approved_unpaid_leave_days"] == 0


# TEST 12: Half-day attendance preserved
@pytest.mark.asyncio
async def test_12_half_day_attendance_preserved(db_session: AsyncSession):
    _, emp = await _seed_employee(db_session)
    db_session.add_all([
        Holiday(name="Gandhi Jayanti", date=date(2026, 10, 2), holiday_type="National"),
        Holiday(name="Dussehra", date=date(2026, 10, 20), holiday_type="Festival"),
    ])
    wd = _oct_working_days()
    for d in wd[:24]:
        db_session.add(Attendance(
            employee_id=emp.employee_id, date=d,
            check_in=datetime(2026, 10, d.day, 9, 0), check_out=datetime(2026, 10, d.day, 17, 0),
            working_hours=Decimal("7.00"), status=AttendanceStatus.PRESENT,
        ))
    db_session.add(Attendance(
        employee_id=emp.employee_id, date=wd[24],
        check_in=datetime(2026, 10, wd[24].day, 9, 0), check_out=datetime(2026, 10, wd[24].day, 13, 0),
        working_hours=Decimal("4.00"), status=AttendanceStatus.HALF_DAY,
    ))
    await db_session.commit()

    p = await preview_individual_payroll(emp, 2026, 10, db_session)
    assert p["present_days"] == 24.5
    assert p["absent_days"] == 0.5
    assert p["actual_working_days"] == 24.5
