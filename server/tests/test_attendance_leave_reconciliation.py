import pytest
import pytest_asyncio
from datetime import date, datetime, time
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
    Payroll,
)
from server.dependencies.auth import get_current_user, require_admin
from server.services.reconciliation_service import (
    reconcile_employee_period,
    calculate_leave_balance_for_employee,
)
from server.services.payroll_service import (
    get_employee_monthly_metrics,
    calculate_employee_payroll,
    save_finalized_payroll,
)


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_maker() as session:
        yield session

    await engine.dispose()


async def _seed_admin_and_employee(db: AsyncSession, emp_id: int = 2, name: str = "Alice", joining_date: date = date(2026, 1, 1)):
    admin = await db.get(Employee, 1)
    if not admin:
        admin = Employee(
            employee_id=1,
            employee_code="ADM001",
            name="Admin User",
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
        designation="Developer",
        salary=Decimal("26000.00"),
        role="employee",
        is_active=True,
        joining_date=joining_date,
    )
    db.add(emp)
    await db.commit()
    await db.refresh(emp)
    await db.refresh(admin)
    return admin, emp


def _make_client_overrides(db: AsyncSession, current_user: Employee):
    async def override_get_db():
        yield db

    async def override_current_user():
        return current_user

    async def override_require_admin():
        return current_user

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = override_current_user
    app.dependency_overrides[require_admin] = override_require_admin


# 1. Absent without leave
@pytest.mark.asyncio
async def test_1_absent_without_leave(db_session: AsyncSession):
    _, emp = await _seed_admin_and_employee(db_session)
    # 2026-10-01 is Thursday (working day). Employee does not attend and has no leave.
    att = Attendance(
        employee_id=emp.employee_id,
        date=date(2026, 10, 1),
        status=AttendanceStatus.ABSENT,
        source="system",
    )
    db_session.add(att)
    await db_session.commit()

    rec = await reconcile_employee_period(emp, date(2026, 10, 1), date(2026, 10, 1), db_session)
    assert rec["present_days"] == 0.0
    assert rec["absent_days"] == 1.0
    assert rec["approved_leave_days"] == 0


# 2. Leave approved beforehand
@pytest.mark.asyncio
async def test_2_leave_approved_beforehand(db_session: AsyncSession):
    admin, emp = await _seed_admin_and_employee(db_session)
    leave = Leave(
        employee_id=emp.employee_id,
        leave_type=LeaveType.CASUAL,
        start_date=date(2026, 10, 5),
        end_date=date(2026, 10, 5),
        reason="Personal work",
        approval_status=LeaveStatus.PENDING,
    )
    db_session.add(leave)
    await db_session.commit()
    await db_session.refresh(leave)

    _make_client_overrides(db_session, admin)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            res = await client.put(f"/api/leave/{leave.leave_id}/approve")
            assert res.status_code == 200
            assert res.json()["approval_status"] == "approved"
    finally:
        app.dependency_overrides.clear()

    rec = await reconcile_employee_period(emp, date(2026, 10, 5), date(2026, 10, 5), db_session)
    assert rec["approved_leave_days"] == 1
    assert rec["absent_days"] == 0.0
    assert rec["present_days"] == 0.0


# 3. Leave applied after absence & 4. Retrospective approval
@pytest.mark.asyncio
async def test_3_and_4_leave_applied_after_absence_and_retrospective_approval(db_session: AsyncSession):
    admin, emp = await _seed_admin_and_employee(db_session)
    target_day = date(2026, 10, 6)  # Tuesday

    # System already recorded ABSENT
    db_session.add(Attendance(
        employee_id=emp.employee_id,
        date=target_day,
        status=AttendanceStatus.ABSENT,
        source="system",
    ))
    await db_session.commit()

    before = await reconcile_employee_period(emp, target_day, target_day, db_session)
    assert before["absent_days"] == 1.0
    assert before["approved_leave_days"] == 0

    # Employee applies for leave after absence
    _make_client_overrides(db_session, emp)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            req_res = await client.post("/api/leave/request", json={
                "leave_type": "sick",
                "start_date": "2026-10-06",
                "end_date": "2026-10-06",
                "reason": "Fever",
            })
            assert req_res.status_code == 201
            leave_id = req_res.json()["leave_id"]
    finally:
        app.dependency_overrides.clear()

    # Admin retrospectively approves
    _make_client_overrides(db_session, admin)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            app_res = await client.put(f"/api/leave/{leave_id}/approve")
            assert app_res.status_code == 200
    finally:
        app.dependency_overrides.clear()

    after = await reconcile_employee_period(emp, target_day, target_day, db_session)
    assert after["absent_days"] == 0.0
    assert after["approved_leave_days"] == 1
    assert after["present_days"] == 0.0

    # Verify only 1 attendance row exists and its status is LEAVE
    att_rows = (await db_session.execute(
        select(Attendance).where(and_(Attendance.employee_id == emp.employee_id, Attendance.date == target_day))
    )).scalars().all()
    assert len(att_rows) == 1
    assert att_rows[0].status == AttendanceStatus.LEAVE


