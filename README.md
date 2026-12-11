# Smart Attendance & Payroll Management System

An IoT-powered Smart Attendance System using ESP32 biometric fingerprint sensors, real-time tracking, and automated payroll calculations. Built with Next.js 14 (App Router) on the frontend and FastAPI on the backend, utilizing a PostgreSQL database.

---

## Features

- 🔐 **Fingerprint & RFID Authentication** via ESP32 Tronix hardware (R307S sensor + RC522 reader).
- 💾 **Offline-First Flash Queue (Preferences.h):** Punches are stored in internal NVS Flash when Wi-Fi is unavailable and automatically synced when reconnected. Records are deleted from ESP32 Flash **only after cloud acknowledgment (`punch_ack`)**.
- ⏱️ **2-Minute Anti-Double-Scan Debounce & Multi-Session Tracking:** 2-minute (120-second) cooldown guard in both cloud backend and ESP32 hardware firmware (`Wait 2 min...`). Prevents accidental double-touches within 2 minutes (`already_marked`), and after 2 minutes automatically transitions the employee to their next checkout or check-in.
- 🔁 **Cumulative Multi-Session Engine (Up to 5–6+ Check-Ins & Check-Outs per Day):** Supports employees checking in and out multiple times daily (e.g. for client visits, breaks, or split shifts). Odd punches open a session (`Check-In #N`) and even punches complete the session (`Check-Out #N`). Automatically tallies total completed checkouts (`checkout_count`), calculates cumulative worked duration across all sessions, and sums overtime hours.
- 🌙 **Cross-Midnight Overtime & Overnight Shifts:** Scans past midnight (e.g., check-in at 09:00 AM on Oct 23 and work overtime until 03:00 AM on Oct 24) intelligently match and close the open Oct 23 shift as Check-Out, computing accurate total working hours (17.0h) and overtime (10.0h) without falsely starting a new day check-in.
- 🕒 **Autonomous DS3231 RTC Clock & Local Name Display:** Employee roster is permanently cached in ESP32 Flash; scanning an employee displays their Name and accurate RTC time on the 16x2 LCD with **zero dependency on Wi-Fi or server**.
- 📡 **Real-time Attendance Tracking & Shift Rules:** Standard 9:00 AM – 5:00 PM shift schedule. Any login after 9:00 AM is logged as `LATE` and displays exact elapsed late minutes/hours. Shifts automatically deduct a **1-hour free lunch break** from total duration (net 7h standard work day), computing overtime past 7 net hours.
- ⚙️ **Per-Employee Custom Penalty & OT Rates & Modes:** Admin can configure individual overtime rates and calculation modes (**As Per Day** vs **As Per Hr**) and late arrival penalties (e.g. ₹300 or ₹500 per day or per hour) for each employee separately in their profile.
- 🧮 **Authoritative Manual Payroll Engine & Real-Time Calculation Breakdown:** Dedicated interactive admin calculator modal that automatically pulls live database records for the selected month (base salary, present/absent days, late marks, approved leaves, payable overtime, approved reimbursements, and advance salary balance). Displays an instant itemized breakdown before approval, supports isolated parameter adjustments without mutating historical records, and commits atomic snapshots via `/api/payroll/finalize-save`.
- 📅 **Company Holiday Calendar & Multi-Category Management:** Administrator can manage company-wide holidays (create, edit, delete) with monthly visual calendar and upcoming list views. Supports **National**, **Festival**, **Public**, **Company**, **Weekly Off**, **Fixed Holiday**, and customizable **Custom** holiday categories. Includes in-modal deletion, robust ISO date parsing, and complete isolation from historical payroll.
- 🏖️ **Smart Leave & Holiday Cross-Verification:** Intelligent leave application engine that automatically detects overlapping Company Holidays and Sundays. If an employee applies for leave on a date that is already a holiday or weekly off, the system alerts them that leave is not required. Multi-day leave requests automatically exclude holidays and Sundays from consumed quota so employees are never charged leave days for company holidays.
- ☀️ **Sunday Attendance — Record Only (Zero Payroll Impact):** Employees can punch in and punch out on Sundays. Punches are permanently recorded for administrative and historical tracking under status `weekly_off` (`WEEKLY_OFF`). Sundays strictly generate **0 payable overtime**, **0 late marks**, **0 absent marks**, and have **zero impact on working days, deductions, or payroll**.
- 🏷️ **Billable vs Non-Billable Employee Classification:** Administrator can mark any employee as Billable or Non-Billable. Stored directly in the employee profile, completely independent of attendance records or presence percentages, and filterable across employee registries and reports.
- 🧾 **Reimbursements Module with Full Lifecycle (Submit, Edit, Update, Delete & Re-Approval Flow):** Complete employee & admin reimbursement workflow. Staff submit claims with standard or custom expense categories, amount, description, and supporting files (PDF, JPG, PNG <= 5MB). Employees can edit, update, or withdraw/delete their claims before disbursement. **Automatic Re-Approval Safeguard:** Whenever an employee modifies an existing claim (even if previously approved), its status immediately resets to `pending`, clears previous approval stamps and payroll links, and strictly excludes it from payroll calculation until an administrator reviews and approves the updated claim. Includes secure authenticated receipt streaming (`/api/reimbursements/{id}/document`) with an automated digital fallback receipt generator that guarantees persistent receipt viewing across ephemeral cloud container redeployments. Only administrator-approved claims are pulled into monthly payroll additions.
- 💸 **Advance Salary Disbursal & Recovery Engine:** Track multiple advance salary disbursements per employee with persistent cumulative balance accounting. In monthly payroll, admins can select **Full Recovery**, **Partial Recovery**, or **No Recovery**, automatically carrying forward any remaining balance.
- ⚖️ **Late Mark & Leave Dispute Amendments with End-to-End System Synchronization:** Full two-way amendment dispute resolution. Employees have a dedicated portal (`/employee/amendments`) and sidebar navigation to submit explanations for late marks, view real-time review status (`Pending`, `Approved` with penalty waived, `Rejected`), and read administrator review feedback. When an admin approves an amendment:
  - **System Attendance Records:** Automatically updates the linked `Attendance` record status from `LATE` to `PRESENT`, sets `late_minutes` to `0`, and displays an approved waiver badge (`✓ Late Waived`) in both employee and admin attendance tables.
  - **Reports & Exports:** All daily logs, monthly summaries, detailed punch histories, and binary Excel/PDF report exports immediately reflect the approved dispute as a full `PRESENT` day, decrementing the Late Days count and eliminating late penalty minutes.
  - **Real-Time Payroll Adjustment:** Monthly payroll calculations automatically exclude the approved late mark. If an unpaid/drafted `Payroll` record already exists for that employee/month, the system instantly recalculates `late_days`, `late_deduction`, `deductions`, and `final_salary` in real time, keeping salary calculations 100% accurate without manual intervention.
