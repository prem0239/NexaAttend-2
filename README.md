# NexaAttend 2

[Open the NexaAttend 2 sign-in page](https://nexaattend-2.streamlit.app/)

Prem Bhoi’s Streamlit attendance app for teachers and students. Built from [Nexa-Attendance](https://github.com/prem0239/Nexa-Attendance/tree/34041b472b37652846043b6372f526f72edddfcf) with independent account login, one register per class period and a fresh interface.

## First class on the hosted app

The hosted portal uses Supabase Auth and persistent attendance records. The teacher and student workspaces open from the same sign-in form. Use a unique NexaAttend password with at least 12 characters.

1. **Teacher** — Sign in with an approved teacher email and open **Classes → Create a subject**. Enter a subject name, code and section. Share the class code or QR privately.
2. **Student** — Choose **Create account**, confirm the email, then sign in. Open **Join a class**, enter the class code and select **Request enrollment**.
3. **Teacher** — Check the student's name and email against your roster in **Classes → Pending approval**. Choose **Approve**. Open **Attendance**, select the subject, date and period, then review and confirm each mark before saving.
4. **Check the result** — Teachers can open **Records** to export a CSV. Students can open **History** to see their own marks.

In Supabase, accounts appear under **Authentication → Users**. The first successful app sign-in creates a profile in **Table Editor → schema nexa_v2 → people**. Check **members** for enrollment, **lectures** for class periods and **marks** for attendance. No attendance tables are expected in the public schema.

## Try the local demo

Running locally without school configuration uses fictional records and an in-memory database per browser session. It never needs a password, camera, microphone or school database. A refresh can reset the session.

1. Open **Teacher**, select a class and period, then choose **Review attendance**.
2. Asha appears in two sample photos and has one row. Dev has a face match and a voice match. Jay and Meera have uncertain matches. Voice-only evidence also needs review.
3. Double-click each **Review** status to select **Present** or **Absent**. Confirm and save. Try switching to another period, then back. Existing marks cannot be overwritten by another save.
4. Open **Records** and download a CSV. Use **Switch workspace** to see the student view in the same session.

The sample vectors exercise the decision logic. They do not measure recognition accuracy.

## Run locally

Use Python 3.12 on Linux x86-64. The original voice pipeline needs a C compiler for webrtcvad. On Windows, use WSL or install the C++ build tools first. The initial installation includes CPU PyTorch and the dlib models.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

On Windows PowerShell replace the activation line with `.\.venv\Scripts\Activate.ps1`.

## Deploy on Streamlit Community Cloud

Use repository `prem0239/NexaAttend-2`, branch `main`, entry point `app.py` and Python 3.12. Leave Secrets empty for the public demo. See the [deployment guide](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy). Do not put credentials or student data in this public repository.

## School mode

Start with a new staging project and fictional accounts. Keep the previous app and its database separate. No students or records are imported. Restrict access before using real student data.

1. Create a new Supabase project. Keep email confirmation enabled. Set the Auth **Site URL** to the deployed app URL and add it to the redirect allowlist. The [default mail service](https://supabase.com/docs/guides/auth/auth-smtp) only sends verification mail to project team members. Configure custom SMTP before opening registration to students. Do not give students dashboard access.
2. Open [schema.sql](src/database/schema.sql) and choose **Copy raw file**. In the **new project only**, open **SQL Editor → New query**, paste the entire file and run it once. The script creates the private `nexa_v2` schema, five tables and a dedicated `nexa_app` login. It stops if the role or schema exists. Keep this schema out of the public Data API.
3. The only result cell contains a private line beginning with `NEXA_DATABASE_PASSWORD`. Store it securely and use it in place of the example line below. Never share it in chat, a screenshot or a commit. If lost, an administrator can reset just this role with `\password nexa_app` in a trusted `psql` session. The app can insert attendance but has no permission to update or delete recorded marks. It checks the tables on startup.
4. In **Connect → Session pooler** copy the project-specific host, port and project reference. Replace the default username with `nexa_app.PROJECT-REF`. Use the project's publishable key for authentication. Keep the database password separate from the connection URL so special characters need no URL encoding.
5. Enter the settings below in **Streamlit Secrets** or a local ignored `.streamlit/secrets.toml`. Replace the examples privately. The administrator password and service role key are never needed by the app.

```toml
NEXA_MODE = "school"
SUPABASE_URL = "https://PROJECT-REF.supabase.co"
SUPABASE_PUBLISHABLE_KEY = "sb_publishable_REPLACE_ME"
NEXA_DATABASE_URL = "postgresql://nexa_app.PROJECT-REF@YOUR-POOLER:5432/postgres"
NEXA_DATABASE_PASSWORD = 'REPLACE_WITH_APP_ROLE_PASSWORD'
TEACHER_EMAILS = "teacher@example.invalid"
APP_URL = "https://YOUR-DEPLOYMENT.streamlit.app"
ENABLE_BIOMETRICS = false
```

### How school mode works

- Use a comma-separated allowlist for teacher emails. Assign the correct role before first sign-in. Changes to a stored account’s email or role require administrator reconciliation.
- A student requests enrollment with a class code. A teacher checks the account against the official roster and approves it. Only approved members are included. A student can leave a class without deleting past marks.
- One PostgreSQL transaction saves the whole roster. The key is class, local teaching date, period and student. A retry with identical marks adds nothing. Another set of marks for an existing period is rejected. Review all marks before saving. Corrections after saving require a separate authorized process.
- A school account must sign in through Supabase Auth. Optional camera verification compares only with that signed-in profile. No nearest-neighbor result can open another student’s account. The session expires in at most 45 minutes. This version does not implement a liveness detector.
- If biometric use is approved, enable it only after obtaining permission, establishing a retention and recovery process and calibrating with separate consented captures. Students can enroll and remove templates in **Recognition settings**. Use **Manual register** when biometric use is inappropriate. Administrators must provide account recovery if a student cannot complete an optional camera check. A verified account is still required after recovery.
- The backend stores derived face and voice vectors in the private database. It does not write raw uploads to disk. Protect database access and backups. Deleting templates does not erase existing backups. Treat both original and derived biometric data as sensitive.
- `FACE_DISTANCE`, `FACE_MARGIN`, `VERIFY_DISTANCE` and `VOICE_SIMILARITY` are experimental settings between 0 and 1. Defaults are illustrative. Measure wrong accepts, wrong rejects and ambiguous matches on held-out data before enabling. Voice clips need pauses and clear speech. Voice-only matches, missed students and ambiguous faces stay in review.

## Tests

Run with demo settings and no school credentials.

```bash
python -m unittest discover -s tests -v
python -m pip check
```

For an additional disposable PostgreSQL concurrency test on Linux run `python -m pip install pgserver==0.1.4` and `python tests/check_postgres.py`. It starts an isolated loopback database with generated credentials. The tests cover simulated sign-in, teacher and student screens, duplicate detections, roster checks, save retries and same-day lectures. They do not replace tests with a real school account and consented media.