# 5. Leave rejection
@pytest.mark.asyncio
async def test_5_leave_rejection_retains_absent_and_no_balance_consumed(db_session: AsyncSession):
    admin, emp = await _seed_admin_and_employee(db_session)
    target_day = date(2026, 10, 7)
    db_session.add(Attendance(employee_id=emp.employee_id, date=target_day, status=AttendanceStatus.ABSENT, source="system"))
    leave = Leave(
        employee_id=emp.employee_id,
        leave_type=LeaveType.CASUAL,
        start_date=target_day,
        end_date=target_day,
        reason="Trip",
        approval_status=LeaveStatus.PENDING,
    )
    db_session.add(leave)
    await db_session.commit()
    await db_session.refresh(leave)

    _make_client_overrides(db_session, admin)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            res = await client.put(f"/api/leave/{leave.leave_id}/reject", json={"rejection_reason": "Busy sprint"})
            assert res.status_code == 200
            assert res.json()["approval_status"] == "rejected"
    finally:
        app.dependency_overrides.clear()

    rec = await reconcile_employee_period(emp, target_day, target_day, db_session)
    assert rec["absent_days"] == 1.0
    assert rec["approved_leave_days"] == 0
    assert rec["rejected_leave_days"] == 1

    bal = await calculate_leave_balance_for_employee(emp.employee_id, 2026, db_session)
    assert bal["casual"] == 12


# 6. Pending leave
@pytest.mark.asyncio
async def test_6_pending_leave_not_approved_and_no_balance_consumed(db_session: AsyncSession):
    _, emp = await _seed_admin_and_employee(db_session)
    target_day = date(2026, 10, 8)
    db_session.add(Attendance(employee_id=emp.employee_id, date=target_day, status=AttendanceStatus.ABSENT, source="system"))
    db_session.add(Leave(
        employee_id=emp.employee_id,
        leave_type=LeaveType.CASUAL,
        start_date=target_day,
        end_date=target_day,
        reason="Pending request",
        approval_status=LeaveStatus.PENDING,
    ))
    await db_session.commit()

    rec = await reconcile_employee_period(emp, target_day, target_day, db_session)
    assert rec["absent_days"] == 1.0
    assert rec["approved_leave_days"] == 0
    assert rec["pending_leave_days"] == 1

    bal = await calculate_leave_balance_for_employee(emp.employee_id, 2026, db_session)
    assert bal["casual"] == 12


# 7. Leave cancellation
@pytest.mark.asyncio
async def test_7_leave_cancellation_restores_attendance_and_balance_once(db_session: AsyncSession):
    admin, emp = await _seed_admin_and_employee(db_session)
    target_day = date(2026, 10, 9)  # past working date

    leave = Leave(
        employee_id=emp.employee_id,
        leave_type=LeaveType.CASUAL,
        start_date=target_day,
        end_date=target_day,
        reason="Errand",
        approval_status=LeaveStatus.PENDING,
    )
    db_session.add(leave)
    await db_session.commit()
    await db_session.refresh(leave)

    _make_client_overrides(db_session, admin)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.put(f"/api/leave/{leave.leave_id}/approve")).status_code == 200
            bal_after_approve = await calculate_leave_balance_for_employee(emp.employee_id, 2026, db_session)
            assert bal_after_approve["casual"] == 11

            # Cancel leave
            cancel_res = await client.delete(f"/api/leave/{leave.leave_id}")
            assert cancel_res.status_code == 200

            # Cancel again -> idempotent
            cancel_res_2 = await client.delete(f"/api/leave/{leave.leave_id}")
            assert cancel_res_2.status_code == 200
    finally:
        app.dependency_overrides.clear()

    # Leave history preserved with CANCELLED status
    refreshed_leave = await db_session.get(Leave, leave.leave_id)
    assert refreshed_leave is not None
    assert refreshed_leave.approval_status == LeaveStatus.CANCELLED

    # Attendance restored to ABSENT (since employee didn't punch in)
    rec = await reconcile_employee_period(emp, target_day, target_day, db_session)
    assert rec["approved_leave_days"] == 0
    assert rec["absent_days"] == 1.0

    # Balance restored exactly once
    bal_after_cancel = await calculate_leave_balance_for_employee(emp.employee_id, 2026, db_session)
    assert bal_after_cancel["casual"] == 12


