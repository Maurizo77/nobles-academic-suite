"""School username/password authentication for Nobles Academic Suite."""

from __future__ import annotations

import csv
import hashlib
import hmac
import io
import os
import re
import secrets
import sqlite3
import time
import unicodedata

import pandas as pd
import streamlit as st

import database as db
from school_branding import app_title


_PASSWORD_SCHEME = "pbkdf2_sha256"
_PASSWORD_ITERATIONS = 600_000
_SESSION_USER_KEY = "nobles_staff_user"
_LOGIN_FAILURES_KEY = "nobles_login_failures"
_LOGIN_LOCK_KEY = "nobles_login_locked_until"
_USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9._-]{3,40}$")
_DUMMY_PASSWORD_HASH = "pbkdf2_sha256$600000$" + "00" * 16 + "$" + "00" * 32


def _credential_tag(encoded):
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, _PASSWORD_ITERATIONS
    )
    return f"{_PASSWORD_SCHEME}${_PASSWORD_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, iteration_text, salt_hex, digest_hex = encoded.split("$", 3)
        iterations = int(iteration_text)
        if scheme != _PASSWORD_SCHEME or not 100_000 <= iterations <= 2_000_000:
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def validate_staff_details(username: str, display_name: str = "") -> str | None:
    if not _USERNAME_PATTERN.fullmatch(username.strip()):
        return "Use a username with 3–40 letters, numbers, dots, underscores or hyphens."
    if display_name and len(display_name.strip()) > 100:
        return "The staff name must be 100 characters or fewer."
    return None


def validate_credentials(username: str, password: str, display_name: str = "") -> str | None:
    error = validate_staff_details(username, display_name)
    if error:
        return error
    if len(password) < 12:
        return "Use a password or passphrase with at least 12 characters."
    if len(password) > 256:
        return "The password is too long. Use 256 characters or fewer."
    return None


def create_account(username: str, display_name: str, password: str, role: str) -> int:
    error = validate_credentials(username, password, display_name)
    if error:
        raise ValueError(error)
    if role not in {"Administrator", "Teacher"}:
        raise ValueError("Choose Administrator or Teacher for the account role.")
    return db.create_staff_account(
        username.strip().lower(), display_name.strip(), hash_password(password), role
    )


def seed_initial_admin_from_secrets() -> str | None:
    """Create the first cloud administrator from protected host secrets, if configured."""
    if os.getenv("NOBLES_IGNORE_HOST_SECRETS") == "1":
        return None
    if db.staff_count():
        return None
    try:
        config = st.secrets.get("auth", {})
    except Exception:
        config = {}
    username = str(config.get("initial_admin_username", os.getenv("NOBLES_INITIAL_ADMIN_USERNAME", ""))).strip()
    password = str(config.get("initial_admin_password", os.getenv("NOBLES_INITIAL_ADMIN_PASSWORD", "")))
    display_name = str(config.get("initial_admin_name", "School Administrator")).strip()
    if not username and not password:
        return None
    if not username or not password:
        return "Add both initial_admin_username and initial_admin_password under [auth] in the host's protected secrets."
    error = validate_credentials(username, password, display_name)
    if error:
        return f"The initial administrator secrets need correction: {error}"
    try:
        create_account(username, display_name, password, "Administrator")
    except sqlite3.IntegrityError:
        return "The initial administrator username already exists."
    return None


def _current_local_setup_allowed() -> bool:
    return os.getenv("NOBLES_LOCAL_SETUP", "").strip() == "1"


