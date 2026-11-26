import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

import app.main as hrms


PASSWORD = "ExampleStrongPass123!"


class HrmsApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = TemporaryDirectory()
        hrms.DB_PATH = Path(self.temp_dir.name) / "test.sqlite3"
        self.client = TestClient(hrms.app)
        self.client.__enter__()
        self.admin_id = self._create_admin()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp_dir.cleanup()

    def _create_admin(self):
        admin_id = "test-admin"
        with hrms.get_db() as db:
            db.execute(
                """
                INSERT INTO users
                    (id, company_id, full_name, email, password_hash, role, status, created_at)
                VALUES (?, NULL, ?, ?, ?, 'admin', 'active', ?)
                """,
                (
                    admin_id,
                    "Test Admin",
                    "admin@example.com",
                    hrms.hash_password(PASSWORD),
                    hrms.now_utc().isoformat(),
                ),
            )
        return admin_id

    def _register_company_and_approve(self):
        response = self.client.post(
            "/auth/register",
            json={
                "full_name": "Company Contact",
                "email": "company@example.com",
                "password": PASSWORD,
                "role": "company",
                "company_name": "Example Company",
            },
        )
        self.assertEqual(response.status_code, 201)
        company_id = response.json()["user"]["company_id"]
        self.assertEqual(response.json()["user"]["status"], "pending")
        self.assertEqual(
            self.client.post(
                "/auth/login",
                json={"email": "company@example.com", "password": PASSWORD},
            ).status_code,
            403,
        )

        admin_login = self.client.post(
            "/auth/login",
            json={"email": "admin@example.com", "password": PASSWORD},
        )
        admin_token = admin_login.json()["access_token"]
        approved = self.client.patch(
            f"/admin/companies/{company_id}/status",
            json={"status": "active"},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        self.assertEqual(approved.status_code, 200)
        return company_id

    def test_company_hr_employee_registration_approval_and_login(self):
        company_id = self._register_company_and_approve()
        company_login = self.client.post(
            "/auth/login",
            json={"email": "company@example.com", "password": PASSWORD},
        )
        company_token = company_login.json()["access_token"]
        company_headers = {"Authorization": f"Bearer {company_token}"}

        for role, name, email in (
            ("hr", "HR Sample", "hr@example.com"),
            ("employee", "Employee Sample", "employee@example.com"),
        ):
            registration = self.client.post(
                "/auth/register",
                json={
                    "full_name": name,
                    "email": email,
                    "password": PASSWORD,
                    "role": role,
                    "company_id": company_id,
                },
            )
            self.assertEqual(registration.status_code, 201)
            user_id = registration.json()["user"]["id"]
            self.assertEqual(registration.json()["user"]["status"], "pending")
            approval = self.client.patch(
                f"/company/registrations/{user_id}/status",
                json={"status": "active"},
                headers=company_headers,
            )
            self.assertEqual(approval.status_code, 200)
            login = self.client.post(
                "/auth/login",
                json={"email": email, "password": PASSWORD},
            )
            self.assertEqual(login.status_code, 200)
            self.assertEqual(login.json()["user"]["role"], role)

    def test_admin_cannot_register_through_public_endpoint(self):
        response = self.client.post(
            "/auth/register",
            json={
                "full_name": "Public Admin",
                "email": "public-admin@example.com",
                "password": PASSWORD,
                "role": "admin",
            },
        )
        self.assertEqual(response.status_code, 422)

    def test_hr_can_create_and_list_company_employee_records(self):
        company_id = self._register_company_and_approve()
        registration = self.client.post(
            "/auth/register",
            json={
                "full_name": "HR Sample",
                "email": "hr@example.com",
                "password": PASSWORD,
                "role": "hr",
                "company_id": company_id,
            },
        )
        user_id = registration.json()["user"]["id"]
        company_login = self.client.post(
            "/auth/login",
            json={"email": "company@example.com", "password": PASSWORD},
        )
        company_headers = {
            "Authorization": f"Bearer {company_login.json()['access_token']}"
        }
        self.client.patch(
            f"/company/registrations/{user_id}/status",
            json={"status": "active"},
            headers=company_headers,
        )
        hr_login = self.client.post(
            "/auth/login",
            json={"email": "hr@example.com", "password": PASSWORD},
        )
        hr_headers = {"Authorization": f"Bearer {hr_login.json()['access_token']}"}

        created = self.client.post(
            "/employees",
            headers=hr_headers,
            json={
                "employee_code": "EMP001",
                "full_name": "Fictional Person",
                "work_email": "fictional@example.com",
                "phone": None,
                "department": "Engineering",
                "job_title": "Developer",
                "manager_name": "Example Manager",
                "date_of_joining": "2025-01-15",
                "employment_status": "Active",
            },
        )
        self.assertEqual(created.status_code, 201)
        employees = self.client.get("/employees", headers=hr_headers)
        self.assertEqual(employees.status_code, 200)
        self.assertEqual(employees.json()["employees"][0]["employee_code"], "EMP001")

    def test_company_cannot_approve_another_company_user(self):
        company_id = self._register_company_and_approve()
        other_company = self.client.post(
            "/auth/register",
            json={
                "full_name": "Other Contact",
                "email": "other-company@example.com",
                "password": PASSWORD,
                "role": "company",
                "company_name": "Other Example Company",
            },
        ).json()["user"]["company_id"]
        admin_token = self.client.post(
            "/auth/login",
            json={"email": "admin@example.com", "password": PASSWORD},
        ).json()["access_token"]
        self.client.patch(
            f"/admin/companies/{other_company}/status",
            json={"status": "active"},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        foreign_registration = self.client.post(
            "/auth/register",
            json={
                "full_name": "Foreign HR",
                "email": "foreign-hr@example.com",
                "password": PASSWORD,
                "role": "hr",
                "company_id": other_company,
            },
        ).json()["user"]
        company_token = self.client.post(
            "/auth/login",
            json={"email": "company@example.com", "password": PASSWORD},
        ).json()["access_token"]
        response = self.client.patch(
            f"/company/registrations/{foreign_registration['id']}/status",
            json={"status": "active"},
            headers={"Authorization": f"Bearer {company_token}"},
        )
        self.assertEqual(response.status_code, 404)
        self.assertNotEqual(company_id, other_company)


if __name__ == "__main__":
    unittest.main()
