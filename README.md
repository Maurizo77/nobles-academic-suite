# Nobles Academic Suite

A local Python and Streamlit school records app for Nobles International School. It runs separately from the Sports Predictor and stores academic records in its own SQLite database.

## Start on this laptop

This folder is already configured to use the Streamlit environment in the parent `ai-work` folder. Double-click **`start_nobles_academic.bat`** to start the app in Microsoft Edge. It opens at `http://localhost:8519` and runs only on this laptop. Keep the app data in this folder when you back it up.

To open the Python source in VS Code, open **`Nobles Academic Suite.code-workspace`** from this folder. The main screen code is `app.py`; database setup and subject/grade defaults are in `database.py`; the A4 print layout is in `reporting.py`.

If you copy this folder to another computer, open a terminal in it and run:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m streamlit run app.py --server.port 8519
```

The stop shortcut is **`stop_nobles_academic.bat`**. In VS Code, use **Terminal → Run Task → Run Nobles Academic Suite**.

## App sections

- **Classes & Students:** create Junior or Senior classes and arms, assign class teachers, add students manually or import a CSV. Rosters are alphabetized. Edit names, admission numbers, class details, and active status while keeping earlier scores linked.
- **Subjects:** Junior and Senior lists are separate. Junior starts with 17 subjects and Senior starts with 23; each level supports up to 25 active subjects. Rename, add or archive subjects as needed. Renaming a subject keeps its historical marks attached.
- **Score Entry:** enter and correct marks by class and subject. Term reports use CAT /30 plus Exams /70; mid-term reports use Test 1 /50 plus Test 2 /50. Raw marks are retained as entered. Once both marks are complete, reports apply the class-arm benchmark rule (70% Junior, 60% Senior): if the class subject minimum is below the benchmark, the minimum is raised to it and one-tenth of that gap is added to every other complete score, with totals kept between the benchmark and 100.
- **Individual and Class Report Printing:** saved subject marks automatically fill the Cognitive Domain table and drive adjusted totals, grades, remarks, class averages, highest/lowest scores, positions, student average and result status. The report checklist shows what is complete. Staff still enter attendance, affective/psychomotor ratings and (for administrators) the principal comment; these must not be generated without a human source. Set report dates, logo and principal signature once in Settings. Print one A4 report or a whole-class batch.
- **Result Status:** Pending means no marks were entered; Incomplete means marks are partial or at least one active subject is missing a mark; Review means the student average falls in a gap in the configured grade bands; Fail means the complete adjusted average falls in the configured failing band; otherwise it is Pass. Pass/Fail follows the same adjusted average printed on the report. With the benchmark floors and default grade keys, complete reports will normally be Pass. Status evaluates cognitive marks only; it does not certify attendance, ratings, comments or other report fields.
- **Academic History & CGPA:** the administrator can look up an individual student across the school. CGPA uses complete Senior SS1–SS3 Term Report subject results, subject credit units and the five-point grade key. Junior and mid-term results are excluded. The app labels it provisional until three term periods have been recorded for each of SS1, SS2 and SS3; review subject completeness before issuing an official transcript.
- **Staff Accounts:** each staff member uses an individual school username and password. Administrators create, edit, disable and reset accounts. Passwords are stored as salted PBKDF2 hashes. Teachers can manage classes and subjects and enter scores; report printing, ratings, attendance, CGPA, staff administration, settings and backups stay administrator-only.
- **Settings & Backup:** edit school details and grade ranges, upload a scanned school logo and principal signature, and download or restore a local database backup.

The supplied school logo has been extracted from the report PDF and is included at `assets/nobles_school_logo.png`; it is ready to appear on report sheets. Upload a higher-resolution logo from Settings at any time to replace it.

## Junior subjects initially loaded

Agricultural Science; Basic Science; Basic Technology; Business Studies; Christian Religious Studies; Creative and Cultural Arts; Digital Technology; English Language; French; History; Home Economics; Ibibio; Mathematics; Music; Physical and Health Education; Social Studies; Horticulture and Crop Production. You can correct a subject name directly in **Subjects**.

## Senior subjects initially loaded

Agricultural Science; Biology; Chemistry; Christian Religious Studies; Civic Education; Commerce; Computer Studies; Data Processing; Digital Technology; Economics; English Studies; Financial Accounting; Food and Nutrition; French; Further Mathematics; Geography; Government; Ibibio; Literature-in-English; Mathematics; Physics; Practical Biology; Technical Drawing.

## Data and publishing

The school database is `data/nobles_academic.sqlite3`. This file is intentionally excluded from Git because it may contain children’s names, scores and report comments. Use the Backup page regularly and keep a backup somewhere safe. The app does not upload student records to ChatGPT, the old report site, GitHub, or a hosting provider.

Bulk class score saves are committed in one database transaction, so a failed save does not leave half of that subject grid written. Startup checks SQLite integrity and reports a recovery message if the file cannot be opened. Before entering official marks and after each term, download a database backup and keep another copy outside the laptop. These safeguards reduce risk but cannot prevent laptop failure, power loss, or a hosting provider restart.

On first launch on this laptop, the start shortcut opens a one-time administrator setup form. Create a strong school username and password, then add each teacher under the administrator-only **Staff Accounts** page in the sidebar. Teachers can change their own password from the sidebar. Keep the local database and backups private.

For Streamlit hosting, set the initial administrator in the app's protected **Secrets** settings before staff sign in. Use the example below, replacing the placeholders with a new username and a unique password of at least 12 characters. Never commit real credentials to GitHub or send them in chat.

```toml
[auth]
initial_admin_username = "schooladmin"
initial_admin_password = "replace-with-a-unique-passphrase"
initial_admin_name = "School Administrator"
```

The current storage layer uses SQLite on the app server. A hosted SQLite file is not a durable shared school database, so use the online build only with sample records until persistent private database hosting is connected. The local database is never copied to the host. Streamlit restarts or host replacement can interrupt the app; pinned package versions reduce unexpected software changes, while persistent database hosting and off-host backups are still needed to protect online records.