def _setup_first_local_admin() -> None:
    st.title("Set up school administrator")
    st.caption("Create the first administrator account on this laptop. There is no public self-registration.")
    with st.form("first_admin_setup"):
        name = st.text_input("Administrator name")
        username = st.text_input("School username")
        password = st.text_input("Password or passphrase", type="password")
        confirm = st.text_input("Confirm password", type="password")
        submitted = st.form_submit_button("Create administrator account", type="primary")
    if submitted:
        if password != confirm:
            st.error("The passwords do not match.")
            return
        try:
            create_account(username, name, password, "Administrator")
        except (ValueError, sqlite3.IntegrityError) as err:
            st.error(str(err) if str(err) else "That username is already in use.")
            return
        account = db.staff_by_username(username)
        st.session_state[_SESSION_USER_KEY] = {
            "id": account["id"],
            "username": username.strip().lower(),
            "display_name": name.strip() or username.strip(),
            "role": "Administrator",
            "credential_tag": _credential_tag(account["password_hash"]),
        }
        st.success("Administrator account created.")
        st.rerun()


def _select_signin_role(role):
    st.session_state["staff_signin_role"] = role


def _login_form() -> None:
    with st.container(key="staff_signin"):
        _render_login_form()


def _render_login_form() -> None:
    import cloud_store

    if not st.session_state.get("_suite_welcome_in_app"):
        st.title(app_title())
        with st.container(key="suite_introduction", border=True):
            st.markdown("**School reporting made simpler**")
            st.write("Manage classes and student records, collect teacher scores, and prepare printable "
                     "reports with senior CGPA tracking.")
            st.caption("Built by ENGR Maurizo · Contact ENGR Maurizo to arrange a school demonstration.")
    st.subheader("Staff sign in")
    st.caption("Use the school username and password issued by the administrator.")
    role = st.session_state.get("staff_signin_role", "Administrator")
    st.markdown("### Choose your sign-in role")
    with st.container(key="staff_signin_roles"):
        for column, option in zip(st.columns(2), ("Administrator", "Teacher")):
            column.button(option, key=f"signin_role_{option.lower()}", width="stretch",
                          type="primary" if role == option else "secondary",
                          on_click=_select_signin_role, args=(option,))
    st.caption(f"Selected · {role}")
    connected_teacher = cloud_store.mode() == "local" and role == "Teacher"
    if role == "Teacher" and not cloud_store.mode():
        st.info("Teacher sign-in requires the school's online connection. Ask the administrator to connect it in Cloud Sync.")
        return
    locked_until = float(st.session_state.get(_LOGIN_LOCK_KEY, 0))
    if time.time() < locked_until:
        remaining = max(1, int(locked_until - time.time()))
        st.warning(f"Too many unsuccessful attempts. Try again in {remaining} seconds.")
        return
    with st.form("staff_login"):
        username = st.text_input("School username", max_chars=100)
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Sign in", type="primary")
    if not submitted:
        return
    try:
        if cloud_store.mode() == "online" or connected_teacher:
            wait = cloud_store.login_guard(username)
            if wait:
                st.warning(f"Sign-in is temporarily paused. Try again in {wait} seconds.")
                return
        if connected_teacher:
            account = connected_teacher_account(username=username)
            if not account or not verify_password(password, account["password_hash"]):
                account = None
        else:
            account = authenticate_staff(username, password)
        if account and account["role"] != role:
            account = None
    except (ValueError, sqlite3.Error):
        st.error("The staff directory is temporarily unavailable. Please try again or contact the administrator.")
        return
    if account:
        if cloud_store.mode() == "online" or connected_teacher:
            try:
                cloud_store.login_guard(username, success=True)
            except ValueError:
                pass
        st.session_state[_SESSION_USER_KEY] = {
            "id": account["id"],
            "username": account["username"],
            "display_name": account["display_name"] or account["username"],
            "role": account["role"],
            "credential_tag": _credential_tag(account["password_hash"]),
            "connected_teacher": connected_teacher,
        }
        st.session_state[_LOGIN_FAILURES_KEY] = 0
        st.session_state.pop(_LOGIN_LOCK_KEY, None)
        st.rerun()
    failures = int(st.session_state.get(_LOGIN_FAILURES_KEY, 0)) + 1
    st.session_state[_LOGIN_FAILURES_KEY] = failures
    if failures >= 5:
        st.session_state[_LOGIN_LOCK_KEY] = time.time() + 60
        st.session_state[_LOGIN_FAILURES_KEY] = 0
        st.warning("Too many unsuccessful attempts. Sign-in is paused for one minute.")
    else:
        st.error("Username or password is incorrect, or the account is inactive. Ask the administrator to reset your password if needed.")