- 🗑️ **Full Hardware & Cloud Sync Management:** Add, Edit, Delete specific employee, or **Delete All Employees** (bulk wipe) directly from the Web Admin GUI, propagating immediate sensor deletion commands to hardware.
- 💰 **Auto & Manual Payroll Calculation** based on monthly attendance records, overtime allowances, deductions, and approved leaves.
- 📊 **Dashboard Analytics** with interactive weekly and monthly charts.
- 🌑 **Immersive 3D Hero UI** with glassmorphism, neon accents, and particle fields.
- 🔒 **Role-Based Access Control (RBAC) & Client Layout Guard:** Multi-role isolation separating Root Administrator privileges from standard Staff Accounts. Next.js `AdminLayout` route guard prevents employee sessions from calling administrative endpoints, and Axios 403 interceptors automatically redirect unauthorized users. Default accounts:
  - **Root Administrator:** `admin@system.com` / `admin123`
  - **Staff Employee:** `bhavesh@system.com` / `bhavesh123`
- 🔒 **Secure JWT Authentication** stored in HTTPOnly cookies or Bearer tokens.
- 📥 **Exports and Payslips** including professional PDF payslips generated via ReportLab and Excel sheet logs generated via openpyxl.
- 🔄 **Keep-Alive & Health Check Endpoints (`/health` & `/api/health`):** Dedicated `GET` & `HEAD` keep-alive ping receiver for cron-job websites (e.g. cron-job.org, UptimeRobot, Render pingers) to maintain server uptime, warm up serverless connection pools (`SELECT 1`), and prevent cold-start spin-down delays.
- 📅 **Dual-Mode Attendance Tracking & Full Admin Override:**
  - **Today Live Mode:** Dedicated real-time feed showing today's attendance data with WebSocket sync, auto-refresh, live statistics counters, and downloadable daily Excel & PDF exports.
  - **Historical Month Mode:** Automatically loads and displays all attendance data from Day 1 of the chosen month to the end date of that month with check-in, check-out, working hours, status, and full-month downloadable Excel & PDF exports.
  - **Admin Attendance Modifications & Record Management:**
    - **Edit Any Attendance Log:** Admins can edit check-in time, check-out time, attendance status (Present, Late, Half Day, Absent, Leave, WFH), and date for any employee.
    - **Automatic Shift & Hours Re-computation:** Editing punch times automatically recalculates worked duration, applies the 1-hour lunch break deduction, and updates late arrival minutes and overtime hours.
    - **Delete Attendance Record:** Dedicated `DELETE /api/attendance/{id}` endpoint and deletion modal to remove erroneous or duplicate punch entries from database and live logs.
    - **Manual Entry with Active Session Support:** Insert new attendance entries for any employee and date. Includes a dedicated **"Active Session (Currently Working)"** toggle for shifts currently in progress: records check-in with `check_out: null`, initializes Session 1 as active in `punches`, displays an animated **Active Session** indicator, and seamlessly transitions to checkout when scanned on hardware.
- ⏱️ **Detailed Time-by-Time Reports & Logs:** Complete punch-by-punch attendance logs displaying exact check-in and check-out timestamps, hours, late minutes, overtime, and status for each employee, filterable by month or custom date range, and downloadable in Excel (`.xlsx`) and PDF (`.pdf`).
- 🏖️ **Real-Time Leave Management & One-Time Approval Alerts:**
  - **Real-Time WebSocket Sync:** Live approval and rejection notifications broadcast over WebSocket (`/ws/client`) to dynamically refresh admin and employee leave pages without manual reloads.
  - **Persistent Rejection Tracking:** Rejected leaves remain in the employee's history table with exact rejection reason and reviewer details.
  - **One-Time Approval Alert:** When an employee's leave request is approved, a notification alert dialog is presented to that specific employee upon logging in or receiving approval in real time. Once acknowledged (`PUT /api/leave/{id}/acknowledge-alert`), it is permanently cleared so it never shows again.
- 📱 **Full Mobile & Multi-Device Responsive Design:** Fully adaptive layout across smartphones (320px–480px), tablets (768px), and desktops. Includes sliding mobile sidebars with gesture/backdrop dismiss, responsive action toolbars, touch-friendly action buttons, fluid data tables with horizontal scroll wrappers, and auto-stacking form grids and modals.
- 🔍 **Interactive Multi-Checkout & Session Breakdown Inspector with In-Place Admin Editing & Deletion:**
  - Clicking on the `X checkouts` (e.g. `2 checkouts`) or `X sessions` pill in either the Attendance Registry or Reports opens the dedicated **Checkout & Session Breakdown Modal**.
  - Displays the exact calendar date, 12-hour AM/PM time, and duration of every single check-in and check-out session (e.g. Session 1 Check-out at 10:32 PM on Oct 28, Session 2 Check-out at 09:11 AM on Oct 29).
  - Highlights cross-midnight shifts with next-day tags and live in-progress session indicators.
  - **In-Place Admin Session Editing:** Admins can click "Edit" on any session card (e.g. Session 2) to adjust check-in/out dates and times, or toggle active session mode.
  - **In-Place Admin Session Deletion:** Admins can delete any individual session/checkpoint (e.g. delete the 2nd session). The system calls `PUT /api/attendance/{id}/sessions`, re-indexes remaining sessions, and automatically recalculates total working duration, checkout counts, late penalties, and Sunday overtime.
  - **Add New Sessions:** Admins can click "+ Add Session" to append extra shift intervals.
- 🕒 **Adaptive Late Arrival Duration Formatting (< 1h in mins, ≥ 1h in hrs):**
  - Late arrival durations under 1 hour are cleanly formatted in minutes (e.g. `Late by 45m`).
  - Late arrival durations of 1 hour or more are intelligently displayed in hours and minutes (e.g. `Late by 1h 38m`, `Late by 13h 35m`, `Late by 4h 46m`, `Late by 2h 27m`).
  - Standardized across web UI tables (Attendance & Reports), PDF summaries, and Excel report files.
- 📑 **Comprehensive Multi-Session Visibility in Reports, Excel & PDF:**
  - **Web Reports:** Detailed and Daily report tables now show the `X checkouts` pill badge for multiple sessions, opening the interactive session breakdown modal on click.
  - **Excel Exports (`.xlsx`):** Features dedicated `Checkouts` count column and a comprehensive `Sessions Breakdown` column (e.g. `Session 1: 01:46 PM - 10:32 PM (8.77h) | Session 2: 10:32 PM - 09:11 AM (10.64h)`).
  - **PDF Reports (`.pdf`):** Check-Out column highlights total completed checkouts (e.g. `(2 checkouts)`), alongside formatted late durations.
- ☀️ **Sunday Attendance: Record Only Engine:**
  - **Weekly Off Classification:** Sundays are treated as non-working weekly offs. If an employee punches in on a Sunday, the attendance record is categorized with status `weekly_off` (`WEEKLY_OFF`).
  - **Zero Payroll Impact:** Punches on Sundays are preserved for operational transparency but strictly generate **0 payable overtime**, **0 late penalties**, **0 absent marks**, and have zero effect on working days or payroll calculations.
  - **Non-Punch Sunday Immunity:** Employees who do not punch in on Sundays are marked as `weekly_off` / `holiday` with 0 absent penalties.
