import sqlite3
from pathlib import Path

from django.contrib.auth.models import User
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import Company, Department, Designation, Employee


class Command(BaseCommand):
    help = "Remove only known seeded NYGENEX demo accounts and sample employees"

    def add_arguments(self, parser):
        parser.add_argument(
            "--confirm",
            action="store_true",
            help="Confirm deletion of the known seeded demo accounts and sample rows.",
        )
        parser.add_argument(
            "--include-legacy",
            action="store_true",
            help="Also remove only the known seeded records from the unused FastAPI SQLite database.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        if not options["confirm"]:
            raise CommandError("No data was changed. Rerun with --confirm to remove seeded demo records.")

        demo_emails = (
            "company@nygenex.example",
            "hr@nygenex.example",
            "rohan.kumar@nygenex.example",
        )
        demo_usernames = ("company", "hr", "employee")

        removed_employees, _ = Employee.objects.filter(work_email__in=demo_emails).delete()
        removed_users, _ = User.objects.filter(
            username__in=demo_usernames,
            email__in=demo_emails,
        ).delete()

        nygenex = Company.objects.filter(code="NYG").first()
        removed_departments = 0
        removed_designations = 0
        if nygenex:
            removed_departments, _ = Department.objects.filter(
                company=nygenex,
                name__in=("Human Resources", "Engineering"),
            ).delete()
            removed_designations, _ = Designation.objects.filter(
                company=nygenex,
                title__in=("HR", "Backend Developer"),
            ).delete()

        removed_legacy = 0
        if options["include_legacy"]:
            removed_legacy = self.clear_legacy_seed()

        self.stdout.write(
            self.style.SUCCESS(
                "Removed seeded demo data: "
                f"{removed_users} user-related row(s), {removed_employees} sample employee row(s), "
                f"{removed_departments} seeded department row(s), "
                f"{removed_designations} seeded designation row(s), "
                f"{removed_legacy} legacy demo row(s). "
                "Other users and the company record were kept."
            )
        )

    @staticmethod
    def clear_legacy_seed():
        database_path = Path(settings.BASE_DIR) / "hrms.sqlite3"
        if not database_path.is_file():
            return 0

        with sqlite3.connect(database_path) as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            if not {"companies", "users", "employees"}.issubset(tables):
                raise CommandError("Legacy SQLite file does not have the expected HRMS schema; left untouched.")

            deleted = 0
            known_ids = {
                "sessions": (),
                "attendance": tuple(f"nyg-attendance-{i}" for i in range(1, 5)),
                "leave_requests": ("nyg-leave-1",),
                "payslips": ("nyg-payslip-1",),
                "employees": tuple(f"nyg-employee-{i}" for i in range(1, 5)),
                "holidays": tuple(f"nyg-holiday-{i}" for i in range(1, 5)),
                "departments": tuple(f"nyg-department-{i}" for i in range(1, 5)),
                "designations": tuple(f"nyg-designation-{i}" for i in range(1, 8)),
                "users": (
                    "nyg-company-user",
                    "nyg-hr-user",
                    "nyg-employee-user-1",
                    "nyg-employee-user-2",
                ),
                "companies": ("nyg-company",),
            }
            for table, record_ids in known_ids.items():
                if table not in tables or not record_ids:
                    continue
                placeholders = ",".join("?" for _ in record_ids)
                cursor = connection.execute(
                    f"DELETE FROM {table} WHERE id IN ({placeholders})",
                    record_ids,
                )
                deleted += cursor.rowcount
            connection.commit()
        return deleted
