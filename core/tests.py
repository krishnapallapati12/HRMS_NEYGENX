import pyotp
from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.authtoken.models import Token

from .models import Company, UserProfile


class HrmsApiTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(
            name="NYGENEX Test Company",
            code="TEST",
            status=Company.Status.ACTIVE,
        )
        self.user = User.objects.create_user(
            username="company-test",
            email="company@example.test",
            password="ExampleStrongPass123!",
        )
        UserProfile.objects.create(
            user=self.user,
            company=self.company,
            role=UserProfile.Role.COMPANY,
            status="active",
        )

    def test_health_and_website_routes_respond(self):
        self.assertEqual(self.client.get("/api/health/").status_code, 200)
        response = self.client.get("/")
        self.assertIn(response.status_code, (200, 503))
        if response.status_code == 200:
            self.assertContains(response, "<app-root>", html=False)

    def test_login_returns_token_and_dashboard_requires_it(self):
        login_response = self.client.post(
            "/api/auth/login/",
            {"email": "COMPANY@example.test", "password": "ExampleStrongPass123!"},
            content_type="application/json",
        )
        self.assertEqual(login_response.status_code, 200)
        token = login_response.json()["access_token"]
        self.assertEqual(Token.objects.get(user=self.user).key, token)

        dashboard_response = self.client.get(
            "/api/dashboard/",
            HTTP_AUTHORIZATION=f"Token {token}",
        )
        self.assertEqual(dashboard_response.status_code, 200)
        self.assertEqual(dashboard_response.json()["company"], self.company.name)
        self.assertEqual(self.client.get("/api/dashboard/").status_code, 401)

    def test_employee_registration_is_pending_until_approved(self):
        response = self.client.post(
            "/api/auth/register/",
            {
                "full_name": "New Employee",
                "email": "new.employee@example.test",
                "password": "StrongPassword123!",
                "role": "employee",
                "company_code": "test",
            },
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["status"], "pending")
        self.assertEqual(response.json()["role"], "employee")

        login_response = self.client.post(
            "/api/auth/login/",
            {"email": "new.employee@example.test", "password": "StrongPassword123!"},
            content_type="application/json",
        )
        self.assertEqual(login_response.status_code, 403)

    def test_company_admin_can_approve_same_company_registration(self):
        pending_user = User.objects.create_user(
            username="pending-employee",
            email="pending@example.test",
            password="ExampleStrongPass123!",
        )
        pending_profile = UserProfile.objects.create(
            user=pending_user,
            company=self.company,
            role=UserProfile.Role.EMPLOYEE,
            status="pending",
        )
        token = Token.objects.create(user=self.user)
        headers = {"HTTP_AUTHORIZATION": f"Token {token.key}"}

        listing = self.client.get("/api/company/registrations/", **headers)
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.json()["registrations"][0]["email"], pending_user.email)

        approval = self.client.patch(
            f"/api/company/registrations/{pending_profile.id}/",
            {"status": "active"},
            content_type="application/json",
            **headers,
        )
        self.assertEqual(approval.status_code, 200)
        pending_profile.refresh_from_db()
        self.assertEqual(pending_profile.status, "active")

    def test_company_registration_creates_pending_company_and_profile(self):
        response = self.client.post(
            "/api/auth/register/",
            {
                "full_name": "New Company Admin",
                "email": "new.company@example.test",
                "password": "StrongPassword123!",
                "role": "company",
                "company_name": "New Example Company",
            },
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.json()["company_code"].startswith("NYG-"))
        user = User.objects.get(email="new.company@example.test")
        self.assertEqual(user.userprofile.status, "pending")
        self.assertEqual(user.userprofile.company.status, Company.Status.PENDING)

    def test_registration_rejects_weak_password_and_unknown_company(self):
        weak_password = self.client.post(
            "/api/auth/register/",
            {
                "full_name": "New Employee",
                "email": "weak@example.test",
                "password": "simplepassword",
                "role": "employee",
                "company_code": "TEST",
            },
            content_type="application/json",
        )
        self.assertEqual(weak_password.status_code, 400)

        unknown_company = self.client.post(
            "/api/auth/register/",
            {
                "full_name": "New Employee",
                "email": "unknown@example.test",
                "password": "StrongPassword123!",
                "role": "employee",
                "company_code": "UNKNOWN",
            },
            content_type="application/json",
        )
        self.assertEqual(unknown_company.status_code, 400)

    def test_registration_rejects_email_already_in_use(self):
        response = self.client.post(
            "/api/auth/register/",
            {
                "full_name": "Duplicate Account",
                "email": self.user.email.upper(),
                "password": "StrongPassword123!",
                "role": "employee",
                "company_code": "TEST",
            },
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "An account with that email already exists")

    def test_mfa_is_required_after_enrollment(self):
        self.user.userprofile.mfa_secret = pyotp.random_base32()
        self.user.userprofile.mfa_enabled = True
        self.user.userprofile.save()

        denied = self.client.post(
            "/api/auth/login/",
            {"email": self.user.email, "password": "ExampleStrongPass123!"},
            content_type="application/json",
        )
        self.assertEqual(denied.status_code, 401)
        self.assertTrue(denied.json()["mfa_required"])

        otp = pyotp.TOTP(self.user.userprofile.mfa_secret).now()
        accepted = self.client.post(
            "/api/auth/login/",
            {
                "email": self.user.email,
                "password": "ExampleStrongPass123!",
                "otp": otp,
            },
            content_type="application/json",
        )
        self.assertEqual(accepted.status_code, 200)