- 🚫 **Automated Absence Tracking & Real-Time Roster Synchronization:**
  - **Non-Punch Absence Logging:** If an active staff employee does not punch in on any standard workday (e.g. `23/10/2026`), the system automatically flags and logs them as `ABSENT` (or `LEAVE` if an approved leave overlaps that date), ensuring 100% complete and audit-ready attendance histories instead of omitted dates.
  - **Live Today Pre-Seeding:** Active staff start each workday visible in live registries with an initial `ABSENT` status. As employees punch in on hardware (fingerprint/RFID) or web, their record automatically transitions to `PRESENT` (or `LATE` if after 9:00 AM) Session 1.
  - **Sunday Holiday Immunity:** Sundays (`weekday == 6`) are strictly protected: employees who do not work on Sundays are categorized as `HOLIDAY` with 0 absence penalties.
  - **Tenure & Joining Date Awareness:** Employees are only tracked for absences on or after their verified `joining_date`, preventing false absence marks prior to hire.
  - **Manual Entry Absence Replacement:** Admins can manually enter attendance for an absent employee on any date, automatically upgrading the `ABSENT` placeholder to an active or completed attendance record in-place without duplicate record collisions.
- 📈 **Comprehensive Total Absent Days Visibility in Reports:**
  - **Single Employee Spotlight:** Displays a dedicated **Days Absent** KPI metric card alongside Logs Recorded, Days Present, Late Instances, Overtime Hours, and Total Hours.
  - **Company-Wide Summary Strip:** Features an executive **Total Absences** metric card with `XCircle` indicator, keeping instantaneous count of all employee absences across any chosen date range.
  - Full consistency across Web Reports, Detailed Logs, Daily & Monthly Summaries, Excel sheets, and executive PDF reports.
- 📄 **Executive Professional PDF Reports Redesign (ReportLab):**
  - **Top KPI Summary Dashboard Bar:** 8-column executive dashboard strip (Landscape Letter 742 pt) and 6-column dashboard (Portrait Letter 562 pt) presenting immediate metrics for Total Logs, Present, Absent, Late Arrivals + Duration, Leaves, Weekly Offs / Holidays, Total Worked Hours, and Overtime.
  - **Comprehensive Grand Totals Row:** Bottom table footer row with bold navy borders, highlighting company totals for Working Hours, Overtime Hours, Present Count, Absent Count, Total Checkouts, and Late count/duration.
  - **High-Contrast Visible Table Headers:** Crisp, pure white bold text (`textColor=COLOR_WHITE`) over deep corporate navy table headers (`#0f172a`) with vertical cell padding (6pt), eliminating dark-on-dark legibility issues.
  - **Detailed Multi-Session Timing Breakdown:** When employees complete multiple check-ins/check-outs (e.g. Session 1 and Session 2), the Check-In and Check-Out columns explicitly show each session's timing and worked duration in clean, non-technical formatting:
    - *Check-In:* `Session 1: 11:27 AM` | `Session 2: 12:42 PM`
    - *Check-Out:* `Session 1: 12:41 PM (1.24h)` | `Session 2: 08:42 PM (7.00h)` (plus `(+1d)` next-day tags for cross-midnight overnight shifts).
  - **Accurate Status Enum Normalization & KPI Calculations:** Robust `_normalize_status` helper resolves SQLAlchemy Enum instances and strings alike, preventing false `ABSENT` flags and ensuring top KPI summary counters accurately tally Present, Late, Absent, Holidays, and Overtime.
  - **Real Employee Code Visibility:** Displays actual organizational IDs (e.g. `EMP001`) from employee profiles rather than raw database primary key sequences.
  - **Color-Coded Status Pills:** High-contrast colored status badges for `PRESENT` (emerald), `LATE` (amber), `ABSENT` (rose), `HOLIDAY` (blue), `LEAVE` (purple), and live `Active Session` (warm amber).
  - **Zebra Striping & Clean Typography:** Crisp alternating white and slate rows (`#ffffff` / `#f8fafc`), thin slate borders (`#e2e8f0`), exact point-width table column fits for zero text clipping on US Letter landscape/portrait layouts.
- 📊 **Executive Excel Spreadsheet Exports (openpyxl):**
  - **Top Executive KPI Dashboard Cards (Rows 6–7):** Features a dedicated executive dashboard strip on rows 6-7 summarizing Total Logs/Staff, Present Count, Absent Count, Late Arrivals & Duration, Approved Leaves, Weekly Offs / Holidays, Total Checkouts, Cumulative Working Hours, and Overtime Hours.
  - **Comprehensive Grand Totals Row:** Bottom accounting row with double borders (`TOTAL_BORDER`) and soft slate background (`#f1f5f9`), detailing grand totals for Working Hours, Overtime, Present count, Absent count, Total Checkouts, Late instances + elapsed time, and Leaves/Holidays.
  - **Branded Executive Title Block:** Bold navy title headers with system metadata and report scope.
  - **Freeze Panes (`B10`):** Headers and metadata remain locked at the top during large dataset scrolling.
  - **Soft Tinted Status Fills:** Clean pastel fills with matching dark bold text for all attendance statuses.
  - **Automated Column Sizing:** Dynamic cell measurement algorithm setting column widths between 13 and 55 characters with title/KPI row isolation for instant readability in Microsoft Excel, Google Sheets, and LibreOffice.
- 📱 **Enhanced Mobile & Multi-Device Responsiveness:**
  - **Adaptive Breakdowns & Modals:** `CheckoutHistoryModal` automatically reflows its summary metrics into single-column cards on mobile viewports (< 640px) and 3-column rows on desktop.
  - **Smooth Horizontal Data Tables:** Minimum table widths (`min-w-[600px]` to `min-w-[760px]`) inside `overflow-x-auto` wrappers ensure comprehensive attendance and report tables scroll fluidly without compressing columns or cutting off timestamps.
  - **Adaptive Export Actions Bar:** Filter and export button groups (`Print`, `Excel`, `PDF`) automatically wrap or expand on small mobile screens.
- 📡 **Universal Application Logging & Observability Architecture:**
  - **Standardized Production Logging Format:** Every single system event explains **WHAT** happened, **WHY** it happened, **WHAT ACTION WAS TAKEN**, and **WHAT THE RESULT WAS** in a clean, human-readable structured block or machine-readable JSON format (`LOG_FORMAT=text` or `LOG_FORMAT=json`).
  - **Automated Security & Secret Redaction:** Built-in recursive data sanitization (`sanitize_dict`) strictly redacts passwords, tokens, API keys, hashes, and biometric templates, ensuring zero secret leakage to log outputs.
  - **Context-Correlated Request IDs:** Asyncio `contextvars` automatically generate and propagate unique `X-Request-ID` correlation identifiers through HTTP middleware and all downstream services.
  - **End-to-End Operational Observability:**
    - *Startup & Shutdown:* Logs database connection establishment, biometric handshake, and background tasks.
    - *Biometrics & Devices:* Identifies employee check-ins, unrecognized scans, unauthorized device access, slot assignments, and sensor wipes.
    - *Attendance Records:* Logs automatic check-ins/outs, 2-minute duplicate debounce rejects, cross-midnight closures, manual admin records, checkpoint edits, and record deletions.
    - *Security & Access Control:* Logs successful and failed logins, admin authorization enforcement, password changes, and credential updates.
    - *Leaves & Payroll:* Tracks leave applications, approvals, rejections, batch payroll generations, and manual payroll adjustments.

