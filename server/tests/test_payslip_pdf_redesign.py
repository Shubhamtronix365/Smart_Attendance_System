import json
from io import BytesIO
from datetime import date, datetime
from decimal import Decimal
import pytest
import pytest_asyncio
from pypdf import PdfReader
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from server.database.connection import Base, get_db
from server.main import app
from server.models import Employee, Payroll
from server.dependencies.auth import get_current_user
from server.services.pdf_service import generate_payslip_pdf


def _extract_pdf_info(pdf_bytes: bytes):
    reader = PdfReader(BytesIO(pdf_bytes))
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    first_page = reader.pages[0]
    width = float(first_page.mediabox.width)
    height = float(first_page.mediabox.height)
    return reader, text, width, height


def _make_employee(**kwargs) -> Employee:
    defaults = dict(
        employee_id=18,
        employee_code="EMP018",
        name="Vaishnavi Rajendra Japkar",
        email="vaishnavi@company.com",
        phone="+91-9876543210",
        department="Engineering",
        designation="Software Engineer",
        salary=Decimal("25000.00"),
        joining_date=date(2026, 10, 2),
        is_active=True,
        is_billable=True,
        role="employee",
    )
    defaults.update(kwargs)
    return Employee(**defaults)


def _make_payroll(employee_id: int = 18, **kwargs) -> Payroll:
    defaults = dict(
        payroll_id=101,
        employee_id=employee_id,
        month=10,
        year=2026,
        working_days=25,
        present_days=20,
        absent_days=2,
        late_days=1,
        leave_days=3,
        overtime_hours=Decimal("4.00"),
        payable_ot_hours=Decimal("4.00"),
        basic_salary=Decimal("25000.00"),
        absent_rate=Decimal("1000.00"),
        late_rate=Decimal("200.00"),
        ot_rate=Decimal("125.00"),
        overtime_pay=Decimal("500.00"),
        late_deduction=Decimal("200.00"),
        absent_deduction=Decimal("5000.00"),
        reimbursement_amount=Decimal("1000.00"),
        advance_recovered=Decimal("500.00"),
        advance_balance_remaining=Decimal("0.00"),
        deductions=Decimal("5700.00"),
        bonus=Decimal("1500.00"),
        remarks="October 2026 finalized payroll",
        final_salary=Decimal("22300.00"),
        is_paid=True,
        approved_at=datetime(2026, 11, 1, 10, 30),
        generated_at=datetime(2026, 11, 1, 10, 30),
        calculation_snapshot=json.dumps({
            "expected_working_days": 25,
            "present_days": 20.0,
            "absent_days": 2,
            "uncovered_absent_days": 2.0,
            "approved_unpaid_leave_days": 3,
            "approved_paid_leave_days": 0,
            "actual_working_days": 20.0,
            "absence_deduction": 2000.0,
            "unpaid_leave_deduction": 3000.0,
        }),
    )
    defaults.update(kwargs)
    return Payroll(**defaults)


# 1, 6, 7, 8, 11, 13, 15: Full payslip content, A4 portrait, separate On Leave & Absent, separate deductions, Net Salary
def test_payslip_a4_portrait_and_separated_attendance_and_deductions():
    emp = _make_employee()
    pay = _make_payroll()
    pdf_bytes = generate_payslip_pdf(pay, emp)
    assert pdf_bytes.startswith(b"%PDF")

    _, text, width, height = _extract_pdf_info(pdf_bytes)
    # A4 portrait ~ 595 x 842 pt
    assert 590 <= width <= 600
    assert 835 <= height <= 850

    # Header & Period
    assert "SALARY SLIP" in text.upper() or "PAYSLIP" in text.upper()
    assert "October 2026" in text
    assert "01 Oct 2026" in text
    assert "31 Oct 2026" in text
    assert "PAY-2026-10-0101" in text

    # Employee Info
    assert "Vaishnavi Rajendra Japkar" in text
    assert "EMP018" in text
    assert "Engineering" in text
    assert "Software Engineer" in text

    # Separated Attendance Summary (25 working, 20 present, 3 on leave, 2 absent, 20 payable)
    assert "Total Working Days" in text
    assert "Present Days" in text
    assert "On Leave Days" in text
    assert "Absent Days" in text
    assert "Payable Days" in text

    # Separate Deductions
    assert "Absent Days Deduction" in text
    assert "Unpaid Leave Deduction" in text
    assert "2,000.00" in text
    assert "3,000.00" in text

    # Net Salary & Status
    assert "22,300.00" in text
    assert "PAID" in text