# 8. Duplicate applications
@pytest.mark.asyncio
async def test_8_duplicate_overlapping_leave_applications_rejected(db_session: AsyncSession):
    _, emp = await _seed_admin_and_employee(db_session)
    _make_client_overrides(db_session, emp)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r1 = await client.post("/api/leave/request", json={
                "leave_type": "casual",
                "start_date": "2026-10-12",
                "end_date": "2026-10-14",
                "reason": "First",
            })
            assert r1.status_code == 201

            # Overlapping request
            r2 = await client.post("/api/leave/request", json={
                "leave_type": "casual",
                "start_date": "2026-10-13",
                "end_date": "2026-10-15",
                "reason": "Duplicate overlap",
            })
            assert r2.status_code == 400
    finally:
        app.dependency_overrides.clear()


# 9. Sunday and holiday exclusion
@pytest.mark.asyncio
async def test_9_sunday_and_holiday_exclusion(db_session: AsyncSession):
    admin, emp = await _seed_admin_and_employee(db_session)
    # 2026-10-02 is Friday (Gandhi Jayanti holiday), 2026-10-04 is Sunday
    db_session.add(Holiday(name="Gandhi Jayanti", date=date(2026, 10, 2), holiday_type="National"))
    # Approved leave spanning Oct 1 (Thu) to Oct 5 (Mon): Thu, Fri(Holiday), Sat, Sun(Sunday), Mon -> 3 working days!
    leave = Leave(
        employee_id=emp.employee_id,
        leave_type=LeaveType.PAID,
        start_date=date(2026, 10, 1),
        end_date=date(2026, 10, 5),
        reason="Long weekend",
        approval_status=LeaveStatus.PENDING,
    )
    db_session.add(leave)
    await db_session.commit()
    await db_session.refresh(leave)

    _make_client_overrides(db_session, admin)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.put(f"/api/leave/{leave.leave_id}/approve")).status_code == 200
    finally:
        app.dependency_overrides.clear()

    rec = await reconcile_employee_period(emp, date(2026, 10, 1), date(2026, 10, 5), db_session)
    assert rec["approved_leave_days"] == 3
    assert rec["sundays_and_holidays"] == 2
    assert rec["absent_days"] == 0.0

    bal = await calculate_leave_balance_for_employee(emp.employee_id, 2026, db_session)
    assert bal["paid"] == 12  # 15 - 3 = 12


# 10. Multiple employees
@pytest.mark.asyncio
async def test_10_multiple_employees_independent_reconciliation(db_session: AsyncSession):
    admin, emp1 = await _seed_admin_and_employee(db_session, emp_id=2, name="Alice")
    emp2 = Employee(
        employee_id=3,
        employee_code="EMP003",
        name="Bob",
        email="emp3@test.com",
        department="Engineering",
        salary=Decimal("26000.00"),
        role="employee",
        is_active=True,
        joining_date=date(2026, 1, 1),
    )
    db_session.add(emp2)
    db_session.add(Attendance(employee_id=emp1.employee_id, date=date(2026, 10, 1), status=AttendanceStatus.PRESENT))
    db_session.add(Leave(
        employee_id=emp2.employee_id,
        leave_type=LeaveType.CASUAL,
        start_date=date(2026, 10, 1),
        end_date=date(2026, 10, 1),
        approval_status=LeaveStatus.APPROVED,
    ))
    await db_session.commit()

    r1 = await reconcile_employee_period(emp1, date(2026, 10, 1), date(2026, 10, 1), db_session)
    r2 = await reconcile_employee_period(emp2, date(2026, 10, 1), date(2026, 10, 1), db_session)
    assert r1["present_days"] == 1.0 and r1["approved_leave_days"] == 0
    assert r2["present_days"] == 0.0 and r2["approved_leave_days"] == 1


