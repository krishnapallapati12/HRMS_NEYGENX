from datetime import date
import mimetypes
import re
from uuid import uuid4
from pathlib import Path

from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.models import User
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponse
from django.db import IntegrityError, transaction
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.authtoken.models import Token
import pyotp

from .models import Attendance, Company, Department, Employee, LeaveRequest, Payslip, UserProfile


def frontend(request, asset_path=""):
    build_dir = (Path(settings.BASE_DIR) / "frontend" / "dist" / "frontend" / "browser").resolve()
    index_file = build_dir / "index.html"
    if not index_file.is_file():
        return HttpResponse(
            "NYGENEX HRMS frontend is not built. Run `cd frontend; npm install; npm run build`.",
            status=503,
            content_type="text/plain; charset=utf-8",
        )

    if asset_path:
        asset_file = (build_dir / asset_path).resolve()
        if build_dir not in asset_file.parents or not asset_file.is_file():
            raise Http404
        content_type = mimetypes.guess_type(asset_file.name)[0] or "application/octet-stream"
        return HttpResponse(asset_file.read_bytes(), content_type=content_type)

    return HttpResponse(index_file.read_bytes(), content_type="text/html; charset=utf-8")


class EmployeeSerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(source="department.name", read_only=True)
    designation_name = serializers.CharField(source="designation.title", read_only=True)

    class Meta:
        model = Employee
        fields = "__all__"


class LeaveRequestSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)

    class Meta:
        model = LeaveRequest
        fields = "__all__"
        read_only_fields = ("status", "reviewed_by")


class PayslipSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)

    class Meta:
        model = Payslip
        fields = "__all__"


@api_view(["GET"])
@permission_classes([AllowAny])
def health(request):
    return Response({"status": "ok", "service": "NYGENEX HRMS"})


