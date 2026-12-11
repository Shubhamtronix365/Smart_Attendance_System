import enum
from datetime import datetime
from sqlalchemy import Column, Integer, ForeignKey, Date, DateTime, Numeric, String, Enum, UniqueConstraint
from sqlalchemy.orm import relationship
from server.database.connection import Base

class AttendanceStatus(str, enum.Enum):
    PRESENT = "present"
    ABSENT = "absent"
    LATE = "late"
    HALF_DAY = "half_day"
    LEAVE = "leave"
    WFH = "wfh"
    HOLIDAY = "holiday"
    WEEKLY_OFF = "weekly_off"

class Attendance(Base):
    __tablename__ = "attendance"
    __table_args__ = (
        UniqueConstraint("employee_id", "date", name="uq_attendance_employee_date"),
    )

    attendance_id = Column(Integer, primary_key=True, autoincrement=True)
    employee_id = Column(Integer, ForeignKey("employees.employee_id", ondelete="CASCADE"), nullable=False)
    date = Column(Date, nullable=False)
    check_in = Column(DateTime, nullable=True)
    check_out = Column(DateTime, nullable=True)
    working_hours = Column(Numeric(4, 2), nullable=True)
    overtime_hours = Column(Numeric(4, 2), default=0)
    late_minutes = Column(Integer, default=0, nullable=True)  # Minutes late past 9:00 AM standard shift start
    status = Column(
        Enum(AttendanceStatus, name="attendance_status", values_callable=lambda x: [e.value for e in x]),
        default=AttendanceStatus.ABSENT,
        nullable=False
    )

    source = Column(String(20), default="biometric")  # "biometric" | "manual"
    punches = Column(String, default="[]", nullable=True)  # JSON array of session intervals [{"in": "...", "out": "...", "hours": ...}]
    checkout_count = Column(Integer, default=0, nullable=True)  # Total completed checkouts in this workday
    created_at = Column(DateTime, default=datetime.utcnow)

    employee = relationship("Employee", back_populates="attendances")
    amendments = relationship("LateAmendment", back_populates="attendance", cascade="all, delete-orphan")