---

## Tech Stack


| Layer     | Technology                                                      |
|-----------|------------------------------------------------------------------|
| Frontend  | Next.js 14 (App Router), TypeScript, Tailwind CSS, Framer Motion |
| Animation | Framer Motion, Three.js (@react-three/fiber + @react-three/drei) |
| Charts    | Recharts                                                         |
| HTTP      | Axios                                                            |
| Backend   | FastAPI, Python 3.11+                                            |
| Database  | PostgreSQL (accessed using pgAdmin / SQLAlchemy asyncpg)          |
| Migration | Alembic async migrations                                         |
| Reports   | ReportLab (PDF), openpyxl (Excel)                                |

---

## Folder Structure

```
Smart_Attendance_System/
├── client/                  # Next.js 14 Frontend
│   └── src/
│       ├── app/             # App Router pages
│       │   ├── admin/       # Admin portals (dashboard, attendance, employees, payroll, holidays, reimbursements, advances, amendments, reports, settings, database)
│       │   └── employee/    # Employee portals (dashboard, attendance, leaves, holidays, reimbursements, advances)
│       ├── components/      # Reusable UI components & layouts (AdminSidebar, EmployeeSidebar, Navbar, Modals)
│       ├── services/        # Axios API services (api.ts with typed modular clients)
│       ├── hooks/           # Custom React hooks (useAuth, useNotifications, etc.)
│       └── assets/          # Images, fonts, styles
├── server/                  # FastAPI Backend
│   ├── main.py              # FastAPI app initialization, CORS, router mounting, exception handlers
│   ├── config.py            # Pydantic Settings class
│   ├── database/
│   │   └── connection.py    # Async db engine, sessionmaker, Base class, get_db
│   ├── models/              # SQLAlchemy ORM models
│   │   ├── employee.py      # Employee model (with is_billable, relations)
│   │   ├── attendance.py    # Attendance & Session models (with WEEKLY_OFF status)
│   │   ├── payroll.py       # Payroll model (snapshot, rates, reimbursements, advance balances)
│   │   ├── holiday.py       # Company Holiday model (unique per date & company)
│   │   ├── advance.py       # SalaryAdvance & AdvanceRecovery models
│   │   ├── reimbursement.py  # Reimbursement claims model
│   │   └── amendment.py     # Late & Leave dispute amendment models
│   ├── schemas/             # Pydantic v2 validation schemas
│   │   ├── employee.py, attendance.py, payroll.py
│   │   ├── holiday.py, advance.py, reimbursement.py, amendment.py
│   ├── routes/              # FastAPI router endpoints
│   │   ├── auth.py, employees.py, attendance.py, leave.py, payroll.py
│   │   ├── holiday.py, reimbursement.py, advance.py, amendment.py
│   │   ├── reports.py, device.py, settings.py, database.py
│   ├── services/            # Core business services
│   │   ├── attendance_service.py # Shift rules, Sunday weekly-off immunity, absence sync
│   │   ├── payroll_service.py    # Authoritative payroll math engine, daily OT flooring, advance recovery
│   │   ├── pdf_service.py        # ReportLab payslips & attendance reports
│   │   └── excel_service.py      # openpyxl multi-session attendance & payroll exports
│   ├── dependencies/        # Route dependencies (auth, role guard, device key guard)
│   ├── utils/               # Helper utilities (time calculations, centralized logger)
│   │   ├── time_utils.py    # Date, working days, and shift duration helpers
│   │   └── logger.py        # Centralized executive structured logger
│   ├── tests/               # Backend automated pytest suite
│   │   ├── test_payroll_comprehensive.py # Overtime, absent deductions, late deductions, advances
│   │   ├── test_attendance_manual_and_stats.py # Attendance, Sunday rules, statistics
│   │   └── test_logger.py   # Logging format & sanitization tests
│   └── migrations/          # Alembic async migration environment
├── uploads/                 # Secure document storage (reimbursements, not committed to git)
├── myenv/                   # Python virtual environment (NOT committed)
├── requirements.txt         # Backend libraries
├── alembic.ini              # Alembic config file
├── .gitignore
└── README.md
```

---

## Setup Instructions

### Prerequisites
- Node.js >= 18
- Python >= 3.11
- PostgreSQL Server & pgAdmin

### Backend Setup

1. **Activate Virtual Environment:**
   ```powershell
   # Windows (Powershell)
   .\myenv\Scripts\activate
   
   # Linux/Mac
   source myenv/bin/activate
   ```

2. **Install Python Dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Configure Environment Variables:**
   Create a `server/.env` file in the `server` directory:
   ```env
   DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/smart_attendance
   JWT_SECRET=your_jwt_secret_key_here
   JWT_ALGORITHM=HS256
   DEVICE_API_KEY=esp32_device_secret_key
   STANDARD_WORK_HOURS=8
   LATE_THRESHOLD_MINUTES=30
   OT_MULTIPLIER=1.5
   LOG_FORMAT=text
   FRONTEND_URL=http://localhost:3000
   ```
   *(Update `DATABASE_URL` with your actual pgAdmin PostgreSQL username, password, host, and port)*

4. **Create the Database:**
   Open pgAdmin, connect to your PostgreSQL instance, and create a database named `smart_attendance`.

5. **Run Migrations:**
   With the virtual environment activated, run:
   ```bash
   alembic upgrade head
   ```

6. **Start the FastAPI Server:**
   ```bash
   cd server
   uvicorn main:app --reload
   ```
   API is accessible at `http://127.0.0.1:8000`. Swagger docs are at `http://127.0.0.1:8000/docs`.

### Frontend Setup
1. Navigate to the client directory:
   ```bash
   cd client
   ```
2. Install Node packages:
   ```bash
   npm install
   ```
3. Start the Next.js development server:
   ```bash
   npm run dev
   ```
   Frontend is accessible at `http://localhost:3000`.

---

## Run Commands

- **Run Backend:** `uvicorn main:app --reload` (inside `server/`)
- **Run Frontend:** `npm run dev` (inside `client/`)
- **Run Migrations:** `alembic upgrade head` (from project root)
- **Run Backend Tests:** `pytest -v server/tests/` (verifies overtime calculation, absent/late deductions, advance recovery, and Sunday rules)
- **Frontend Typecheck:** `npx tsc --noEmit` (inside `client/`)


---

## Installed Libraries

### Backend (Python)
- `fastapi` & `uvicorn` — Web server & API routing
- `sqlalchemy` & `asyncpg` — Async PostgreSQL ORM and database driver
- `alembic` — Database migrations
- `python-jose` & `passlib` & `bcrypt` — JWT token generation & secure bcrypt password hashing
- `python-multipart` — Multipart form-data parser for reimbursement receipt file uploads
- `pydantic` & `pydantic-settings` — Data validation and configuration management
- `reportlab` — PDF generation (itemized payslips and executive attendance reports)
- `openpyxl` — Excel spreadsheet creation (reports)
- `httpx` — Asynchronous HTTP clients
- `pytest` & `pytest-asyncio` — Automated unit and integration test framework
- `aiosqlite` — Async SQLite driver for isolated in-memory test database execution
- `pypdf` — PDF text and metadata verification in automated payslip tests

