# FITTAU · Group 30

A Hebrew studio-management website for the database course. Open the extracted FitTau folder in PyCharm or a terminal. Python 3.10+, Flask, MySQL Connector/Python and a running MySQL Server 8.0.16+ are required. MySQL Workbench is convenient for the one-time import.

## First setup

1. Install the two Python dependencies in your project interpreter.

   ```powershell
   python -m pip install -r requirements.txt
   ```

2. In MySQL Workbench, connect to the server with a database creation account. Open **File → Open SQL Script**, choose **database.sql**, enable **Stop Script Execution on Errors**, and run the whole script once. It creates **fittau_submission** alongside existing databases with the original Phase A tables, keys, calendar, payments and grading accounts. Refresh the Schemas panel. If this database already exists, use the existing installation. For an existing Phase A database, point DB_NAME at that database and use its existing logins.

3. In PowerShell, set the connection for the same server and enter your own MySQL credentials. The application account needs SELECT, INSERT and UPDATE on the schema and DELETE on trainer_certifications. The defaults are shown below. Workbench must connect to the same host, port and schema to see the website's writes.

   ```powershell
   $env:DB_HOST = '127.0.0.1'
   $env:DB_PORT = '3306'
   $env:DB_NAME = 'fittau_submission'
   $env:DB_USER = Read-Host 'MySQL username'
   $env:DB_PASSWORD = [System.Net.NetworkCredential]::new('', (Read-Host 'MySQL password' -AsSecureString)).Password
   python app.py
   ```

4. Open **http://127.0.0.1:5000/**. In PyCharm you can set the same DB variables in your local Run Configuration for app.py. Use the Israel time zone for the application computer. If you use a different OS, set the same environment variables in its shell.

## Website accounts

These course accounts are included in the one-time SQL import.

| Role | Email | Website password |
|---|---|---|
| Manager | manager01@example.invalid | Studio-Manager30 |
| Member | member01@example.invalid | Studio-Member30 |
| Second member | member02@example.invalid | Studio-Member31 |

## Check persistence

Register using a new email. In Workbench, run the following query, replacing the email. A new signup appears immediately with is_approved = 0.

```sql
SELECT u.email, u.full_name, m.is_approved, m.health_signed
FROM fittau_submission.users AS u
JOIN fittau_submission.members AS m USING (user_id)
WHERE u.email = 'your-new-email@example.com';
```

Sign in as the manager and approve the account under מנויים. Sign in as the new member, sign the declaration, buy a plan and book an available workout. Stop Flask with Ctrl+C and run **python app.py** again in the same terminal. Sign in again to see the saved membership and reservation. A fresh terminal needs the connection settings again. Startup only starts Flask. The database is initialized exclusively by the manual SQL import.

## Course assumptions

Workouts last 60 minutes. Weeks run Sunday–Saturday. Weekly quotas and monthly free specials use the workout date. Paid membership and a signed declaration are checked at the time of a workout action. Renewal begins after the last purchased period, with inclusive end dates. Payments are recorded at the confirmed price. Cancellation restores a free entitlement but retains a paid charge. An existing registration cannot be recreated after cancellation.

The original class calendar covers 14 Dec 2026 through 25 Jan 2027 around the 11 Jan submission. After that date the manager can schedule another workout using לוח ושיבוצים. The five Phase A reports use the current cutoff, with already-booked future workouts included in the monthly entitlement report. Studio times are local and event timestamps are stored in UTC.

The Flask routes are in app.py, connection helpers in db.py, studio rules in studio.py and the five SQL queries in reports.py. PhaseA contains the original group PDF. The separate Group_30.pdf contains the Phase B hand-in details available locally.
