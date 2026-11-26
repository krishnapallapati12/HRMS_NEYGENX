from __future__ import annotations

import sqlite3
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

if __name__ == "__main__":
    print("Run this module through the FastAPI app: python -m uvicorn app.main:app --reload")
    raise SystemExit(0)

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator, model_validator

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.main import CurrentUser, get_db, now_utc, require_roles


router = APIRouter()


def ensure_company(user: dict) -> str:
    company_id = user.get("company_id")
    if not company_id:
        raise HTTPException(status_code=400, detail="This account is not linked to a company")
    return company_id


def validate_email(value: str) -> str:
    normalized = value.strip().lower()
    if "@" not in normalized or "." not in normalized.rsplit("@", 1)[-1]:
        raise ValueError("Enter a valid email address")
    return normalized


class NameRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        return value.strip()


class DesignationRequest(BaseModel):
    title: str = Field(min_length=1, max_length=120)

    @field_validator("title")
    @classmethod
    def trim_title(cls, value: str) -> str:
        return value.strip()


class HolidayRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    holiday_date: date

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        return value.strip()


class AttendanceRequest(BaseModel):
    employee_code: str = Field(min_length=1, max_length=40)
    attendance_date: date
    check_in: str | None = None
    check_out: str | None = None
    status: Literal["Present", "Absent", "Remote", "Half day"] = "Present"


class LeaveRequest(BaseModel):
    start_date: date
    end_date: date
    reason: str = Field(min_length=3, max_length=500)

    @model_validator(mode="after")
    def validate_date_range(self):
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        return self


class LeaveDecision(BaseModel):
    status: Literal["Approved", "Rejected"]


