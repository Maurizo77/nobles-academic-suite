# Nobles Academic Suite · Administrator operations

## How records move

1. The laptop administrator publishes selected classes for a specific academic session, term and report type in **Cloud Sync → Publish or remove an academic period**. Teachers see only their assigned classes and subjects in a published period.
2. Completed cells save to an online draft. **Send my saved class entries to laptop** queues the submitted entries and clears their draft copies immediately.
3. The laptop app, while running and connected, imports submissions into its local database in the background. Only after a successful local commit does it clear the submitted score payload in Supabase. A small receipt remains to prevent duplicate imports. The administrator can sign out while the laptop app continues running.
4. Adjusted whole-number totals are stored on the laptop. Reports and senior CGPA use those totals. Original CAT, exam and test marks remain locally available for corrections and recalculation.
5. Unsubmitted drafts expire after seven days without an edit when the app next performs cleanup. Queued submissions remain until the laptop receives them. Published rosters, staff accounts, configuration and small receipts remain in the cloud.

Only the laptop administrator adds or changes students and subjects. Republish a period to distribute changes. Replacing or removing a publication clears its older unsent drafts. Submitted entries remain available for laptop import. An open teacher page checks for access changes every 15 seconds. Previously copied information cannot be recalled.

The online app caches immutable publications by project and revision. It checks the current revision before loading and saving, and the database rejects writes against a withdrawn publication or changed access policy.

Clearing a cloud payload does not remove copies already visible in a browser, screenshots, or copies retained under the provider's backup and log policies. Keep the laptop online during submission and check **Cloud Sync** for unresolved imports.

## Set up the production safeguards

Schedule a short pause in teacher entry. Keep the existing deployment running until the setup below is complete.

1. On the laptop, open **Settings & Backup → Backup / Restore → Create verified backup now**. Keep a copy on a separate drive.
2. Open the updated laptop app and select **School Administration → Create or connect school identity**. Confirm the dedicated school's project. Copy the displayed school ID.
3. The included `school_identity.json` pins the Nobles deployment to its project. For a different school's deployment, set `school_id` under that school's `[nobles_sync]` secrets. Keep the URL, key and mode private.
4. In the dedicated project's Supabase SQL Editor, run `supabase_period_publication.sql` after `supabase_production_upgrade.sql`. On a brand-new project, run `supabase_setup.sql`, then the production upgrade, then the period publication upgrade. Never rerun the older scripts after the latest upgrade because they replace the protected write function.
5. In the laptop app, open **School Administration → Teacher access**. Review the matched class teachers or assign each teacher's classes, subjects and ratings manually. Granting all subjects is optional and requires confirmation.
6. Publish the intended periods from the laptop. Sign in as administrator and teacher, confirm the intended class access, and use synthetic marks for a complete submission and laptop receipt check before reopening entry.

Each school needs its own Supabase project, protected secrets, deployment and laptop database. The school ID detects a mismatched project. For separate local installations, use a distinct absolute `NOBLES_DATA_DIR` and Windows account or installation as appropriate. Keep each school's server key isolated. The default laptop database remains in the project's `data` folder.

## Clearing test scores

On the laptop, first use **School Administration → Academic entry maintenance → Pause academic entry** if cloud sync is connected. Then open **Clear Test Scores**. Select the session, term, report type and class or all classes. Choose whether to include affective and psychomotor ratings. Preview the counts, type **CLEAR**, and confirm. The app makes a local backup and archives matching cloud documents before clearing them. It preserves students, classes, staff, settings and other periods. Resume academic entry in School Administration when finished.

If the cloud is disconnected, a previously linked laptop must reconnect before cleanup. If a cloud update fails partway through, local scores remain intact and the cloud archive is retained in `data/backups`. Review the backup and cloud state before retrying. The cleanup can affect live records if the wrong period is selected.

## Backups and recovery

- In **Settings & Backup → Backup / Restore**, enter the external drive's absolute folder path, for example `E:\NoblesBackups`, and allow backup copies. The app creates a daily consistent SQLite snapshot while the administrator app is open and mirrors it to the chosen folder with a checksum.
- Connect the drive before running the app. A missing drive or failed copy produces a warning. Manual backups can be created at any time. Backups contain student and staff information, so protect and encrypt the drive and keep a second copy separately.
- Restore only a trusted Nobles SQLite backup on the laptop. The app validates it and makes a pre-restore snapshot. A restore replaces the local database and requires a new sign-in. Verify the school binding and reports afterwards.
- Daily backups are not a substitute for a separate drive. The app does not automatically delete old local or external backups.

## Free storage and limits

The existing dedicated Supabase project can use the Free plan while within its limits. Supabase currently lists a 500 MB database limit, two active Free projects and pausing after one week of inactivity. Free projects do not include the paid daily backup retention. Check [Supabase pricing](https://supabase.com/pricing) and [backup guidance](https://supabase.com/docs/guides/platform/backups) before onboarding more schools. No paid plan is configured by this application.

## Readiness and remaining work

| Area | Safeguard | Remaining consideration |
| --- | --- | --- |
| Crash resistance | Transactional imports, durable receipts, SQLite full synchronization, pre-restore and pre-cleanup snapshots | Keep the laptop powered, verify backups and practice recovery on a spare copy |
| Multiple users | Revision-checked edits, class permissions, bounded polling batches and shared sign-in throttling | Capacity depends on hosting, network and actual concurrent use |
| Multiple schools | Separate project and local database per school, pinned identity | Provision each school separately and isolate secrets and operators |
| Database security | Server-only key, restricted database roles, salted password hashes, school access checks | The server key has broad privileges. Protect and rotate it if exposed |
| Recovery | Verified snapshots, optional external copy and guarded restore | The laptop is the permanent record. Loss before a backup can lose recent records |
| Scaling | Cloud payloads cleared after receipt and inactive drafts expire on cleanup | Monitor database size, API use and host availability as schools grow |
| Licensing | Manual plan, expiry, suspension and teacher limits | Billing, payment collection and automatic subscription renewal are not connected |

The app's database controls are a useful starting point for a school pilot. Review access, data protection requirements, backups and capacity before expanding to additional schools.