# 11. Half-day attendance
@pytest.mark.asyncio
async def test_11_half_day_attendance_preserved(db_session: AsyncSession):
    _, emp = await _seed_admin_and_employee(db_session)
    db_session.add(Attendance(employee_id=emp.employee_id, date=date(2026, 10, 1), status=AttendanceStatus.HALF_DAY))
    await db_session.commit()

    rec = await reconcile_employee_period(emp, date(2026, 10, 1), date(2026, 10, 1), db_session)
    assert rec["present_days"] == 0.5
    assert rec["absent_days"] == 0.5
    assert rec["half_day_days"] == 1
    assert rec["present_days"] + rec["absent_days"] + rec["approved_leave_days"] == rec["applicable_working_days"]


# 12. Monthly attendance totals
@pytest.mark.asyncio
async def test_12_monthly_attendance_totals_reconcile(db_session: AsyncSession):
    _, emp = await _seed_admin_and_employee(db_session)
    # Oct 2026: 31 days, 4 Sundays (4,11,18,25). Add 1 holiday (Oct 2). Working days = 26.
    db_session.add(Holiday(name="Gandhi Jayanti", date=date(2026, 10, 2), holiday_type="National"))
    # Present on Oct 1, 3, 5 (3 days)
    for d in (date(2026, 10, 1), date(2026, 10, 3), date(2026, 10, 5)):
        db_session.add(Attendance(employee_id=emp.employee_id, date=d, status=AttendanceStatus.PRESENT))
    # Approved leave on Oct 6, 7 (2 days)
    db_session.add(Leave(
        employee_id=emp.employee_id,
        leave_type=LeaveType.CASUAL,
        start_date=date(2026, 10, 6),
        end_date=date(2026, 10, 7),
        approval_status=LeaveStatus.APPROVED,
    ))
    await db_session.commit()

    rec = await reconcile_employee_period(emp, date(2026, 10, 1), date(2026, 10, 31), db_session)
    assert rec["applicable_working_days"] == 26
    assert rec["sundays_and_holidays"] == 5
    assert rec["present_days"] == 3.0
    assert rec["approved_leave_days"] == 2
    assert rec["absent_days"] == 21.0
    assert rec["present_days"] + rec["absent_days"] + rec["approved_leave_days"] == 26.0


# 13. Payroll recalculation (unpaid updated, finalized/paid untouched)
@pytest.mark.asyncio
async def test_13_payroll_recalculation_on_retrospective_leave_and_paid_protection(db_session: AsyncSession):
    admin, emp = await _seed_admin_and_employee(db_session)
    # Oct 2026: 27 working days (no holidays). Mark 26 days present, 1 day absent (Oct 15).
    for day_num in range(1, 32):
        d = date(2026, 10, day_num)
        if d.weekday() == 6:
            continue
        st = AttendanceStatus.ABSENT if day_num == 15 else AttendanceStatus.PRESENT
        db_session.add(Attendance(employee_id=emp.employee_id, date=d, status=st))
    await db_session.commit()

    # Generate unpaid payroll
    payroll = await calculate_employee_payroll(emp, 2026, 10, db_session)
    assert payroll.absent_days == 1
    assert payroll.leave_days == 0
    initial_final = payroll.final_salary

    # Employee applies for leave on Oct 15 and admin approves -> unpaid payroll recalculates!
    leave = Leave(
        employee_id=emp.employee_id,
        leave_type=LeaveType.PAID,
        start_date=date(2026, 10, 15),
        end_date=date(2026, 10, 15),
        approval_status=LeaveStatus.PENDING,
    )
    db_session.add(leave)
    await db_session.commit()
    await db_session.refresh(leave)

    _make_client_overrides(db_session, admin)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.put(f"/api/leave/{leave.leave_id}/approve")).status_code == 200
    finally:
        app.dependency_overrides.clear()

    await db_session.refresh(payroll)
    assert payroll.absent_days == 0
    assert payroll.leave_days == 1
    assert payroll.final_salary > initial_final

    # Now mark payroll as PAID (finalized) and cancel leave -> finalized payroll MUST NOT be modified!
    payroll.is_paid = True
    await db_session.commit()
    paid_salary = payroll.final_salary

    _make_client_overrides(db_session, admin)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.delete(f"/api/leave/{leave.leave_id}")).status_code == 200
    finally:
        app.dependency_overrides.clear()

    await db_session.refresh(payroll)
    assert payroll.final_salary == paid_salary
    assert payroll.leave_days == 1  # untouched because is_paid=True


