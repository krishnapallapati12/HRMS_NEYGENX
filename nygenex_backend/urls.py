from django.contrib import admin
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from core.views import (
    EmployeeViewSet,
    LeaveRequestViewSet,
    PayslipViewSet,
    dashboard,
    health,
    login_view,
    logout_view,
    mfa_setup,
    mfa_verify,
    frontend,
    register_view,
    pending_registrations,
    decide_registration,
)

router = DefaultRouter()
router.register("employees", EmployeeViewSet, basename="employee")
router.register("leave-requests", LeaveRequestViewSet, basename="leave-request")
router.register("payslips", PayslipViewSet, basename="payslip")

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/health/', health),
    path('api/auth/login/', login_view),
    path('api/auth/register/', register_view),
    path('api/auth/logout/', logout_view),
    path('api/auth/mfa/setup/', mfa_setup),
    path('api/auth/mfa/verify/', mfa_verify),
    path('api/dashboard/', dashboard),
    path('api/company/registrations/', pending_registrations),
    path('api/company/registrations/<int:profile_id>/', decide_registration),
    path('api/', include(router.urls)),
    path('', frontend, name='frontend'),
    path('<path:asset_path>', frontend, name='frontend-asset'),
]