def authenticate_staff(username: str, password: str):
    """Verify hosted logins against the authoritative staff directory."""
    import cloud_bridge
    import cloud_store

    document = None
    if cloud_store.mode() == "online":
        document = cloud_store.get_document("staff")
        if document:
            payload = document.get("payload", {})
            if payload.get("kind") != "staff" or not isinstance(payload.get("accounts"), list):
                raise ValueError("Invalid staff directory.")
            account = next((a for a in payload["accounts"]
                            if a["username"].strip().casefold() == username.strip().casefold()), None)
        else:
            # Only the initial administrator can sign in before cloud storage is enabled.
            account = db.staff_by_username(username)
            if account and account["role"] != "Administrator":
                account = None
    else:
        account = db.staff_by_username(username)
    valid = verify_password(password, account["password_hash"] if account and account["active"] else _DUMMY_PASSWORD_HASH)
    if not account or not account["active"] or not valid:
        return None
    if document:
        cloud_bridge.cache_staff_document(document)
    return account


def connected_teacher_account(*, username=None, staff_id=None):
    """Read the authoritative teacher account without replacing the laptop directory."""
    import cloud_store

    document = cloud_store.get_document("staff")
    if not document:
        return None
    payload = document.get("payload", {})
    if payload.get("kind") != "staff" or not isinstance(payload.get("accounts"), list):
        raise ValueError("Invalid staff directory.")
    return next((account for account in payload["accounts"]
                 if account.get("role") == "Teacher" and account.get("active")
                 and (staff_id is None or account.get("id") == staff_id)
                 and (username is None or account.get("username", "").casefold() == username.strip().casefold())), None)


def _update_online_password(user, current, new, *, cache_locally):
    import cloud_bridge
    import cloud_store

    document = cloud_store.get_document("staff")
    payload = (document or {}).get("payload", {})
    if payload.get("kind") != "staff":
        raise ValueError("The school staff directory is unavailable.")
    account = next((a for a in payload.get("accounts", []) if a.get("id") == user["id"]
                    and a.get("username") == user["username"] and a.get("role") == user["role"]
                    and a.get("active")), None)
    if not account or not verify_password(current, account["password_hash"]):
        raise ValueError("The current password is incorrect or the account changed.")
    account["password_hash"] = hash_password(new)
    revision = cloud_store.put_document("staff", payload, document["revision"])
    if cache_locally:
        cloud_bridge.cache_staff_document({"payload": payload, "revision": revision})


def require_login() -> dict:
    """Require an active staff account before rendering any school records."""
    import cloud_store

    setup_error = seed_initial_admin_from_secrets()
    if setup_error:
        st.error(setup_error)
        st.stop()
    if db.staff_count() == 0:
        if _current_local_setup_allowed():
            _setup_first_local_admin()
        else:
            st.title("Staff sign-in is not configured")
            st.error("The school administrator must configure the first staff account in the hosting secrets before staff can sign in.")
            st.stop()
        st.stop()

    session_user = st.session_state.get(_SESSION_USER_KEY)
    if session_user:
        if session_user.get("connected_teacher") and cloud_store.mode() == "local":
            try:
                account = connected_teacher_account(staff_id=int(session_user.get("id", 0)))
            except ValueError:
                st.warning("Teacher sign-in is temporarily unavailable. Check the school connection and try again.")
                st.stop()
        else:
            account = db.staff_by_id(int(session_user.get("id", 0)))
            if cloud_store.mode() == "local" and account and account["role"] != "Administrator":
                account = None
        if account and account["active"] and hmac.compare_digest(
            session_user.get("credential_tag", ""), _credential_tag(account["password_hash"])
        ):
            return {
                "id": account["id"],
                "username": account["username"],
                "display_name": account["display_name"] or account["username"],
                "role": account["role"],
            }
        st.session_state.pop(_SESSION_USER_KEY, None)
    _login_form()
    st.stop()


