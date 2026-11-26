from django.contrib import admin, messages

from .models import (
    Attendance,
    AuditLog,
    Company,
    Department,
    Designation,
    Employee,
    Holiday,
    LeaveRequest,
    Payslip,
    UserProfile,
)


@admin.action(description="Approve selected companies")
def approve_companies(modeladmin, request, queryset):
    companies = list(queryset)
    queryset.update(status=Company.Status.ACTIVE)
    UserProfile.objects.filter(
        company__in=companies,
        role=UserProfile.Role.COMPANY,
        status="pending",
    ).update(status="active")
    modeladmin.message_user(request, f"Approved {len(companies)} company registration(s).", messages.SUCCESS)


@admin.action(description="Reject selected companies")
def reject_companies(modeladmin, request, queryset):
    queryset.update(status=Company.Status.REJECTED)
    UserProfile.objects.filter(
        company__in=queryset,
        role=UserProfile.Role.COMPANY,
    ).update(status="rejected")


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "country", "status", "created_at")
    list_filter = ("status", "country")
    search_fields = ("name", "code")
    actions = (approve_companies, reject_companies)


@admin.action(description="Approve selected HR/employee registrations")
def approve_profiles(modeladmin, request, queryset):
    updated = queryset.filter(
        company__status=Company.Status.ACTIVE,
        role__in=(UserProfile.Role.HR, UserProfile.Role.EMPLOYEE),
    ).update(status="active")
    modeladmin.message_user(request, f"Approved {updated} registration(s) for active companies.", messages.SUCCESS)


@admin.action(description="Reject selected registrations")
def reject_profiles(modeladmin, request, queryset):
    updated = queryset.filter(
        role__in=(UserProfile.Role.COMPANY, UserProfile.Role.HR, UserProfile.Role.EMPLOYEE),
    ).update(status="rejected")
    modeladmin.message_user(request, f"Rejected {updated} registration(s).", messages.SUCCESS)


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "company", "role", "status", "mfa_enabled", "created_at")
    list_filter = ("role", "status", "mfa_enabled", "company")
    search_fields = ("user__username", "user__email", "user__first_name", "company__name")
    actions = (approve_profiles, reject_profiles)


@admin.register(Employee)
class EmployeeAdmin(admin.ModelAdmin):
    list_display = ("employee_code", "full_name", "work_email", "company", "department", "employment_status")
    list_filter = ("company", "department", "employment_status")
    search_fields = ("employee_code", "full_name", "work_email")


@admin.register(LeaveRequest)
class LeaveRequestAdmin(admin.ModelAdmin):
    list_display = ("employee", "leave_type", "start_date", "end_date", "status", "company")
    list_filter = ("status", "leave_type", "company")
    search_fields = ("employee__full_name", "employee__work_email")


admin.site.register((Department, Designation, Holiday, Attendance, Payslip, AuditLog))