### Frontend (NPM)
- `next` (v14.2.35) — React framework with App Router
- `react` & `react-dom` (v18) — Core UI framework
- `framer-motion` (v11.18.2) — Fluid animations and toast transitions
- `three` & `@react-three/fiber` & `@react-three/drei` — 3D interactive hardware canvas
- `lucide-react` — Icon system
- `axios` — HTTP client with interceptors
- `recharts` — Dashboard analytics charts
- `tailwindcss` — Utility-first styling

---

## Environment Variables

- `DATABASE_URL`: PostgreSQL connection string (asyncpg driver format).
- `JWT_SECRET`: Random hash key used to sign session cookies and headers.
- `JWT_ALGORITHM`: Cryptographic signature format (e.g., HS256).
- `DEVICE_API_KEY`: API key header string verified by the ESP32 hardware client.
- `STANDARD_WORK_HOURS`: Daily standard shift duration (default 8).
- `LATE_THRESHOLD_MINUTES`: Grace period minutes before check-in is considered late.
- `OT_MULTIPLIER`: Work overtime rate factor (default 1.5).
- `FRONTEND_URL`: CORS origin allowed for the Next.js app.

---

## API Details

### Authentication & Admin Credentials Management
- `POST /api/auth/login` — Log in employee or admin and set HTTPOnly token cookie.
- `POST /api/auth/logout` — Clear session token.
- `GET /api/auth/me` — Return current logged-in employee or admin profile (JWT required).
- `PUT /api/auth/credentials` — Allows authenticated administrator to update their email address and/or reset their password, verified against their current password.
- `PUT /api/auth/change-password` — Change password for currently authenticated user.
- `POST /api/auth/reset-password` — Unauthenticated/emergency password reset verified by current password or master JWT secret key.

### Real-Time Notifications & Session Archiving
- Real-time hardware punch, check-in/out, and leave events streamed over WebSocket (`/ws/client`).
- Notification popover includes **Live Feed** and persistent **Session History Archive** tabs.
- Clicking "Mark all read" removes notifications from the active badge and archives them into persistent session storage (`localStorage`), preserving audit records across reloads.

### System Administrator vs Employee Separation
- Dedicated **System Admin Portal** vs **Employee Portal** toggle in the login panel.
- System Administrator is an administrative root account and is **not treated as a roster punch employee**.
- Admin credential management in **Settings** allows changing login email and updating the administrator password directly.

### Employees (Admin only)
- `GET /api/employees` — List all active employees (supports pagination, search, department filters, and `is_billable` boolean filter).
- `POST /api/employees` — Create new employee profile with `is_billable` classification.
- `GET /api/employees/{id}` — Get employee details including billable status.
- `PUT /api/employees/{id}` — Update employee details including `is_billable` flag.
- `DELETE /api/employees/{id}` — Soft delete (sets `is_active=False`).
- `GET /api/employees/{id}/summary` — Overview of attendance logs and payroll.

### Company Holiday Calendar (Admin & Employee)
- `GET /api/holidays` — List company holidays filterable by `year`, `month`, and `company_name`.
- `POST /api/holidays` — Add a new company holiday with date, name, description, holiday type, and company name (Admin only; prevents duplicates).
- `GET /api/holidays/{id}` — Get holiday details.
- `PUT /api/holidays/{id}` — Edit an existing company holiday (Admin only).
- `DELETE /api/holidays/{id}` — Delete a company holiday (Admin only).

### Employee Reimbursements (Admin & Employee)
- `GET /api/reimbursements` — List reimbursement claims (filter by `status`, `employee_id`, `from_date`, `to_date`).
- `POST /api/reimbursements` — Submit a new reimbursement request with `amount`, `category`, `description`, and `document` attachment (PDF, JPG, PNG <= 5MB).
- `GET /api/reimbursements/{id}` — Retrieve reimbursement claim details.
- `PUT /api/reimbursements/{id}/review` & `PUT /api/reimbursements/{id}/status` — Review and transition claim status between `pending`, `approved`, `rejected`, and `paid` (Admin only; unbinds payroll if reverted from paid).
- `PUT /api/reimbursements/{id}` — Edit an existing reimbursement claim (amount, category, description, receipt). Employees editing an approved or paid claim automatically reset status to `pending` requiring administrative re-approval before payroll inclusion.
- `DELETE /api/reimbursements/{id}` — Delete / withdraw reimbursement claim (supported for admins and employee owners across all statuses, including paid claims).
- `GET /api/reimbursements/{id}/document` — Securely stream receipt file attachment with token-based access control (no unrestricted public URLs).

### Advance Salary Management (Admin & Employee)
- `GET /api/advances` — List salary advance disbursements with cumulative balance metrics.
- `POST /api/advances` — Disburse a new salary advance with `amount`, `disbursed_date`, `notes`, and optional recovery terms (Admin only).
- `GET /api/advances/employee/{employee_id}/balance` — Get real-time outstanding advance balance for an employee.
- `GET /api/advances/my` — Employee view of their personal salary advances and remaining balance.

### Late Mark & Leave Dispute Amendments
- `GET /api/amendments/late` — List late mark explanation disputes (Admin review).
- `POST /api/amendments/late` — Employee submits explanation/reason for a late mark on an attendance record.
- `PUT /api/amendments/late/{id}/review` — Admin reviews explanation and approves (waiving late penalty) or rejects dispute.

### Attendance
- `GET /api/attendance` — Get history with multi-filter support (`date`, `start_date`, `end_date`, `month`, `year`, `department`, `employee_id`, `status`, `size` up to 1000). Sundays are categorized under `weekly_off` with zero overtime and zero penalties.
- `GET /api/attendance/export` — Export attendance (single day or full month from day 1 to end date) into Excel (.xlsx) or PDF (.pdf) format with complete check-in / check-out timestamps.
- `GET /api/attendance/today` — Active check-ins logged for the current date.
- `GET /api/attendance/live` — Feed of the last 20 check-in/out events.
- `POST /api/attendance` & `POST /api/attendance/manual` — Manually insert attendance log with automatic calculation of shift working hours, overtime hours, and late minutes past 9:00 AM (Admin only).
- `PUT /api/attendance/{id}` — Override existing check-in/out entry (Admin only).
- `GET /api/attendance/stats/today` — Metrics summary counts, today's overtime hours, today's late hours & minutes, and monthly cumulative overtime/late stats for dashboard command centers (Admin only).