def sidebar_controls(user: dict) -> None:
    st.sidebar.caption(f"Signed in: {user['display_name']} · {user['role']}")
    if st.sidebar.button("Sign out", key="staff_sign_out"):
        clear_session()
        st.rerun()
    with st.sidebar.expander("Change my password"):
        with st.form("change_my_password"):
            current = st.text_input("Current password", type="password")
            new = st.text_input("New password", type="password")
            confirm = st.text_input("Confirm new password", type="password")
            submitted = st.form_submit_button("Update password")
        if submitted:
            import cloud_store
            connected_teacher = bool(st.session_state.get(_SESSION_USER_KEY, {}).get("connected_teacher"))
            try:
                account = (connected_teacher_account(staff_id=int(user["id"])) if connected_teacher
                           else db.staff_by_id(int(user["id"])))
            except ValueError:
                st.sidebar.error("The school directory is temporarily unavailable.")
                return
            error = validate_credentials(user["username"], new)
            if not account or not verify_password(current, account["password_hash"]):
                st.sidebar.error("Current password is incorrect.")
            elif error:
                st.sidebar.error(error)
            elif new != confirm:
                st.sidebar.error("The new passwords do not match.")
            else:
                try:
                    if cloud_store.mode() == "online":
                        _update_online_password(user, current, new, cache_locally=not connected_teacher)
                    else:
                        db.update_staff_password(int(user["id"]), hash_password(new))
                    st.sidebar.success("Password updated.")
                    st.rerun()
                except ValueError as err:
                    st.sidebar.error(str(err))


def clear_session() -> None:
    """End the current sign-in and discard any cached entry drafts."""
    st.session_state.clear()


def _suggest_teacher_username(name: str, used: set[str]) -> str:
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    parts = re.findall(r"[a-z0-9]+", plain)
    base = ".".join(parts[:2])[:40].strip(".") or "teacher"
    if len(base) < 3:
        base = "teacher." + base
    username, suffix = base, 2
    while username.casefold() in used:
        ending = f".{suffix}"
        username = base[:40 - len(ending)] + ending
        suffix += 1
    used.add(username.casefold())
    return username


def _credentials_csv(credentials: list[dict]) -> str:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["Staff name", "School username", "Initial password"])
    for item in credentials:
        name = item["name"]
        if name.lstrip().startswith(("=", "+", "-", "@")):
            name = "'" + name
        writer.writerow([name, item["username"], item["password"]])
    return output.getvalue()