@api_view(["POST"])
@permission_classes([AllowAny])
def register_view(request):
    full_name = str(request.data.get("full_name", "")).strip()
    email = str(request.data.get("email", "")).strip().lower()
    password = request.data.get("password", "")
    role = request.data.get("role")

    if not 2 <= len(full_name) <= 120:
        return Response({"detail": "Name must be between 2 and 120 characters"}, status=400)
    try:
        validate_email(email)
    except ValidationError:
        return Response({"detail": "Enter a valid email address"}, status=400)
    if not isinstance(password, str) or len(password) < 12 or not (
        re.search(r"[a-z]", password)
        and re.search(r"[A-Z]", password)
        and re.search(r"\d", password)
        and re.search(r"[^A-Za-z0-9]", password)
    ):
        return Response(
            {"detail": "Password must be at least 12 characters and include uppercase, lowercase, a number, and a symbol"},
            status=400,
        )
    if role not in {UserProfile.Role.COMPANY, UserProfile.Role.HR, UserProfile.Role.EMPLOYEE}:
        return Response({"detail": "Choose Company, HR, or Employee account type"}, status=400)
    if User.objects.filter(email__iexact=email).exists():
        return Response({"detail": "An account with that email already exists"}, status=409)

    company_name = str(request.data.get("company_name", "")).strip()
    company_code = str(request.data.get("company_code", "")).strip().upper()
    if role == UserProfile.Role.COMPANY and not 2 <= len(company_name) <= 160:
        return Response({"detail": "Company name must be between 2 and 160 characters"}, status=400)

    try:
        with transaction.atomic():
            if role == UserProfile.Role.COMPANY:
                company_code = f"NYG-{uuid4().hex[:8].upper()}"
                company = Company.objects.create(
                    name=company_name,
                    code=company_code,
                    status=Company.Status.PENDING,
                )
            else:
                company = Company.objects.filter(
                    code__iexact=company_code,
                    status=Company.Status.ACTIVE,
                ).first()
                if company is None:
                    return Response({"detail": "No active company found for that company code"}, status=400)

            user = User.objects.create_user(
                username=uuid4().hex,
                email=email,
                password=password,
                first_name=full_name,
            )
            UserProfile.objects.create(
                user=user,
                company=company,
                role=role,
                status="pending",
            )
    except IntegrityError:
        return Response({"detail": "Could not create account; please try again"}, status=409)

    response = {
        "message": "Registration submitted. An administrator or company approver must approve the account.",
        "status": "pending",
        "email": email,
        "role": role,
    }
    if role == UserProfile.Role.COMPANY:
        response["company_code"] = company_code
    return Response(response, status=status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes([AllowAny])
def login_view(request):
    email = str(request.data.get("email", "")).strip().lower()
    password = request.data.get("password")
    try:
        account = User.objects.get(email__iexact=email)
    except User.DoesNotExist:
        account = None
    user = authenticate(username=account.username, password=password) if account else None
    if user is None:
        return Response({"detail": "Invalid email or password"}, status=401)
    profile = getattr(user, "userprofile", None)
    if profile is None or profile.status != "active":
        return Response({"detail": "Account is pending or inactive"}, status=403)
    if profile.mfa_enabled:
        otp = request.data.get("otp")
        if not otp or not pyotp.TOTP(profile.mfa_secret).verify(str(otp), valid_window=1):
            return Response({"detail": "A valid MFA code is required", "mfa_required": True}, status=401)
    token, _ = Token.objects.get_or_create(user=user)
    return Response({
        "id": user.id,
        "full_name": user.get_full_name() or user.username,
        "email": user.email,
        "role": profile.role,
        "company_id": profile.company_id,
        "access_token": token.key,
    })


@api_view(["POST"])
def mfa_setup(request):
    profile = getattr(request.user, "userprofile", None)
    if profile is None:
        return Response({"detail": "Profile is not available"}, status=400)
    secret = pyotp.random_base32()
    profile.mfa_secret = secret
    profile.save(update_fields=["mfa_secret", "updated_at"])
    provisioning_uri = pyotp.TOTP(secret).provisioning_uri(
        name=request.user.email or request.user.username,
        issuer_name="NYGENEX HRMS",
    )
    return Response({"secret": secret, "provisioning_uri": provisioning_uri})


@api_view(["POST"])
def mfa_verify(request):
    profile = getattr(request.user, "userprofile", None)
    otp = request.data.get("otp")
    if profile is None or not profile.mfa_secret:
        return Response({"detail": "MFA setup has not started"}, status=400)
    if not otp or not pyotp.TOTP(profile.mfa_secret).verify(str(otp), valid_window=1):
        return Response({"detail": "Invalid MFA code"}, status=401)
    profile.mfa_enabled = True
    profile.save(update_fields=["mfa_enabled", "updated_at"])
    return Response({"detail": "MFA enabled"})


@api_view(["POST"])
def logout_view(request):
    Token.objects.filter(user=request.user).delete()
    return Response({"detail": "Signed out"})


@api_view(["GET"])
def pending_registrations(request):
    profile = getattr(request.user, "userprofile", None)
    if profile is None or profile.role != UserProfile.Role.COMPANY or profile.company is None:
        return Response({"detail": "Company administrator access required"}, status=403)
    registrations = UserProfile.objects.filter(
        company=profile.company,
        status="pending",
        role__in=[UserProfile.Role.HR, UserProfile.Role.EMPLOYEE],
    ).select_related("user").order_by("created_at")
    return Response({
        "registrations": [
            {
                "id": item.id,
                "full_name": item.user.get_full_name() or item.user.username,
                "email": item.user.email,
                "role": item.role,
                "created_at": item.created_at,
            }
            for item in registrations
        ]
    })


@api_view(["PATCH"])
def decide_registration(request, profile_id):
    profile = getattr(request.user, "userprofile", None)
    if profile is None or profile.role != UserProfile.Role.COMPANY or profile.company is None:
        return Response({"detail": "Company administrator access required"}, status=403)
    decision = request.data.get("status")
    if decision not in {"active", "rejected"}:
        return Response({"detail": "Status must be active or rejected"}, status=400)
    try:
        registration = UserProfile.objects.get(
            id=profile_id,
            company=profile.company,
            role__in=[UserProfile.Role.HR, UserProfile.Role.EMPLOYEE],
            status="pending",
        )
    except UserProfile.DoesNotExist:
        return Response({"detail": "Pending registration not found"}, status=404)
    registration.status = decision
    registration.save(update_fields=["status", "updated_at"])
    return Response({"id": registration.id, "status": registration.status})


def company_for(request):
    profile = getattr(request.user, "userprofile", None)
    if profile is None:
        return None
    return profile.company


class EmployeeViewSet(viewsets.ModelViewSet):
    serializer_class = EmployeeSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        company = company_for(self.request)
        return Employee.objects.filter(company=company).select_related("department", "designation")


class LeaveRequestViewSet(viewsets.ModelViewSet):
    serializer_class = LeaveRequestSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        company = company_for(self.request)
        queryset = LeaveRequest.objects.filter(company=company)
        profile = getattr(self.request.user, "userprofile", None)
        if profile and profile.role == "employee":
            queryset = queryset.filter(employee__user=self.request.user)
        return queryset


class PayslipViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = PayslipSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        company = company_for(self.request)
        queryset = Payslip.objects.filter(company=company)
        profile = getattr(self.request.user, "userprofile", None)
        if profile and profile.role == "employee":
            queryset = queryset.filter(employee__user=self.request.user)
        return queryset


@api_view(["GET"])
def dashboard(request):
    company = company_for(request)
    if company is None:
        return Response({"detail": "Company is not linked"}, status=400)
    return Response({
        "company": company.name,
        "employees": Employee.objects.filter(company=company).count(),
        "departments": Department.objects.filter(company=company).count(),
        "pending_leaves": LeaveRequest.objects.filter(company=company, status="Pending").count(),
        "payroll_records": Payslip.objects.filter(company=company).count(),
        "attendance_today": Attendance.objects.filter(
            company=company,
            attendance_date=date.today(),
        ).count(),
    })

# Create your views here.