### Health & Keep-Alive Wake-Up (Cron Jobs & Uptime Monitors)
- `GET, HEAD /ping` — Ultra-lightweight keep-alive ping returning a 2-byte plain text response (`OK`). Designed specifically for **cron-job.org**, UptimeRobot, or pingers with strict response size limits to prevent "output too large" errors.
- `GET, HEAD /api/ping` — Canonical API ping endpoint returning the same 2-byte `OK` response.
- `GET, HEAD /health` — Keep-alive wake-up ping for cron jobs (e.g. cron-job.org, UptimeRobot, Render pinger). Executes a database ping (`SELECT 1`), keeps PostgreSQL connection pool active, and returns server uptime status and timestamp. Supports `?format=text` for a lightweight `OK` response and `HEAD` for 0-byte header responses.
- `GET, HEAD /api/health` — Canonical API health check endpoint matching the same wake-up contract.

### Biometric & RFID ESP32 Tronix Device (WebSocket + REST)
- `ws://<HOST>:8000/ws/device` — Persistent outbound WebSocket connection for ESP32 hardware client. Enables real-time bidirectional messaging from ANY Wi-Fi network, mobile hotspot, or remote office.
- `ws://<HOST>:8000/ws/client` — Real-time WebSocket feed for web browser clients (live LCD mirror, sensor step animations, online status).
- `POST /api/device/checkin` — Dual punch receiver via `fingerprint_id` (1–127) OR `rfid_uid` (X-Device-Key required).
- `POST /api/device/enroll/start` — Initiate interactive hardware enrollment session and reserve next free fingerprint slot.
- `GET /api/device/enroll/poll` — Polled periodically by ESP32 over local Wi-Fi to receive pending enrollment tasks (REST mode).
- `POST /api/device/enroll/step` — State event reporter invoked by ESP32 (scan 1, lift finger, scan 2, store template, scan RFID).
- `GET /api/device/enroll/status` — Live status poll endpoint for the web frontend to render virtual 16x2 LCD and telemetry.
- `POST /api/device/enroll/finalize` — Finalize employee creation with synced hardware fields and custom company details.
- `POST /api/device/enroll/cancel` — Abort active enrollment session and reset device.

### ESP32 Firmware Options & Remote Network Setup
- **Firmware Files:**
  - `firmware/attendace_device_tronix_ws.ino` — **WebSocket Version (Recommended)**: Works across different Wi-Fi networks, mobile hotspots, and remote branch locations with zero-latency full duplex streaming.
  - `firmware/attendace_device_tronix_wifi.ino` — **HTTP REST Version**: Operates via local LAN HTTP polling.
- **Hardware Pinouts:**
  - R307S Fingerprint: `HardwareSerial(2)` on GPIO 16 (RX), GPIO 17 (TX), 57600 baud.
  - RC522 RFID: SPI on SCK 18, MISO 19, MOSI 23, SS 5, RST 4.
  - 16x2 I2C LCD: Address `0x27` on SDA 21, SCL 22.
  - DS3231 RTC: I2C on SDA 21, SCL 22.
  - Buzzer: GPIO 27.
- **How It Works Across Different Wi-Fi Networks:**
  - **Local LAN Mode:** Set `WS_HOST = "172.20.176.83"`, `WS_PORT = 8000`, `USE_SSL = false`.
  - **Remote WAN / Anywhere in the World Mode:**
    1. Start a free public tunnel on your PC:
       ```bash
       # Using ngrok:
       ngrok http 8000
       # Or using Cloudflare Tunnel:
       cloudflared tunnel --url http://localhost:8000
       ```
    2. In `attendace_device_tronix_ws.ino`, set:
       ```cpp
       const char* WS_HOST = "your-subdomain.ngrok-free.app"; // public domain
       const int   WS_PORT = 443;
       const bool  USE_SSL = true;
       ```
    3. The ESP32 can now be connected to mobile hotspot, mobile 4G dongle, or a friend's Wi-Fi miles away, and it will stay connected and push real-time biometric enrollment and punches to your dashboard!

### Leaves
- `GET /api/leave` — List leaves.
- `POST /api/leave/request` — Submit leave request.
- `GET /api/leave/{id}` — Get single leave request details.
- `PUT /api/leave/{id}/approve` — Approve pending request (Admin only).
- `PUT /api/leave/{id}/reject` — Reject pending request (Admin only).
- `DELETE /api/leave/{id}` — Cancel/withdraw leave request (employees withdraw own pending; admins delete any and cleanup attendance).
- `GET /api/leave/my-balance` — Current employee's remaining leave balances for the calendar year.
- `GET /api/leave/balance/{employee_id}` — Remaining balances for leave categories.

### Employee Self-Service
- `GET /api/attendance/my` — Logged-in employee's monthly attendance records.
- `GET /api/attendance/my-stats` — Logged-in employee's monthly present/absent/late/leave statistics.
- `GET /api/payroll/my` — Logged-in employee's payroll and payslip history.
- `GET /api/leave/my-balance` — Logged-in employee's quota balance.
- `GET /api/advances/my` — Logged-in employee's advance balance and history.
- `GET /api/reimbursements` — Logged-in employee's reimbursement submissions.

### Payroll & Calculation Engine
- `POST /api/payroll/generate/{year}/{month}` — Batch generate monthly payroll for all active employees (Admin only).
- `GET /api/payroll` — List finalized payroll lines with itemized earnings, deductions, and snapshots.
- `GET /api/payroll/my` — List current logged-in employee's payslips.
- `GET /api/payroll/calculate-preview` — Authoritative preview endpoint returning the complete mathematical calculation breakdown for an employee, year, month, and custom rates without modifying database state.
- `POST /api/payroll/finalize-save` — Save and finalize an authoritative payroll record with full JSON calculation snapshot, advance salary recovery execution, and reimbursement reconciliation.
- `GET /api/payroll/preview/{employee_id}` — Legacy preview endpoint maintained for backward compatibility.
- `POST /api/payroll/manual-save` — Save or override an individual employee's customized payroll line item.
- `PUT /api/payroll/{id}/mark_paid` — Mark payroll status as paid/unpaid (Admin only).
- `GET /api/payroll/payslip/{payroll_id}` — Itemized binary PDF payslip download.

### Reports (Admin only)
- `GET /api/reports/attendance/detailed-logs` — Detailed punch-by-punch attendance records across any date range or month.
  - **Query Parameters:** `start_date`, `end_date`, `month`, `year`, `department`, `employee_id` (single employee filtering), `status` (`present`, `late`, `absent`, `half_day`, `leave`, `wfh`), `format` (`json`, `excel`, `pdf`).
  - **Single Employee Mode:** When `employee_id` is supplied, dynamically generates an individual employee attendance report with customized document header, employee metadata subtitle (Name, ID, Department, Designation), and employee-specific file naming (e.g. `Attendance_Report_EMP001_John_Doe_20261001_to_20261031.xlsx` / `.pdf`).
  - **All Employees Mode:** When no employee is selected, generates the company-wide attendance log roster.
- `GET /api/reports/attendance/daily` — Daily attendance report with support for `department`, `employee_id`, and `status` filters. Outputs JSON or binary Excel/PDF downloads.
- `GET /api/reports/attendance/monthly` — Monthly attendance report summary with support for `department` and `employee_id` filters. Outputs JSON or binary Excel/PDF downloads.
- `GET /api/reports/payroll` — Monthly payroll summary report with support for `department` and `employee_id` filters. Outputs JSON or binary Excel/PDF downloads.


