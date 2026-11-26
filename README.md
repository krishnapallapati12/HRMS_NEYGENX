# NYGENEX HRMS starter

This is the first backend increment: role-based registration and login, company/user approvals, and a company-scoped employee directory. Attendance, leave, and payroll are not implemented yet.

## Roles and registration flow

- **Admin:** created locally with the bootstrap command; public admin registration is disabled.
- **Company:** registers and waits for an admin to approve it.
- **HR and Employee:** register using the approved company's ID and wait for the company account to approve them.
- **HR/Company:** can create and list employee directory records for their own company.

The employee record fields are employee code, name, work email, phone (optional), department, job title, manager name, joining date, and employment status. The sample people and phone numbers shared in chat are not included; use synthetic records for testing.

## Run on Windows

From the project directory, in PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:HRMS_ADMIN_EMAIL = "admin@example.com"
$env:HRMS_ADMIN_PASSWORD = "Use-A-Unique-Local-Password-123!"
python -m app.bootstrap_admin
python -m uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/docs` to try the API. The SQLite database is created as `hrms.sqlite3` in the project directory. Keep the local admin password private and do not use a real company password in a demo.

## Main endpoints

- `POST /auth/register` — company, HR, or employee registration
- `POST /auth/login` — sign in and receive a bearer token
- `POST /auth/logout` and `GET /auth/me`
- `GET /admin/companies` and `PATCH /admin/companies/{company_id}/status`
- `GET /company/registrations` and `PATCH /company/registrations/{user_id}/status`
- `POST /employees` and `GET /employees`

Pass the login token as `Authorization: Bearer <token>` to protected endpoints. Tokens expire after 12 hours and are stored hashed in the database. Passwords are stored as salted PBKDF2-HMAC-SHA256 hashes.

## Tests

```powershell
python -m unittest
```

## Django and Angular development

The Django server serves the Angular website at `/` and the API under `/api/`.

```powershell
python manage.py migrate
Set-Location frontend
npm install
npm run build
Set-Location ..
python manage.py runserver 127.0.0.1:8000
```

Open `http://127.0.0.1:8000/`. To use Angular live reload during development, run the
frontend separately in another terminal:

```powershell
cd frontend
npm start
```

Open `http://localhost:4200`.

The portal supports sign-in and self-registration for company, HR, and employee accounts.
New accounts remain pending until approved. HR and employee registration requires an
active company code, which is shown after company registration and approval.

To create your own secure administrator login, run `python manage.py createsuperuser`
from the project folder and follow the prompts. Then sign in at
`http://127.0.0.1:8000/admin/`. Use **Companies** to approve company registrations
first; company accounts become active automatically. Use **User profiles** to approve
pending HR and employee registrations. The company administrator can also approve
HR/employee requests from the main portal after the company is active.

To remove only the known seeded demo users and records while keeping other registrations
and database tables, run `python manage.py clear_demo_data --confirm`.

Django uses SQLite by default. Set `DJANGO_USE_MYSQL=true` and provide `MYSQL_DATABASE`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_HOST`, and `MYSQL_PORT` to use MySQL 8.
