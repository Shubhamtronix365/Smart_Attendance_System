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


async def _seed_admin_and_emps(db: AsyncSession):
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
    emp1 = Employee(
        employee_id=2,
        employee_code="EMP002",
        name="Unpaid Leave Employee",
        email="emp2@test.com",
        department="Engineering",
        salary=Decimal("25000.00"),
        role="employee",
        is_active=True,
        joining_date=date(2026, 1, 1),
    )
    emp2 = Employee(
        employee_id=3,
        employee_code="EMP003",
        name="Mixed Leave Employee",
        email="emp3@test.com",
        department="HR",
        salary=Decimal("25000.00"),
        role="employee",
        is_active=True,
        joining_date=date(2026, 1, 1),
    )
    db.add_all([admin, emp1, emp2])
    await db.commit()
    return admin, emp1, emp2


@pytest.mark.asyncio
async def test_payroll_calculator_fetches_unpaid_leave_as_deductible_absent(db_session: AsyncSession):
    admin, emp1, _ = await _seed_admin_and_emps(db_session)
    # Oct 2026: 4 Sundays + 2 holidays = 25 expected working days
    db_session.add(Holiday(name="Gandhi Jayanti", date=date(2026, 10, 2), holiday_type="National"))
    db_session.add(Holiday(name="Dussehra", date=date(2026, 10, 20), holiday_type="Festival"))

    # Collect the 25 working days in Oct 2026
    working_days = [
        date(2026, 10, d)
        for d in range(1, 32)
        if date(2026, 10, d).weekday() != 6 and d not in (2, 20)
    ]
    assert len(working_days) == 25

    # 20 days present, 5 days approved UNPAID leave
    for d in working_days[:20]:
        db_session.add(Attendance(
            employee_id=emp1.employee_id,
            date=d,
            check_in=datetime(2026, 10, d.day, 9, 0),
            check_out=datetime(2026, 10, d.day, 17, 0),
            working_hours=Decimal("7.00"),
            status=AttendanceStatus.PRESENT,
        ))
    unpaid_start, unpaid_end = working_days[20], working_days[24]
    db_session.add(Leave(
        employee_id=emp1.employee_id,
        leave_type=LeaveType.UNPAID,
        start_date=unpaid_start,
        end_date=unpaid_end,
        approval_status=LeaveStatus.APPROVED,
    ))
    await db_session.commit()

    preview = await preview_individual_payroll(emp1, 2026, 10, db_session)
    assert preview["expected_working_days"] == 25
    assert preview["present_days"] == 20.0
    assert preview["approved_unpaid_leave_days"] == 5
    assert preview["approved_paid_leave_days"] == 0
    assert preview["absent_days"] == 0
    assert preview["formula_sheet"]["leaves_absent"] == 0
    assert preview["formula_sheet"]["on_leave_days"] == 5
    assert preview["unpaid_leave_deduction"] == 5000.0
    assert preview["absence_deduction"] == 0.0
    assert preview["formula_sheet"]["actual_working_days"] == 20.0
    assert preview["final_salary"] == Decimal("20000.00")


@pytest.mark.asyncio
async def test_payroll_calculator_distinguishes_paid_vs_unpaid_leave_and_absent(db_session: AsyncSession):
    admin, _, emp2 = await _seed_admin_and_emps(db_session)
    # Nov 2026: 30 days, 5 Sundays (1, 8, 15, 22, 29) -> 25 working days
    working_days = [
        date(2026, 11, d)
        for d in range(1, 31)
        if date(2026, 11, d).weekday() != 6
    ]
    assert len(working_days) == 25

    # 18 present, 3 paid (casual) leave, 2 unpaid leave, 2 uncovered absent
    for d in working_days[:18]:
        db_session.add(Attendance(
            employee_id=emp2.employee_id,
            date=d,
            check_in=datetime(2026, 11, d.day, 9, 0),
            check_out=datetime(2026, 11, d.day, 17, 0),
            working_hours=Decimal("7.00"),
            status=AttendanceStatus.PRESENT,
        ))
    db_session.add(Leave(
        employee_id=emp2.employee_id,
        leave_type=LeaveType.CASUAL,
        start_date=working_days[18],
        end_date=working_days[20],
        approval_status=LeaveStatus.APPROVED,
    ))
    db_session.add(Leave(
        employee_id=emp2.employee_id,
        leave_type=LeaveType.UNPAID,
        start_date=working_days[21],
        end_date=working_days[22],
        approval_status=LeaveStatus.APPROVED,
    ))
    for d in working_days[23:25]:
        db_session.add(Attendance(
            employee_id=emp2.employee_id,
            date=d,
            status=AttendanceStatus.ABSENT,
        ))
    await db_session.commit()

    async def _get_db():
        yield db_session

    async def _get_admin():
        return admin

    app.dependency_overrides[get_db] = _get_db
    app.dependency_overrides[get_current_user] = _get_admin
    app.dependency_overrides[require_admin] = _get_admin
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            res = await client.get(f"/api/payroll/preview/{emp2.employee_id}", params={"year": 2026, "month": 11})
            assert res.status_code == 200
            data = res.json()
            assert data["present_days"] == 18.0
            assert data["approved_paid_leave_days"] == 3
            assert data["approved_unpaid_leave_days"] == 2
            assert data["uncovered_absent_days"] == 2.0
            assert data["absent_days"] == 2
            assert data["formula_sheet"]["leaves_absent"] == 2
            assert data["formula_sheet"]["on_leave_days"] == 2
            assert data["absence_deduction"] == 2000.0
            assert data["unpaid_leave_deduction"] == 2000.0
            assert data["formula_sheet"]["actual_working_days"] == 21.0  # 25 - 2 - 2
            assert float(data["final_salary"]) == 21000.0
    finally:
        app.dependency_overrides.clear()
