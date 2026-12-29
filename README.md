# NexaAttend 2

[Open the NexaAttend 2 sign-in page](https://nexaattend-2.streamlit.app/)

Prem Bhoi’s Streamlit attendance app for teachers and students. Built from [Nexa-Attendance](https://github.com/prem0239/Nexa-Attendance/tree/34041b472b37652846043b6372f526f72edddfcf) with independent account login, one register per class period and a fresh interface.

## First class on the hosted app

Students need a class code only for enrollment. They can sign in again with their private student pass. No email setup is needed for students.

1. **Teacher** — Choose **Teacher sign in** with your approved email. In **Classes → Create a subject**, enter a name, code and section. Share the class code or QR privately with the class.
2. **Student** — Choose **New student**, enter the class code, full name and roll number, then choose **Join class**. Copy the private pass into a password manager before continuing. The app shows it once. Use **Student sign in** on later visits.
3. **Teacher** — In **Classes → Pending approval**, check the roster and match the student's on-screen roll number and reference in person. Approve the matching request. Never ask for a private pass.
4. **Attendance** — Select the subject, date and period. Review and confirm each mark, then save. Teachers can download a CSV in **Records**. Students can check **History** after approval.
5. **Next subject** — Students with a pass should sign in and use **Join a class** with the next code. Use one roll number across subjects.

## Face sign in on one personal browser

With recognition enabled, approved students can use their camera after one-time setup.

1. Use **Student sign in** with the private pass. In **Recognition settings**, review the consent prompt. Choose **Capture a face sample**, take a clear solo photo and **Save settings**. A voice sample is optional.
2. In the same settings, confirm this is a personal browser and select **Link this browser**. Linking a new browser replaces the previous link. Avoid shared devices.
3. Next time select **Face sign in**, take a fresh photo and choose **Sign in with face**. The browser stores a random link for 30 days. Only its digest is stored in the private database. Login checks a single profile and never searches the class. A private pass remains available.
4. Three failed photos lock the shortcut. Use your pass to link again, edit samples or choose **Disable face sign in**. Clearing browser storage loses the shortcut. A new pass or face sample revokes the previous link. The separate optional face check on pass login still applies when selected.

A camera match is not liveness detection. A copied browser token and a convincing replay could lead to misuse. Keep browser access private. Raw login photos are processed in memory and never written to the attendance database.

## Teacher photo and voice attendance

Select **Attendance**, subject, date and period. Choose **Classroom photo**, **Voice attendance** or **Photo + voice**. Check the enrolled counts and obtain permission before capture. Use **Camera** for a class photo or **Upload photos** for existing classroom shots. For large groups, add closer views of each section. Each image should be JPEG or PNG under 12 MB and up to 16 megapixels. Use up to eight images total. For voice, have each person speak separately for 3–5 seconds with pauses.

**Review attendance** shows the detection and match counts. The register combines the evidence into one row per approved student. Confirm uncertain and voice-only results, correct any mistakes and choose **Save attendance**. A student missing from the image is never automatically marked absent. **Manual / check-in** remains available without recording.

## Mark yourself present

1. The teacher selects **Attendance**, the subject, today's date (India time) and period, then **Open check-in**. Share the eight-character code with students in the room. It expires in five minutes.
2. Approved students open **My classes**, select **Refresh classes** to see open periods, enter the attendance code under the matching subject and choose **Mark myself present**. Each student gets one submission per period. The class join code is separate.
3. The teacher can choose **Refresh check-ins** to see the count and **Close check-in** to stop submissions early. **Review attendance** also closes check-in. For phones, enable **Mobile review** before opening the register. Check submissions against the class before saving. A shared code alone cannot prove physical presence. Discarding the draft and reopening check-in retains existing submissions. Saving replaces temporary check-ins with the final register. Students can see their marks in **History**.

## Attendance reports

Teachers can open **Records**, pick a month or all months, then choose **Lecture details** or **Student summary**. The summary uses the saved marks for each account, so students with the same name stay separate. Students can filter their own **History** by subject and month. **Download CSV** exports the selected view. Pending check-ins appear only after the teacher saves the lecture.

## Lost or exposed student pass

1. In **Student sign in → Forgot student pass?**, enter the code of an approved class and your roll number. Select **Request new pass**. Keep that tab open.
2. Show the reference in person. The teacher opens **Classes**, selects the subject and clicks **Refresh requests** under **Student pass recovery**. Verify the student against the register and match the exact reference before selecting **Approve reset**. Reject unfamiliar requests.
3. In the original tab, select **Check approval** within 15 minutes of requesting. Save the replacement pass privately and continue. If the tab was lost, request again. Only three pending requests per student are allowed at once. For students with only a pending enrollment, ask the teacher to decline that enrollment before joining again.

Approval invalidates the previous pass across all classes. Open sessions are checked on the next interaction. The student ID, optional face check, memberships and marks stay unchanged. Only digests of the replacement pass and claim token are stored in PostgreSQL.

## Teacher password reset

Choose **Teacher sign in → Forgot password?** and enter your approved teacher email. Select **Send reset email**, then open the latest **Reset Password** email. Check spam if needed. Follow the link and choose a new NexaAttend password of at least 12 characters. Sign in with that password and leave registration unchecked. Never share the link or password. Registering again does not change an existing password.

The app requests a Supabase PKCE reset with the HTTPS `APP_URL` as the destination. Each email opens a separate tab. Only the one-time verifier and request information are kept in the server process while waiting for the callback. Finish within 15 minutes. An app restart or a different replica invalidates a pending request, so use a single instance or provide a shared expiring verifier store before scaling out. Request a fresh reset after an expired link. The reset creates no attendance session, makes no changes to the register and requires no admin key.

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

1. Create a new Supabase project. Keep email confirmation enabled. Set the Auth **Site URL** to the deployed app URL and add it to the redirect allowlist. The [default email service](https://supabase.com/docs/guides/auth/auth-smtp) can confirm the project owner's teacher email. Additional teachers outside the project team need an email provider for registration. Students use passes and need no dashboard access.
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

- Use a comma-separated allowlist for teacher emails. For first-time registration, choose **Teacher sign in → Register an approved teacher email** and confirm the email. Existing confirmed email accounts still work on that screen. Assign the correct role before first sign-in. Changes to a stored account’s email or role require administrator reconciliation.
- A valid class code creates a pending enrollment. The app serializes requests per class and blocks duplicate roll numbers while pending or approved. Only approved members are included in the register. Leaving a class preserves past marks.
- Teacher logins use Supabase Auth. Student passes use the same private Supabase PostgreSQL database and do not create entries in **Authentication → Users**. In the existing `nexa_v2.people` table, the `email` field holds a public roll number and reference for pass accounts. Their IDs use a separate prefix and a SHA-256 digest of a randomly generated 160-bit pass. The pass itself is never written to the database. Do not put passes in links, messages, exports or logs.
- Membership is stored in `members`, class periods in `lectures` and attendance in `marks`. Check-ins use `checkin_windows` and `student_checkins`. Pass replacement uses `student_credentials` and `pass_recovery_requests`. Browser pairing uses `face_devices`. Installations predating these features need their matching migrations before updating.
- One PostgreSQL transaction saves the whole roster. The key is class, local teaching date, period and student. A retry with identical marks adds nothing. Another set of marks for an existing period is rejected. Review all marks before saving. Corrections after saving require a separate authorized process.
- Optional additional camera verification after pass authentication checks only that account. Direct face sign in requires a linked browser and a matching face. No nearest-neighbor result can open another student’s account. The session expires in at most 45 minutes. This version does not implement a liveness detector.
- If biometric use is approved, enable it only after obtaining permission, establishing a retention and recovery process and calibrating with separate consented captures. Students can enroll and remove templates in **Recognition settings**. Use **Manual register** when biometric use is inappropriate. Administrators must provide account recovery if a student cannot complete an optional camera check. Account authentication is still required after recovery.
- The backend stores derived face and voice vectors in the private database. It does not write raw uploads to disk. Protect database access and backups. Deleting templates does not erase existing backups. Treat both original and derived biometric data as sensitive.
- `FACE_DISTANCE`, `FACE_MARGIN`, `VERIFY_DISTANCE` and `VOICE_SIMILARITY` are experimental settings between 0 and 1. Defaults are illustrative. Measure wrong accepts, wrong rejects and ambiguous matches on held-out data before enabling. For enrollment, take a clear, front-facing photo alone. Small, cropped, blurry or unstable captures can be rejected. For voice attendance, have each student speak clearly for 3–5 seconds and leave a second of silence between speakers. The model needs multiple agreeing windows. Voice-only matches, missed students and ambiguous faces stay in review. These checks cannot detect every replay or separate people who talk over one another.

## Tests

Run with demo settings and no school credentials.

```bash
python -m unittest discover -s tests -v
python -m pip check
```

Run `python tests/check_recognition.py` to exercise dlib and the voice model offline with synthetic inputs. This optional test requires FFmpeg with the flite filter. It uses no student files and does not measure real-world accuracy.

For an additional disposable PostgreSQL concurrency test on Linux run `python -m pip install pgserver==0.1.4` and `python tests/check_postgres.py`. It starts an isolated loopback database with generated credentials. The tests cover simulated email sign-in, student pass creation and sign-in, concurrent enrollment, teacher approval, duplicate detections, roster checks, save retries and same-day lectures. They do not replace tests with a real school account and consented media.
