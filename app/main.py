from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
from contextlib import asynccontextmanager, contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, field_validator


ROOT_DIR = Path(__file__).resolve().parent.parent
DB_PATH = Path(__import__("os").environ.get("HRMS_DB_PATH", ROOT_DIR / "hrms.sqlite3"))
PASSWORD_ITERATIONS = 600_000
SESSION_HOURS = 12
bearer_scheme = HTTPBearer(auto_error=False)


@contextmanager
def get_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database() -> None:
    with get_db() as db:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS companies (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('pending', 'active', 'rejected')),
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                company_id TEXT REFERENCES companies(id),
                full_name TEXT NOT NULL,
                email TEXT NOT NULL COLLATE NOCASE UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('admin', 'company', 'hr', 'employee')),
                status TEXT NOT NULL CHECK (status IN ('pending', 'active', 'rejected')),
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS employees (
                id TEXT PRIMARY KEY,
                company_id TEXT NOT NULL REFERENCES companies(id),
                employee_code TEXT NOT NULL,
                full_name TEXT NOT NULL,
                work_email TEXT NOT NULL,
                phone TEXT,
                department TEXT NOT NULL,
                job_title TEXT NOT NULL,
                manager_name TEXT,
                date_of_joining TEXT NOT NULL,
                employment_status TEXT NOT NULL
                    CHECK (employment_status IN ('Active', 'Probation', 'On leave', 'Resigned')),
                created_at TEXT NOT NULL,
                UNIQUE(company_id, employee_code),
                UNIQUE(company_id, work_email)
            );

            CREATE TABLE IF NOT EXISTS departments (
                id TEXT PRIMARY KEY,
                company_id TEXT NOT NULL REFERENCES companies(id),
                name TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(company_id, name)
            );

            CREATE TABLE IF NOT EXISTS designations (
                id TEXT PRIMARY KEY,
                company_id TEXT NOT NULL REFERENCES companies(id),
                title TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(company_id, title)
            );

            CREATE TABLE IF NOT EXISTS holidays (
                id TEXT PRIMARY KEY,
                company_id TEXT NOT NULL REFERENCES companies(id),
                name TEXT NOT NULL,
                holiday_date TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(company_id, holiday_date, name)
            );

            CREATE TABLE IF NOT EXISTS attendance (
                id TEXT PRIMARY KEY,
                company_id TEXT NOT NULL REFERENCES companies(id),
                employee_code TEXT NOT NULL,
                attendance_date TEXT NOT NULL,
                check_in TEXT,
                check_out TEXT,
                status TEXT NOT NULL CHECK (status IN ('Present', 'Absent', 'Remote', 'Half day')),
                created_at TEXT NOT NULL,
                UNIQUE(company_id, employee_code, attendance_date),
                FOREIGN KEY(company_id, employee_code)
                    REFERENCES employees(company_id, employee_code)
            );

            CREATE TABLE IF NOT EXISTS leave_requests (
                id TEXT PRIMARY KEY,
                company_id TEXT NOT NULL REFERENCES companies(id),
                employee_email TEXT NOT NULL,
                employee_name TEXT NOT NULL,
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                reason TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('Pending', 'Approved', 'Rejected')),
                reviewed_by TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS payslips (
                id TEXT PRIMARY KEY,
                company_id TEXT NOT NULL REFERENCES companies(id),
                employee_email TEXT NOT NULL,
                pay_period TEXT NOT NULL,
                gross_pay TEXT NOT NULL,
                deductions TEXT NOT NULL,
                net_pay TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(company_id, employee_email, pay_period)
            );
            """
        )


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS)
    return f"{salt.hex()}:{digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt_hex, digest_hex = stored_hash.split(":", 1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except ValueError:
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS)
    return secrets.compare_digest(actual, expected)


def public_user(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "company_id": row["company_id"],
        "full_name": row["full_name"],
        "email": row["email"],
        "role": row["role"],
        "status": row["status"],
        "created_at": row["created_at"],
    }


class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=12, max_length=128)
    role: Literal["company", "hr", "employee"]
    company_name: str | None = Field(default=None, min_length=2, max_length=160)
    company_id: str | None = None

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized):
            raise ValueError("Enter a valid email address")
        return normalized

    @field_validator("full_name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        return value.strip()


class LoginRequest(BaseModel):
    email: str
    password: str

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().lower()


class UserStatusRequest(BaseModel):
    status: Literal["active", "rejected"]


class EmployeeCreateRequest(BaseModel):
    employee_code: str = Field(min_length=1, max_length=40)
    full_name: str = Field(min_length=2, max_length=120)
    work_email: str = Field(min_length=3, max_length=254)
    phone: str | None = Field(default=None, max_length=32)
    department: str = Field(min_length=1, max_length=100)
    job_title: str = Field(min_length=1, max_length=120)
    manager_name: str | None = Field(default=None, max_length=120)
    date_of_joining: date
    employment_status: Literal["Active", "Probation", "On leave", "Resigned"] = "Active"

    @field_validator("work_email")
    @classmethod
    def normalize_work_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized):
            raise ValueError("Enter a valid work email address")
        return normalized


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_database()
    yield


app = FastAPI(
    title="NYGENEX HRMS API",
    description="Starter API for role-based HRMS registration, approvals, and employee records.",
    version="0.1.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type"],
)


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> dict:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sign in to continue")

    token_hash = hashlib.sha256(credentials.credentials.encode("utf-8")).hexdigest()
    with get_db() as db:
        row = db.execute(
            """
            SELECT users.* FROM sessions
            JOIN users ON users.id = sessions.user_id
            WHERE sessions.token_hash = ? AND sessions.expires_at > ?
            """,
            (token_hash, now_utc().isoformat()),
        ).fetchone()

    if row is None or row["status"] != "active":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session is invalid or expired")
    return public_user(row)


CurrentUser = Annotated[dict, Depends(get_current_user)]


def require_roles(*roles: str):
    def dependency(user: CurrentUser) -> dict:
        if user["role"] not in roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not have permission")
        return user

    return dependency


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/auth/register", status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest) -> dict:
    if payload.role == "company":
        if not payload.company_name or payload.company_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Company registration requires company_name and must not include company_id",
            )
        company_id = str(uuid4())
        company_status = "pending"
    else:
        if payload.company_id is None or payload.company_name is not None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="HR and employee registration require company_id only",
            )
        company_id = payload.company_id
        company_status = None

    user_id = str(uuid4())
    created_at = now_utc().isoformat()
    with get_db() as db:
        if payload.role == "company":
            db.execute(
                "INSERT INTO companies (id, name, status, created_at) VALUES (?, ?, ?, ?)",
                (company_id, payload.company_name.strip(), company_status, created_at),
            )
        else:
            company = db.execute(
                "SELECT status FROM companies WHERE id = ?",
                (company_id,),
            ).fetchone()
            if company is None or company["status"] != "active":
                raise HTTPException(status_code=400, detail="Company is not available for registration")

        try:
            db.execute(
                """
                INSERT INTO users
                    (id, company_id, full_name, email, password_hash, role, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    user_id,
                    company_id,
                    payload.full_name.strip(),
                    payload.email,
                    hash_password(payload.password),
                    payload.role,
                    created_at,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="An account with that email already exists") from exc

        user = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()

    return {
        "user": public_user(user),
        "message": "Registration submitted. An administrator or company approver must approve the account.",
    }