# 14. Repeated approval requests
@pytest.mark.asyncio
async def test_14_repeated_approval_requests_idempotent(db_session: AsyncSession):
    admin, emp = await _seed_admin_and_employee(db_session)
    leave = Leave(
        employee_id=emp.employee_id,
        leave_type=LeaveType.CASUAL,
        start_date=date(2026, 10, 19),
        end_date=date(2026, 10, 20),
        approval_status=LeaveStatus.PENDING,
    )
    db_session.add(leave)
    await db_session.commit()
    await db_session.refresh(leave)

    _make_client_overrides(db_session, admin)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r1 = await client.put(f"/api/leave/{leave.leave_id}/approve")
            r2 = await client.put(f"/api/leave/{leave.leave_id}/approve")
            assert r1.status_code == 200
            assert r2.status_code == 200
            assert r2.json()["approval_status"] == "approved"
    finally:
        app.dependency_overrides.clear()

    bal = await calculate_leave_balance_for_employee(emp.employee_id, 2026, db_session)
    assert bal["casual"] == 10  # 12 - 2 = 10, never double-deducted


# 15. Leave balance updates & repeated calculations never duplicate
@pytest.mark.asyncio
async def test_15_leave_balance_updates_and_repeated_calculations_no_duplicates(db_session: AsyncSession):
    _, emp = await _seed_admin_and_employee(db_session)
    db_session.add(Leave(
        employee_id=emp.employee_id,
        leave_type=LeaveType.SICK,
        start_date=date(2026, 10, 21),
        end_date=date(2026, 10, 22),
        approval_status=LeaveStatus.APPROVED,
    ))
    await db_session.commit()

    b1 = await calculate_leave_balance_for_employee(emp.employee_id, 2026, db_session)
    b2 = await calculate_leave_balance_for_employee(emp.employee_id, 2026, db_session)
    assert b1 == b2
    assert b1["sick"] == 8  # 10 - 2

    m1 = await get_employee_monthly_metrics(emp, 2026, 10, db_session)
    m2 = await get_employee_monthly_metrics(emp, 2026, 10, db_session)
    assert m1["absent_days"] == m2["absent_days"]
    assert m1["leave_days"] == m2["leave_days"] == 2


@pytest.mark.asyncio
async def test_16_monthly_report_and_my_stats_expose_centralized_reconciliation_fields(db_session: AsyncSession):
    admin, emp = await _seed_admin_and_employee(db_session)
    db_session.add(Holiday(name="Gandhi Jayanti", date=date(2026, 10, 2), holiday_type="National"))
    db_session.add(Attendance(employee_id=emp.employee_id, date=date(2026, 10, 1), status=AttendanceStatus.PRESENT))
    db_session.add(Leave(
        employee_id=emp.employee_id,
        leave_type=LeaveType.CASUAL,
        start_date=date(2026, 10, 5),
        end_date=date(2026, 10, 5),
        approval_status=LeaveStatus.APPROVED,
    ))
    db_session.add(Leave(
        employee_id=emp.employee_id,
        leave_type=LeaveType.SICK,
        start_date=date(2026, 10, 6),
        end_date=date(2026, 10, 6),
        approval_status=LeaveStatus.PENDING,
    ))
    db_session.add(Leave(
        employee_id=emp.employee_id,
        leave_type=LeaveType.CASUAL,
        start_date=date(2026, 10, 7),
        end_date=date(2026, 10, 7),
        approval_status=LeaveStatus.REJECTED,
    ))
    await db_session.commit()

    _make_client_overrides(db_session, admin)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            rep_res = await client.get("/api/reports/attendance/monthly", params={"month": 10, "year": 2026, "employee_id": emp.employee_id})
            assert rep_res.status_code == 200
            rows = rep_res.json()
            assert len(rows) == 1
            row = rows[0]
            assert row["present_days"] == 1.0
            assert row["approved_leave_days"] == 1
            assert row["pending_leave_days"] == 1
            assert row["rejected_leave_days"] == 1
            assert row["sundays_and_holidays"] == 5
    finally:
        app.dependency_overrides.clear()

    _make_client_overrides(db_session, emp)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            st_res = await client.get("/api/attendance/my-stats", params={"month": 10, "year": 2026})
            assert st_res.status_code == 200
            st = st_res.json()
            assert st["present_days"] == 1.0
            assert st["approved_leave_days"] == 1
            assert st["pending_leave_days"] == 1
            assert st["rejected_leave_days"] == 1
            assert st["sundays_and_holidays"] == 5
    finally:
        app.dependency_overrides.clear()