### System Settings (Admin only)
- `GET /api/settings` — Retrieve standard shift window hours, late grace threshold, overtime pay multiplier, and ESP32 authorization key.
- `PUT /api/settings` — Dynamically update active settings in-memory and write changes to the `.env` configuration file.

### Database Vault & Explorer (Admin only)
- `POST /api/database/verify-access` — Re-authenticates administrator with account password to unlock the elevated database vault.
- `GET /api/database/overview` — Live NeonDB serverless database health, PostgreSQL engine version, total storage size, and table row counts.
- `GET /api/database/tables/{table_name}/schema` — Column specifications, SQL data types, primary keys, and nullability.
- `GET /api/database/tables/{table_name}/data` — Paginated and searchable raw table records with column sorting and password hash masking.
- `POST /api/database/query` — Safe, read-only SQL query runner (`SELECT` and `WITH` statements only with query execution metrics).
- `GET /api/database/tables/{table_name}/export` — Direct CSV table export download.

---

## Payroll Calculation Engine & Payslip Structure

The authoritative payroll calculation engine connects actual monthly attendance records, leave quotas, company holidays, advance salary accounts, and approved expense reimbursements into an exact mathematical breakdown. Hardcoded, generic, or fabricated values are completely removed.

---

### 1. Calculation Logic & Mathematical Formulas (18-Row Authoritative Formula Sheet)

Both automated batch payroll generation and the interactive manual calculator modal operate on the exact 18-row authoritative mathematical formula sheet:

| Row # | Metric Description & Symbol | Origin & Data Source | Mathematical Formula / Calculation Contract |
| :---: | :--- | :--- | :--- |
| **1** | **Monthly Salary ($S$)** | Employee Master | Fixed contractual base salary from employee master record. |
| **2** | **Total Working Days ($T$)** | Calendar | Total calendar days in the billing month (e.g. 31, 30, 28/29). |
| **3** | **Week Off ($WO$)** | Calendar | Total count of Sundays occurring in the billing month. |
| **4** | **Holiday ($H$)** | Holiday Master | Approved company holidays in the month (excluding Sundays). |
| **5** | **Expected Working Days ($EWD$)** | Formula | $$EWD = T - WO - H$$ |
| **6** | **Salary Per Day ($SPD$)** | Formula | $$SPD = \frac{S}{EWD}$$ |
| **7** | **Salary Per Hour ($SPH$)** | Formula | $$SPH = \frac{SPD}{8}$$ *(based on standard 8-hour shift)* |
| **8** | **Leaves / Absent ($A$)** | Attendance Hardware | Unexcused absent days fetched from hardware biometric records. |
| **9** | **Actual Working Days ($WD$)** | Formula | $$WD = T - WO - H - A = EWD - A$$ |
| **10** | **Extra Working Hours ($EWH$)** | Attendance System | Eligible daily overtime hours (shift excess $> 1\text{h}$, floored, 0 on Sun). |
| **11** | **Late Entry ($LE$)** | Attendance Hardware | Total late punch-ins recorded by the biometric hardware. |
| **12** | **Amendments for Late Entry ($ALE$)** | Disputes & Waivers | Approved late arrival dispute explanations waived by administration. |
| **13** | **Final Late Entry ($L$)** | Formula | $$L = \max(0, LE - ALE)$$ |
| **14** | **Payout For Working Days ($PWD$)** | Formula | $$PWD = WD \times SPD$$ |
| **15** | **Payout For Extra Working Hours ($PEWH$)** | Formula | $$PEWH = EWH \times SPH$$ |
| **16** | **Penalty / Debt ($D$)** | Formula | $$D = (L \times \text{LateRate}) + \text{AdvanceRecovery} + \text{OtherDeductions}$$ |
| **17** | **Bonus / Credit / Reward ($C$)** | Formula | $$C = \text{IncentiveBonus} + \text{ApprovedReimbursements}$$ |
| **18** | **Final Salary ($FS$)** | Master Payout | $$FS = \max(0, PWD + PEWH - D + C)$$ |

#### Automated vs. Manual Calculator Operations:
- **Automated Batch Processing:** When clicking *Generate Payroll for Period*, the backend automatically executes this 18-row formula across all active employees, querying monthly attendance logs, dispute approvals, calendar Sundays, and holidays.
- **Interactive Manual Calculator Modal:** In the admin payroll view, clicking *Manual Payroll Calculator* loads the employee's pre-filled 18-row formula sheet. The administrator can inspect every component, manually adjust any value in-place, observe real-time recalculation of downstream rows, and permanently finalize the custom calculation snapshot into the database.

5. **Approved Expense Reimbursements:**  
   Only reimbursement requests reviewed and marked with status `approved` are eligible. Pending and rejected claims are strictly excluded:
   $$\text{Reimbursements Addition} = \sum \text{Approved Employee Claims}$$

6. **Advance Salary Disbursal & Recovery:**  
   Tracks historical advance disbursements. During monthly payroll processing, the administrator chooses the recovery option:
   - **Full Recovery:** Recovers $100\%$ of the outstanding advance balance (capped at net payable capacity).
   - **Partial Recovery:** Recovers an admin-specified fixed amount.
   - **No Recovery:** Defers deduction, recovering ₹0 for the current cycle.
   $$\text{Advance Balance Remaining} = \text{Prior Balance} - \text{Advance Recovered}$$

7. **Net Payable Salary Breakdown:**  
   $$\text{Total Additions} = \text{Base Salary} + \text{OT Pay} + \text{Approved Reimbursements} + \text{Bonus}$$
   $$\text{Total Deductions} = \text{Absent Deduction} + \text{Late Deduction} + \text{Advance Recovered} + \text{Other Deductions}$$
   $$\text{Final Payable Salary} = \max(0, \text{Total Additions} - \text{Total Deductions})$$

---

### 2. Itemized Payslip Breakdown (Real Production Example)

The table below illustrates an exact itemized payslip breakdown for an employee in a 31-day month (October 2026, 26 scheduled work days, base salary ₹17,000):

| Component | Amount | Type | Calculation / Rule Applied |
| :--- | :---: | :---: | :--- |
| **Basic Salary** | **+ ₹17,000** | Earning | Fixed contractual monthly base salary from employee master record. |
| **Overtime Pay** | **+ ₹410** | Earning | 2 payable OT hours ($2\text{ hrs} \times ₹205/\text{hr}$). (Day 1: 1h 45m $\rightarrow$ 1h; Day 2: 2h 10m $\rightarrow$ 2h; Day 3: 45m $\rightarrow$ 0h). |
| **Approved Reimbursements** | **+ ₹1,250** | Earning | Approved travel & client meal expense claims with verified receipts. |
| **Performance Bonus** | **+ ₹500** | Earning | Discretionary monthly incentive awarded by administrator. |
| **Absent Days Deduction** | **− ₹3,280** | Deduction | 5 unexcused absent days ($5\text{ days} \times ₹656/\text{day}$). |
| **Late Mark Deduction** | **− ₹1,000** | Deduction | 5 applicable late marks ($5\text{ entries} \times ₹200/\text{entry}$). |
| **Advance Salary Recovery** | **− ₹2,000** | Deduction | Partial recovery chosen from prior ₹5,000 advance balance (₹3,000 carries forward). |
| **Other Deductions** | **− ₹0** | Deduction | Explicit manual adjustment (if any). |
| **Net Disbursed Salary** | **₹12,880** | **Take-Home** | Net salary disbursed to employee's bank account. |