@app.post("/auth/login")
def login(payload: LoginRequest) -> dict:
    with get_db() as db:
        user = db.execute(
            "SELECT * FROM users WHERE email = ?",
            (payload.email,),
        ).fetchone()
        if user is None or not verify_password(payload.password, user["password_hash"]):
            raise HTTPException(status_code=401, detail="Email or password is incorrect")
        if user["status"] != "active":
            raise HTTPException(status_code=403, detail=f"Account is {user['status']} and cannot sign in")

        token = secrets.token_urlsafe(32)
        expires_at = (now_utc() + timedelta(hours=SESSION_HOURS)).isoformat()
        db.execute(
            "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
            (hashlib.sha256(token.encode("utf-8")).hexdigest(), user["id"], expires_at),
        )

    return {"access_token": token, "token_type": "bearer", "expires_at": expires_at, "user": public_user(user)}


@app.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> Response:
    if credentials is not None:
        token_hash = hashlib.sha256(credentials.credentials.encode("utf-8")).hexdigest()
        with get_db() as db:
            db.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/auth/me")
def who_am_i(user: CurrentUser) -> dict:
    return {"user": user}


@app.get("/admin/companies")
def list_companies(
    admin: Annotated[dict, Depends(require_roles("admin"))],
    company_status: Literal["pending", "active", "rejected"] = "pending",
) -> dict:
    del admin
    with get_db() as db:
        rows = db.execute(
            """
            SELECT companies.*, users.full_name AS contact_name, users.email AS contact_email
            FROM companies JOIN users
                ON users.company_id = companies.id AND users.role = 'company'
            WHERE companies.status = ?
            ORDER BY companies.created_at
            """,
            (company_status,),
        ).fetchall()
    return {
        "companies": [
            {
                "id": row["id"],
                "name": row["name"],
                "status": row["status"],
                "contact_name": row["contact_name"],
                "contact_email": row["contact_email"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]
    }


@app.patch("/admin/companies/{company_id}/status")
def set_company_status(
    company_id: str,
    payload: UserStatusRequest,
    admin: Annotated[dict, Depends(require_roles("admin"))],
) -> dict:
    del admin
    with get_db() as db:
        company = db.execute("SELECT id FROM companies WHERE id = ?", (company_id,)).fetchone()
        if company is None:
            raise HTTPException(status_code=404, detail="Company not found")
        db.execute("UPDATE companies SET status = ? WHERE id = ?", (payload.status, company_id))
        db.execute(
            "UPDATE users SET status = ? WHERE company_id = ? AND role = 'company'",
            (payload.status, company_id),
        )
    return {"company_id": company_id, "status": payload.status}


@app.get("/company/registrations")
def list_registrations(
    company_user: Annotated[dict, Depends(require_roles("company"))],
    user_status: Literal["pending", "active", "rejected"] = "pending",
) -> dict:
    with get_db() as db:
        rows = db.execute(
            """
            SELECT * FROM users
            WHERE company_id = ? AND role IN ('hr', 'employee') AND status = ?
            ORDER BY created_at
            """,
            (company_user["company_id"], user_status),
        ).fetchall()
    return {"users": [public_user(row) for row in rows]}


@app.patch("/company/registrations/{user_id}/status")
def set_registration_status(
    user_id: str,
    payload: UserStatusRequest,
    company_user: Annotated[dict, Depends(require_roles("company"))],
) -> dict:
    with get_db() as db:
        target = db.execute(
            """
            SELECT * FROM users
            WHERE id = ? AND company_id = ? AND role IN ('hr', 'employee')
            """,
            (user_id, company_user["company_id"]),
        ).fetchone()
        if target is None:
            raise HTTPException(status_code=404, detail="Registration not found in your company")
        db.execute("UPDATE users SET status = ? WHERE id = ?", (payload.status, user_id))
        updated = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return {"user": public_user(updated)}


@app.post("/employees", status_code=status.HTTP_201_CREATED)
def create_employee(
    payload: EmployeeCreateRequest,
    operator: Annotated[dict, Depends(require_roles("company", "hr"))],
) -> dict:
    employee_id = str(uuid4())
    created_at = now_utc().isoformat()
    with get_db() as db:
        try:
            db.execute(
                """
                INSERT INTO employees (
                    id, company_id, employee_code, full_name, work_email, phone,
                    department, job_title, manager_name, date_of_joining,
                    employment_status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    employee_id,
                    operator["company_id"],
                    payload.employee_code.strip(),
                    payload.full_name.strip(),
                    payload.work_email,
                    payload.phone,
                    payload.department.strip(),
                    payload.job_title.strip(),
                    payload.manager_name.strip() if payload.manager_name else None,
                    payload.date_of_joining.isoformat(),
                    payload.employment_status,
                    created_at,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(
                status_code=409,
                detail="Employee code or work email already exists in this company",
            ) from exc
        employee = db.execute("SELECT * FROM employees WHERE id = ?", (employee_id,)).fetchone()
    return {"employee": dict(employee)}


@app.get("/employees")
def list_employees(operator: Annotated[dict, Depends(require_roles("company", "hr"))]) -> dict:
    with get_db() as db:
        rows = db.execute(
            "SELECT * FROM employees WHERE company_id = ? ORDER BY employee_code",
            (operator["company_id"],),
        ).fetchall()
    return {"employees": [dict(row) for row in rows]}


from app.modules import router as modules_router

app.include_router(modules_router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=True)
