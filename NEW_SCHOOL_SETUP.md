# Academic Suite · New school setup

This package contains application code and the public school details entered during setup. It contains no student records, staff accounts, passwords, logo, backups or cloud credentials from the originating school.

## Laptop setup

1. Install Python 3.11 or newer on Windows, then extract the entire ZIP into a new folder. Run `start_school.bat`. The first launch downloads the required packages. Keep the window open while using the app.
2. Create the first administrator using a unique password. The app keeps its database in the `school_data` folder beside the application. Keep that folder private and backed up.
3. Open **Settings & Backup** to upload this school's logo and principal signature and set the school details. Add classes, arms and class teachers in **Classes & Students**, then import the roster using its CSV template. Add subjects in **Subjects** and create staff accounts.
4. Verify a sample report and make a backup. Set up a separate external backup drive if available.

## Online teacher access

Each school needs its own Supabase project, online app deployment and administrator credentials. Never reuse another school's server key or database.

1. Create a new Supabase project for this school. In its SQL Editor, run `supabase_setup.sql`, then `supabase_production_upgrade.sql`, then `supabase_period_publication.sql`, in that order. Do not rerun an older script after a newer one.
2. On the laptop, open **Cloud Sync**, connect the new project's URL and server secret key, and verify the sample connection. Enter the key directly into the protected password field. Never put it in GitHub or chat.
3. Open **School Administration** on the laptop to create the school's identity. Copy its school ID for the online setup.
4. Create a separate private GitHub repository for this school and upload the application files only. Exclude `school_data`, `.venv`, `data`, backups, `.streamlit/secrets.toml` and all keys. Deploy `app.py` to a separate Streamlit app. In its protected Secrets, configure `[nobles_sync]` with `mode = "online"`, the new project's URL, server secret key and school ID. Configure `[auth]` with a unique initial administrator username, name and password.
5. Sign in online as the initial administrator and enable secure online staff storage in **Cloud Sync**. On the laptop, publish the approved teacher accounts from **Cloud Sync**, then review teacher assignments in **School Administration**.
6. From the laptop, publish only the intended classes and academic periods in **Cloud Sync**. Confirm teacher access and use sample marks to verify receipt on the laptop before entering real scores.

## Year-end

Receive all submissions, pause academic entry, and remove published periods in **Cloud Sync**. Prepare next year's classes and arms, then open **Session Transition** on the laptop. Review each destination, mark repeaters or graduates, and apply after checking the preview. The app creates a backup and keeps historical reports. Review teacher assignments before publishing the new session.