def bulk_teacher_accounts() -> None:
    with st.expander("Create multiple teacher accounts", expanded=bool(st.session_state.get("teacher_batch_credentials"))):
        st.caption("Review the names and usernames, then create a separate password for each teacher.")
        credentials = st.session_state.get("teacher_batch_credentials")
        if credentials:
            st.success(f"Created {len(credentials)} teacher account(s). Save the login list now.")
            st.warning("The downloaded CSV contains passwords. Keep it private and share each login only with its teacher.")
            st.download_button("Download teacher login list", _credentials_csv(credentials),
                               file_name="nobles-teacher-logins.csv", mime="text/csv")
            if st.button("Remove login list from this session"):
                del st.session_state["teacher_batch_credentials"]
                st.rerun()
            return

        if st.button("Use class teacher names", key="load_class_teacher_names"):
            rows = db.rows("SELECT class_teacher FROM classes WHERE active=1 AND trim(class_teacher)<>'' ORDER BY level,class_name,arm")
            names = list(dict.fromkeys(row["class_teacher"].strip() for row in rows))
            st.session_state["teacher_batch_names"] = "\n".join(names)
            if not names:
                st.info("No class teacher names are available here yet. Paste the names below.")
        names_text = st.text_area("Teacher names, one per line", key="teacher_batch_names", height=160)
        if st.button("Review teacher list", key="review_teacher_batch"):
            names = [line.strip() for line in names_text.splitlines() if line.strip()]
            if not names:
                st.error("Enter at least one teacher name.")
            else:
                existing = [dict(row) for row in db.staff_accounts()]
                used = {row["username"].casefold() for row in existing}
                existing_names = {row["display_name"].strip().casefold() for row in existing}
                st.session_state["teacher_batch_rows"] = [
                    {"Create": name.casefold() not in existing_names, "Staff name": name,
                     "School username": _suggest_teacher_username(name, used)} for name in names
                ]
                st.session_state["teacher_batch_source"] = names_text
                st.session_state["teacher_batch_revision"] = st.session_state.get("teacher_batch_revision", 0) + 1

        rows = st.session_state.get("teacher_batch_rows")
        if not rows or st.session_state.get("teacher_batch_source") != names_text:
            return
        st.caption("Edit usernames if needed. Names matching existing accounts start unchecked.")
        revision = st.session_state.get("teacher_batch_revision", 0)
        edited = st.data_editor(pd.DataFrame(rows), key=f"teacher_batch_editor_{revision}",
                                hide_index=True, use_container_width=True,
                                column_config={"Create": st.column_config.CheckboxColumn("Create", default=True)})
        if st.button("Create selected teacher accounts", type="primary", key="create_teacher_batch"):
            selected = edited[edited["Create"].fillna(False)].to_dict("records")
            if not selected:
                st.error("Select at least one teacher to create.")
                return
            used = {row["username"].casefold() for row in db.staff_accounts()}
            reviewed = []
            for item in selected:
                name = str(item["Staff name"] or "").strip()
                username = str(item["School username"] or "").strip().lower()
                error = validate_staff_details(username, name)
                if not name or error or username.casefold() in used or not username[0:1].isalnum():
                    st.error(error or "Every selected teacher needs a name and a unique username beginning with a letter or number.")
                    return
                used.add(username.casefold())
                reviewed.append((name, username))
            credentials = [{"name": name, "username": username, "password": "N-" + secrets.token_urlsafe(18)}
                           for name, username in reviewed]
            try:
                with st.spinner("Creating teacher accounts..."):
                    db.create_teacher_accounts([
                        {"display_name": item["name"], "username": item["username"],
                         "password_hash": hash_password(item["password"])} for item in credentials
                    ])
            except (ValueError, sqlite3.IntegrityError) as err:
                st.error(str(err) if isinstance(err, ValueError) else "A username is already in use. Review the list.")
                return
            st.session_state["teacher_batch_credentials"] = credentials
            st.session_state.pop("teacher_batch_rows", None)
            st.rerun()


