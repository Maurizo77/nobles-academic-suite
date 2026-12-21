# Connect Nobles Academic Suite to Supabase

For this version, follow the updated setup order in [Administrator operations](PRODUCTION_OPERATIONS.md). Run the production upgrade after the original setup, and configure the school ID and teacher access before deploying.

The laptop remains the permanent school record. Supabase holds the published roster, online staff accounts and pending teacher submissions. When the administrator app is open and connected, it checks for submissions every 30 seconds. After a successful laptop import, the submission's cloud payload is cleared. The roster and staff accounts remain in the cloud so teachers can sign in and choose students. Back up the laptop database regularly.

## Set up the dedicated project

1. Create a free Supabase project for Nobles. Keep its database password private. In the project's SQL Editor, run `supabase_setup.sql` from this repository.
2. In the project's API Keys page, locate the project URL and the server secret key beginning `sb_secret_`. Keep that key private. It grants privileged database access. Do not put it in GitHub, chat, screenshots or a teacher's browser.
3. In the deployed app's Streamlit Secrets, keep the existing `[auth]` section and add the following section, replacing the placeholders yourself. Save the secrets and allow the app to restart.

   ```toml
   [nobles_sync]
   mode = "online"
   url = "https://YOUR_PROJECT.supabase.co"
   secret_key = "YOUR_SERVER_SECRET_KEY"
   ```

4. Open the updated app on the laptop as administrator. In **Cloud Sync**, enter the project URL and server secret key. The app checks the connection and saves it in Windows Credential Manager for the current Windows account.
5. In online **Cloud Sync**, enable online staff storage. Create teachers in online **Staff Accounts**, or create them on the laptop and use **Cloud Sync → Publish active teacher accounts**. Review and authorize the copy. Existing online accounts are preserved, and conflicting usernames require review.
6. Review the laptop's roster. In laptop **Cloud Sync**, explicitly authorize and publish the school roster. This sends active student names, admission numbers, sex, class and arm, class teacher names and subjects to Supabase. Publishing replaces the cloud roster snapshot. Do not publish real student data until the school approves it.

## Use and review

- Teachers sign in to the online app and select the session, term, report type, class and subject. Each completed cell saves to an online draft when the teacher presses Enter or Tab or leaves the cell. A message below the grid confirms the save. Affective and Psychomotor ratings also save as drafts. Teachers can return to the same entry to continue or correct it.
- When ready, select **Send my saved class entries to laptop**. This queues the teacher's saved scores and ratings for the selected class and report period. The administrator can send all saved entries for that class. Check the save message and resolve any errors before sending. **Reload saved entry** discards edits that failed to save and loads the latest online draft.
- Students are matched by admission number and name within the class and arm, regardless of entry order. Drafts stay online until submitted and received by the laptop. The app clears the received draft and submission after a successful import, while preserving newer edits.
- Keep the laptop administrator app open and online. **Cloud Sync** can also check immediately. Conflicts remain in the cloud for administrator review. Review the received marks in **Report Sheets** before printing.
- After receipt, a teacher can enter a correction and save it again. The laptop preserves existing marks when incoming cells are blank. Changes that conflict with laptop edits require administrator review.
- Term reports use CAT /30 and exams /70. Mid-term reports use two tests /50 each. Report generation applies the Junior 70% and Senior 60% benchmark rules, then rounds final subject totals to whole marks. Half marks round up. Original assessment marks remain unchanged.
- The cloud roster is published explicitly. For durable class, student or subject changes, make them on the laptop and publish the updated roster. Online edits to those lists are temporary until an administrator publishes them in **Cloud Sync**. Use care when publishing from the online app, as it replaces the entire roster.
- If the laptop is offline or closed, pending submissions remain in Supabase until the laptop receives them. Clearing the payload does not erase copies already open in a teacher's browser session. Keep the laptop database and backups secure.
- Manage online access in the online **Staff Accounts** page. To replace a teacher, disable the departing teacher's account and create a new Teacher account. Update the class teacher name in the laptop's **Classes & Students** page if needed for reports.