# 2, 3, 4, 5: Zero deductions employee
def test_payslip_zero_deductions_and_no_optional_fields():
    emp = _make_employee(
        employee_id=25,
        employee_code="EMP025",
        name="Minimal User",
        phone=None,
        department=None,
        designation=None,
        joining_date=None,
    )
    pay = _make_payroll(
        employee_id=25,
        payroll_id=205,
        month=11,
        year=2026,
        working_days=25,
        present_days=25,
        absent_days=0,
        late_days=0,
        leave_days=0,
        overtime_hours=Decimal("0.00"),
        payable_ot_hours=Decimal("0.00"),
        basic_salary=Decimal("30000.00"),
        overtime_pay=Decimal("0.00"),
        late_deduction=Decimal("0.00"),
        absent_deduction=Decimal("0.00"),
        reimbursement_amount=Decimal("0.00"),
        advance_recovered=Decimal("0.00"),
        deductions=Decimal("0.00"),
        bonus=Decimal("0.00"),
        final_salary=Decimal("30000.00"),
        is_paid=False,
        approved_at=None,
        calculation_snapshot=None,
    )
    pdf_bytes = generate_payslip_pdf(pay, emp)
    _, text, _, _ = _extract_pdf_info(pdf_bytes)
    assert "Minimal User" in text
    assert "EMP025" in text
    assert "30,000.00" in text
    assert "PENDING" in text
    assert "No deductions" in text


# 10: Long employee name and department name without clipping/error
def test_payslip_long_names_and_departments():
    emp = _make_employee(
        name="Alexandria Bartholomew-Montgomery-Chattopadhyay",
        department="Global Enterprise Infrastructure & Cloud Platform Reliability Engineering",
        designation="Principal Staff Site Reliability & Distributed Systems Architect",
    )
    pay = _make_payroll()
    pdf_bytes = generate_payslip_pdf(pay, emp)
    _, text, _, _ = _extract_pdf_info(pdf_bytes)
    assert "Alexandria Bartholomew" in text
    assert "Global Enterprise Infrastructure" in text


# 14: Multi-page support with many dynamic salary/deduction components
def test_payslip_multipage_many_components():
    emp = _make_employee()
    extra_earnings = [{"name": f"Special Project Allowance #{i}", "amount": 500.0} for i in range(1, 22)]
    extra_deductions = [{"name": f"Custom Recovery Item #{i}", "amount": 100.0} for i in range(1, 22)]
    pay = _make_payroll(
        calculation_snapshot=json.dumps({
            "expected_working_days": 25,
            "present_days": 20.0,
            "absent_days": 2,
            "approved_unpaid_leave_days": 3,
            "actual_working_days": 20.0,
            "absence_deduction": 2000.0,
            "unpaid_leave_deduction": 3000.0,
            "earning_components": extra_earnings,
            "deduction_components": extra_deductions,
        })
    )
    pdf_bytes = generate_payslip_pdf(pay, emp)
    reader, text, _, _ = _extract_pdf_info(pdf_bytes)
    assert len(reader.pages) >= 2
    assert "Special Project Allowance #21" in text
    assert "Custom Recovery Item #21" in text


# 12 & 13: API endpoint /api/payroll/payslip/{id} returns redesigned PDF and proper filename
@pytest.mark.asyncio
async def test_payslip_endpoint_returns_a4_pdf_with_standard_filename():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with session_maker() as db:
        emp = _make_employee(employee_id=18, employee_code="EMP018")
        pay = _make_payroll(employee_id=18, payroll_id=301, month=10, year=2026)
        db.add(emp)
        db.add(pay)
        await db.commit()

        async def _get_db():
            yield db

        async def _get_user():
            return emp

        app.dependency_overrides[get_db] = _get_db
        app.dependency_overrides[get_current_user] = _get_user
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                res = await client.get("/api/payroll/payslip/301")
                assert res.status_code == 200
                assert res.headers["content-type"] == "application/pdf"
                cd = res.headers.get("content-disposition", "")
                assert "Payslip_EMP018_October_2026.pdf" in cd
                _, text, width, height = _extract_pdf_info(res.content)
                assert 590 <= width <= 600
                assert "22,300.00" in text
        finally:
            app.dependency_overrides.clear()

    await engine.dispose()