def staff_management_page(current_user: dict) -> None:
    st.subheader("Authorized staff accounts")
    st.caption("Each teacher signs in with an individual school username and password. Passwords are stored as salted hashes.")
    if st.session_state.pop("staff_created_notice", False):
        st.success("Staff account created. You can now add the next teacher.")
    bulk_teacher_accounts()
    create_revision = st.session_state.get("staff_create_revision", 0)
    with st.form(f"create_staff_account_{create_revision}"):
        cols = st.columns(2)
        name = cols[0].text_input("Staff name", key=f"new_staff_name_{create_revision}")
        username = cols[1].text_input("School username", key=f"new_staff_username_{create_revision}")
        password = cols[0].text_input("Initial password", type="password", key=f"new_staff_password_{create_revision}")
        confirm_password = cols[0].text_input("Confirm initial password", type="password", key=f"new_staff_confirm_{create_revision}")
        role = cols[1].selectbox("Role", ["Teacher", "Administrator"], key=f"new_staff_role_{create_revision}")
        create = st.form_submit_button("Create staff account", type="primary")
    if create:
        if password != confirm_password:
            st.error("The passwords do not match.")
        else:
            try:
                create_account(username, name, password, role)
                st.session_state["staff_create_revision"] = create_revision + 1
                st.session_state["staff_created_notice"] = True
                st.rerun()
            except (ValueError, sqlite3.IntegrityError) as err:
                st.error(str(err) if str(err) else "That username is already in use.")

    accounts = [dict(row) for row in db.staff_accounts()]
    if not accounts:
        st.info("No staff accounts have been created.")
        return
    st.dataframe(
        [
            {
                "Name": row["display_name"],
                "Username": row["username"],
                "Role": row["role"],
                "Status": "Active" if row["active"] else "Disabled",
            }
            for row in accounts
        ],
        hide_index=True,
        use_container_width=True,
    )
    by_id = {row["id"]: row for row in accounts}
    selected_id = st.selectbox(
        "Select a staff account",
        list(by_id),
        format_func=lambda staff_id: f"{by_id[staff_id]['display_name']} · {by_id[staff_id]['username']} · {by_id[staff_id]['role']}",
    )
    selected = by_id[selected_id]
    st.markdown("#### Edit selected staff account")
    st.caption("To replace a departing teacher, disable their account and create a new Teacher account for the replacement. Manage online access here in the online app.")
    st.caption("Changes to a username or role take effect the next time this staff member signs in.")
    with st.form(f"edit_staff_account_{selected_id}"):
        edit_cols = st.columns(2)
        edited_name = edit_cols[0].text_input("Staff name", value=selected["display_name"])
        edited_username = edit_cols[1].text_input("School username", value=selected["username"])
        edited_role = st.selectbox(
            "Role", ["Teacher", "Administrator"],
            index=["Teacher", "Administrator"].index(selected["role"]),
        )
        confirm_role_change = st.checkbox("Confirm this role change if the selected role is different")
        save_details = st.form_submit_button("Save staff details", type="primary")
    if save_details:
        error = validate_staff_details(edited_username, edited_name)
        if error:
            st.error(error)
        elif edited_role != selected["role"] and not confirm_role_change:
            st.error("Confirm the role change before saving it.")
        elif int(selected_id) == int(current_user["id"]) and edited_role != current_user["role"]:
            st.error("You cannot change your own role while signed in.")
        elif (
            bool(selected["active"])
            and selected["role"] == "Administrator"
            and edited_role != "Administrator"
            and sum(row["role"] == "Administrator" and row["active"] for row in accounts) <= 1
        ):
            st.error("Keep at least one active administrator account.")
        else:
            try:
                db.update_staff_details(
                    int(selected_id), edited_username.strip().lower(), edited_name.strip(), edited_role
                )
                st.success("Staff details saved.")
                st.rerun()
            except (ValueError, sqlite3.IntegrityError) as err:
                st.error(str(err) if isinstance(err, ValueError) else "That username already belongs to another staff account.")

    action_cols = st.columns(2)
    with action_cols[0].form("reset_staff_password"):
        reset_password = st.text_input("New password for selected account", type="password")
        reset_confirm = st.text_input("Confirm new password", type="password")
        reset = st.form_submit_button("Reset password")
    if reset:
        error = validate_credentials(selected["username"], reset_password)
        if error:
            st.error(error)
        elif reset_password != reset_confirm:
            st.error("The passwords do not match.")
        else:
            try:
                db.update_staff_password(int(selected_id), hash_password(reset_password))
                st.success("Staff password reset.")
                st.rerun()
            except ValueError as err:
                st.error(str(err))

    with action_cols[1]:
        next_active = not bool(selected["active"])
        action_label = "Enable selected account" if next_active else "Disable selected account"
        if st.button(action_label, key=f"toggle_staff_{selected_id}"):
            active_admins = sum(row["role"] == "Administrator" and row["active"] for row in accounts)
            if not next_active and selected["role"] == "Administrator" and active_admins <= 1:
                st.error("Keep at least one active administrator account.")
            elif int(selected_id) == int(current_user["id"]) and not next_active:
                st.error("You cannot disable the account you are currently using.")
            else:
                try:
                    db.set_staff_active(int(selected_id), next_active)
                    st.success("Account enabled." if next_active else "Account disabled.")
                    st.rerun()
                except ValueError as err:
                    st.error(str(err))