#### Complete Mathematical Verification:
1. **Total Additions:**  
   $$\text{Basic (₹17,000)} + \text{OT Pay (₹410)} + \text{Reimbursements (₹1,250)} + \text{Bonus (₹500)} = \mathbf{₹19,160}$$
2. **Total Deductions:**  
   $$\text{Absent (₹3,280)} + \text{Late (₹1,000)} + \text{Advance (₹2,000)} = \mathbf{₹6,280}$$
3. **Net Take-Home Salary:**  
   $$\text{Total Additions (₹19,160)} - \text{Total Deductions (₹6,280)} = \mathbf{₹12,880}$$

---

### 3. State Isolation & Audit Snapshots

- **State Isolation:** Modifying parameters or previewing calculations inside the **Manual Payroll Calculator** modal operates on isolated component state and read-only backend preview endpoints (`/api/payroll/calculate-preview`). It never modifies historical payroll, live attendance punches, or employee configurations until explicitly finalized.
- **Audit Snapshots:** When finalized via `/api/payroll/finalize-save`, the backend executes an atomic transaction writing the payroll record, archiving a complete JSON calculation snapshot (`calculation_snapshot`), recording the advance recovery ledger entry, and marking included reimbursements as paid.

---


## Production Cloud Deployment (Cloudflare + Render + Neon DB)

This application is built for high-performance production hosting across:
- **Database:** [Neon DB](https://neon.tech) (Serverless PostgreSQL with auto-scaling & pooling)
- **Backend:** [Render](https://render.com) (FastAPI web service with native WebSocket support)
- **Frontend:** [Cloudflare Pages](https://pages.cloudflare.com) (Global edge CDN for Next.js 14)
- **IoT Device:** ESP32 Tronix connecting over secure `wss://` from any location

```
+--------------------------+       WSS (Port 443)      +---------------------------------+
|   ESP32 Tronix Device    | ------------------------> |         Render Backend          |
| (Mobile Hotspot/Any WiFi)|                           |     (FastAPI + WebSockets)      |
+--------------------------+                           +---------------------------------+
                                                                  |                ^
                                                   SSL Connection |                | HTTPS & WSS
                                                                  v                |
                                                      +----------------+   +----------------------+
                                                      |    Neon DB     |   |   Cloudflare Pages   |
                                                      | (PostgreSQL)   |   |   (Next.js Frontend) |
                                                      +----------------+   +----------------------+
```

### 1. Database Setup on Neon DB
1. Create a free account at [neon.tech](https://neon.tech) and create a new project.
2. Under **Connection Details**, copy your connection string (e.g., `postgresql://username:password@ep-xyz-pooler.region.neon.tech/neondb?sslmode=require`).
3. *(The backend automatically converts `postgresql://` to `postgresql+asyncpg://` and handles SSL arguments with connection pre-pinging).*

### 2. Backend Deployment on Render
1. Push your repository to GitHub.
2. In [Render Dashboard](https://dashboard.render.com), click **New +** $\rightarrow$ **Blueprint** (or **Web Service**).
   - If using **Blueprint**, select `render.yaml` in this repository for 1-click provisioning!
   - If setting up manually:
     - **Environment:** Python 3
     - **Build Command:** `pip install -r requirements.txt`
     - **Start Command:** `sh -c "alembic upgrade head && uvicorn server.main:app --host 0.0.0.0 --port $PORT"`
3. Add the following **Environment Variables** in Render:
   - `DATABASE_URL`: *(Your Neon DB connection string)*
   - `JWT_SECRET`: *(A random 64-character secret string)*
   - `DEVICE_API_KEY`: `esp32_device_secret_key`
   - `FRONTEND_URL`: `https://your-project.pages.dev` *(Your Cloudflare Pages domain)*
4. Once deployed, Render will provide your public URL: `https://your-backend.onrender.com`.

> [!TIP]
> **24/7 Keepalive:** Render's free tier usually spins down after 15 minutes of inactivity. However, because the ESP32 maintains an open WebSocket connection with a 25-second keepalive ping, **your Render instance stays awake 24/7 automatically!**

### 3. Frontend Deployment on Cloudflare Pages / Workers
1. Go to [Cloudflare Dashboard](https://dash.cloudflare.com) $\rightarrow$ **Compute (Workers & Pages)** $\rightarrow$ **Create Application** $\rightarrow$ **Pages** $\rightarrow$ **Connect to Git** (or deploy via Wrangler).
2. Configure build settings:
   - **Option A: Root Directory (Repository Root `/`)**
     - **Build command:** `npm run build` (which runs `npm --prefix client install && npm --prefix client run build`)
     - **Build output directory:** `client/out`
   - **Option B: Subdirectory (`client`)**
     - **Root directory:** `client`
     - **Build command:** `npm run build`
     - **Build output directory:** `out`
3. Under **Environment variables**, add:
   - `NEXT_PUBLIC_API_URL`: `https://smart-attendance-backend-tzp4.onrender.com`
   - `NEXT_PUBLIC_WS_URL`: `wss://smart-attendance-backend-tzp4.onrender.com/ws/client`
4. Deploy! Your web application will be live across Cloudflare's global edge network.

### 4. ESP32 Tronix Firmware Configuration
Open [`firmware/attendace_device_tronix_ws.ino`](file:///c:/Users/Hi/Desktop/Smart_Attendance_System/firmware/attendace_device_tronix_ws.ino) in Arduino IDE:
1. Set your Wi-Fi credentials (can be home Wi-Fi, office Wi-Fi, or mobile 4G hotspot):
   ```cpp
   const char* WIFI_SSID     = "Your_WiFi_Name";
   const char* WIFI_PASSWORD = "Your_WiFi_Password";
   ```
2. Set the Render host under Option 2:
   ```cpp
   const char* WS_HOST       = "smart-attendance-backend-tzp4.onrender.com"; // Your Render domain (no https://)
   const int   WS_PORT       = 443;                         // Render SSL port
   const char* WS_PATH       = "/ws/device?device_id=ESP32_TRONIX_01&api_key=esp32_device_secret_key";
   const bool  USE_SSL       = true;                        // Enables wss:// secure encryption
   ```
3. Flash the code to your ESP32 board. The device will connect to your Render cloud server from any location in the world!

---

## Future Scope

- **Mobile App Companion:** React Native client for mobile requests and notifications.
- **Biometric Face Recognition:** Secondary validation layer to prevent proxy check-ins.
- **AI Anomaly Engine:** Auto flagging of inconsistent biometric check-ins.
- **Multi-Branch Centralization:** Support tracking across distinct geographic centers.