class PayslipRequest(BaseModel):
    employee_email: str
    pay_period: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    gross_pay: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    deductions: Decimal = Field(ge=0, max_digits=12, decimal_places=2)

    @field_validator("employee_email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return validate_email(value)

    @model_validator(mode="after")
    def calculate_net_pay(self):
        if self.deductions > self.gross_pay:
            raise ValueError("deductions cannot exceed gross_pay")
        return self


def create_named_record(table: str, column: str, value: str, company_id: str) -> dict:
    record_id = str(uuid4())
    with get_db() as db:
        try:
            db.execute(
                f"INSERT INTO {table} (id, company_id, {column}, created_at) VALUES (?, ?, ?, ?)",
                (record_id, company_id, value, now_utc().isoformat()),
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="That record already exists") from exc
        record = db.execute(f"SELECT * FROM {table} WHERE id = ?", (record_id,)).fetchone()
    return dict(record)


def list_named_records(table: str, company_id: str) -> list[dict]:
    with get_db() as db:
        rows = db.execute(
            f"SELECT * FROM {table} WHERE company_id = ? ORDER BY created_at",
            (company_id,),
        ).fetchall()
    return [dict(row) for row in rows]


@router.get("/departments")
def list_departments(user: Annotated[dict, Depends(require_roles("company", "hr"))]) -> dict:
    return {"departments": list_named_records("departments", ensure_company(user))}


@router.post("/departments", status_code=status.HTTP_201_CREATED)
def create_department(
    payload: NameRequest,
    user: Annotated[dict, Depends(require_roles("company", "hr"))],
) -> dict:
    return {"department": create_named_record("departments", "name", payload.name, ensure_company(user))}


@router.get("/designations")
def list_designations(user: Annotated[dict, Depends(require_roles("company", "hr"))]) -> dict:
    return {"designations": list_named_records("designations", ensure_company(user))}


@router.post("/designations", status_code=status.HTTP_201_CREATED)
def create_designation(
    payload: DesignationRequest,
    user: Annotated[dict, Depends(require_roles("company", "hr"))],
) -> dict:
    return {
        "designation": create_named_record("designations", "title", payload.title, ensure_company(user))
    }


@router.get("/holidays")
def list_holidays(user: CurrentUser) -> dict:
    company_id = ensure_company(user)
    with get_db() as db:
        rows = db.execute(
            "SELECT * FROM holidays WHERE company_id = ? ORDER BY holiday_date",
            (company_id,),
        ).fetchall()
    return {"holidays": [dict(row) for row in rows]}


@router.post("/holidays", status_code=status.HTTP_201_CREATED)
def create_holiday(
    payload: HolidayRequest,
    user: Annotated[dict, Depends(require_roles("company", "hr"))],
) -> dict:
    holiday_id = str(uuid4())
    with get_db() as db:
        try:
            db.execute(
                """
                INSERT INTO holidays (id, company_id, name, holiday_date, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    holiday_id,
                    ensure_company(user),
                    payload.name,
                    payload.holiday_date.isoformat(),
                    now_utc().isoformat(),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="That holiday is already recorded") from exc
        holiday = db.execute("SELECT * FROM holidays WHERE id = ?", (holiday_id,)).fetchone()
    return {"holiday": dict(holiday)}


@router.get("/attendance")
def list_attendance(
    user: Annotated[dict, Depends(require_roles("company", "hr"))],
    attendance_date: date | None = None,
) -> dict:
    query = "SELECT * FROM attendance WHERE company_id = ?"
    parameters: list[str] = [ensure_company(user)]
    if attendance_date is not None:
        query += " AND attendance_date = ?"
        parameters.append(attendance_date.isoformat())
    query += " ORDER BY attendance_date DESC, employee_code"
    with get_db() as db:
        rows = db.execute(query, parameters).fetchall()
    return {"attendance": [dict(row) for row in rows]}


@router.post("/attendance", status_code=status.HTTP_201_CREATED)
def record_attendance(
    payload: AttendanceRequest,
    user: Annotated[dict, Depends(require_roles("company", "hr"))],
) -> dict:
    attendance_id = str(uuid4())
    with get_db() as db:
        try:
            db.execute(
                """
                INSERT INTO attendance
                    (id, company_id, employee_code, attendance_date, check_in, check_out, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    attendance_id,
                    ensure_company(user),
                    payload.employee_code.strip(),
                    payload.attendance_date.isoformat(),
                    payload.check_in,
                    payload.check_out,
                    payload.status,
                    now_utc().isoformat(),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(
                status_code=409,
                detail="Attendance already exists for that employee and date, or employee code is unknown",
            ) from exc
        record = db.execute("SELECT * FROM attendance WHERE id = ?", (attendance_id,)).fetchone()
    return {"attendance": dict(record)}


@router.post("/leave-requests", status_code=status.HTTP_201_CREATED)
def request_leave(payload: LeaveRequest, user: CurrentUser) -> dict:
    company_id = ensure_company(user)
    leave_id = str(uuid4())
    with get_db() as db:
        if user["role"] == "employee":
            employee = db.execute(
                "SELECT employee_code FROM employees WHERE company_id = ? AND work_email = ?",
                (company_id, user["email"]),
            ).fetchone()
            if employee is None:
                raise HTTPException(status_code=403, detail="Your account is not linked to an employee record")
        elif user["role"] not in {"company", "hr"}:
            raise HTTPException(status_code=403, detail="You do not have permission")

        db.execute(
            """
            INSERT INTO leave_requests
                (id, company_id, employee_email, employee_name, start_date, end_date, reason, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'Pending', ?)
            """,
            (
                leave_id,
                company_id,
                user["email"],
                user["full_name"],
                payload.start_date.isoformat(),
                payload.end_date.isoformat(),
                payload.reason.strip(),
                now_utc().isoformat(),
            ),
        )
        leave = db.execute("SELECT * FROM leave_requests WHERE id = ?", (leave_id,)).fetchone()
    return {"leave_request": dict(leave)}


@router.get("/leave-requests")
def list_leave_requests(user: CurrentUser) -> dict:
    company_id = ensure_company(user)
    with get_db() as db:
        if user["role"] in {"company", "hr"}:
            rows = db.execute(
                "SELECT * FROM leave_requests WHERE company_id = ? ORDER BY created_at DESC",
                (company_id,),
            ).fetchall()
        elif user["role"] == "employee":
            rows = db.execute(
                """
                SELECT * FROM leave_requests
                WHERE company_id = ? AND employee_email = ?
                ORDER BY created_at DESC
                """,
                (company_id, user["email"]),
            ).fetchall()
        else:
            raise HTTPException(status_code=403, detail="You do not have permission")
    return {"leave_requests": [dict(row) for row in rows]}


@router.patch("/leave-requests/{leave_id}")
def decide_leave(
    leave_id: str,
    payload: LeaveDecision,
    user: Annotated[dict, Depends(require_roles("company", "hr"))],
) -> dict:
    with get_db() as db:
        leave = db.execute(
            "SELECT * FROM leave_requests WHERE id = ? AND company_id = ?",
            (leave_id, ensure_company(user)),
        ).fetchone()
        if leave is None:
            raise HTTPException(status_code=404, detail="Leave request not found")
        if leave["status"] != "Pending":
            raise HTTPException(status_code=409, detail="Only pending leave requests can be decided")
        db.execute(
            "UPDATE leave_requests SET status = ?, reviewed_by = ? WHERE id = ?",
            (payload.status, user["email"], leave_id),
        )
        updated = db.execute("SELECT * FROM leave_requests WHERE id = ?", (leave_id,)).fetchone()
    return {"leave_request": dict(updated)}


@router.get("/payslips")
def list_payslips(user: CurrentUser) -> dict:
    company_id = ensure_company(user)
    with get_db() as db:
        if user["role"] in {"company", "hr"}:
            rows = db.execute(
                "SELECT * FROM payslips WHERE company_id = ? ORDER BY pay_period DESC",
                (company_id,),
            ).fetchall()
        elif user["role"] == "employee":
            rows = db.execute(
                """
                SELECT * FROM payslips
                WHERE company_id = ? AND employee_email = ?
                ORDER BY pay_period DESC
                """,
                (company_id, user["email"]),
            ).fetchall()
        else:
            raise HTTPException(status_code=403, detail="You do not have permission")
    return {"payslips": [dict(row) for row in rows]}


@router.post("/payslips", status_code=status.HTTP_201_CREATED)
def create_payslip(
    payload: PayslipRequest,
    user: Annotated[dict, Depends(require_roles("company", "hr"))],
) -> dict:
    net_pay = payload.gross_pay - payload.deductions
    payslip_id = str(uuid4())
    with get_db() as db:
        employee = db.execute(
            "SELECT id FROM employees WHERE company_id = ? AND work_email = ?",
            (ensure_company(user), payload.employee_email),
        ).fetchone()
        if employee is None:
            raise HTTPException(status_code=404, detail="Employee work email not found")
        try:
            db.execute(
                """
                INSERT INTO payslips
                    (id, company_id, employee_email, pay_period, gross_pay, deductions, net_pay, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payslip_id,
                    ensure_company(user),
                    payload.employee_email,
                    payload.pay_period,
                    str(payload.gross_pay),
                    str(payload.deductions),
                    str(net_pay),
                    now_utc().isoformat(),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="A payslip already exists for that employee and period") from exc
        payslip = db.execute("SELECT * FROM payslips WHERE id = ?", (payslip_id,)).fetchone()
    return {"payslip": dict(payslip)}
