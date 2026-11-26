import { Component, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { HttpClient, HttpHeaders } from '@angular/common/http';

@Component({
  selector: 'app-root',
  imports: [CommonModule, FormsModule],
  templateUrl: './app.component.html',
  styleUrl: './app.component.scss'
})
export class AppComponent {
  private http = inject(HttpClient);
  title = 'NYGENEX HRMS';
  isRegistering = false;
  fullName = '';
  email = '';
  password = '';
  otp = '';
  mfaRequired = false;
  role: 'company' | 'hr' | 'employee' = 'employee';
  companyName = '';
  companyCode = 'NYG';
  message = '';
  registrationSucceeded = false;
  user: any = null;
  dashboard: any = null;
  pendingRegistrations: any[] = [];

  login(): void {
    this.message = '';
    this.http.post<any>('http://127.0.0.1:8000/api/auth/login/', {
      email: this.email,
      password: this.password,
      ...(this.mfaRequired ? { otp: this.otp } : {}),
    }).subscribe({
      next: (user) => {
        this.user = user;
        this.mfaRequired = false;
        localStorage.setItem('nygenex_token', user.access_token);
        this.loadDashboard();
      },
      error: (error) => {
        if (error.error?.mfa_required) {
          this.mfaRequired = true;
          this.message = 'Enter the code from your authenticator app to continue.';
          return;
        }
        this.message = error.error?.detail || 'Unable to sign in';
      },
    });
  }

  register(): void {
    this.message = '';
    this.registrationSucceeded = false;
    this.http.post<any>('http://127.0.0.1:8000/api/auth/register/', {
      full_name: this.fullName,
      email: this.email,
      password: this.password,
      role: this.role,
      company_name: this.role === 'company' ? this.companyName : undefined,
      company_code: this.role === 'company' ? undefined : this.companyCode,
    }).subscribe({
      next: (result) => {
        const code = result.company_code ? ` Company code: ${result.company_code}.` : '';
        this.message = `${result.message}${code}`;
        this.registrationSucceeded = true;
        this.password = '';
        this.otp = '';
        this.mfaRequired = false;
      },
      error: (error) => {
        this.message = error.error?.detail || 'Unable to submit registration';
      },
    });
  }

  loadDashboard(): void {
    const token = localStorage.getItem('nygenex_token');
    const headers = new HttpHeaders({ Authorization: `Token ${token}` });
    if (this.user?.role === 'company') {
      this.http.get<any>('http://127.0.0.1:8000/api/company/registrations/', { headers })
        .subscribe({
          next: (result) => this.pendingRegistrations = result.registrations,
          error: () => this.message = 'Unable to load pending registrations',
        });
    }
    this.http.get<any>('http://127.0.0.1:8000/api/dashboard/', {
      headers,
    }).subscribe({
      next: (dashboard) => this.dashboard = dashboard,
      error: () => this.message = 'Unable to load dashboard',
    });
  }

  logout(): void {
    const token = localStorage.getItem('nygenex_token');
    const headers = new HttpHeaders({ Authorization: `Token ${token}` });
    this.http.post('http://127.0.0.1:8000/api/auth/logout/', {}, { headers }).subscribe(() => {
      this.user = null;
      this.dashboard = null;
      this.pendingRegistrations = [];
      localStorage.removeItem('nygenex_token');
      this.email = '';
      this.password = '';
    });
  }

  decideRegistration(id: number, decision: 'active' | 'rejected'): void {
    const token = localStorage.getItem('nygenex_token');
    const headers = new HttpHeaders({ Authorization: `Token ${token}` });
    this.http.patch<any>(
      `http://127.0.0.1:8000/api/company/registrations/${id}/`,
      { status: decision },
      { headers },
    ).subscribe({
      next: () => this.pendingRegistrations =
        this.pendingRegistrations.filter((registration) => registration.id !== id),
      error: (error) => this.message = error.error?.detail || 'Unable to update registration',
    });
  }
}
