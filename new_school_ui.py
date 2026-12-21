"""Guided preparation of a separate school installation."""

import streamlit as st

import school_package


def page():
    st.title("Set Up Another School")
    st.write("Prepare a clean installation for a new school. Its students, staff, passwords, reports and cloud connection start separately.")
    with st.form("new_school_package"):
        name = st.text_input("School name")
        address = st.text_input("School address (optional)")
        phone = st.text_input("School phone (optional)")
        email = st.text_input("School email (optional)")
        prepared = st.form_submit_button("Prepare clean school package", type="primary")
    if prepared:
        st.session_state.pop("new_school_package", None)
        try:
            data = school_package.build_package(name, address, phone, email)
            st.session_state["new_school_package"] = (school_package.package_name(name), data)
        except (ValueError, OSError) as err:
            st.error(f"Package could not be prepared. {err}")
    if package := st.session_state.get("new_school_package"):
        st.download_button("Download clean school package", package[1], package[0], "application/zip")
    st.subheader("After downloading")
    st.write("1. Extract the ZIP into its own folder on the new school's computer. Open **start_school.bat** and create the first administrator.")
    st.write("2. In **Settings & Backup**, upload the school's logo and principal signature. Add classes, arms and teachers, then import the student roster using the CSV template.")
    st.write("3. Add the school's subjects and create individual staff accounts. Keep a verified backup.")
    st.write("4. For remote teachers, create a separate Supabase project and separate online deployment for that school. Follow **NEW_SCHOOL_SETUP.md** in the package, then publish the intended periods.")
    st.info("The package contains application code and the school details entered here. It excludes this installation's database, student records, staff accounts, logo, passwords and cloud keys.")
    st.subheader("Introduce the suite to a school")
    contact = st.text_input("Your contact details for the introduction (optional)")
    introduction = (
        "Academic Suite by ENGR Maurizo\n\n"
        "A school reporting workspace for managing classes, student rosters, subjects and staff access. "
        "Teachers can enter scores online for their assigned classes while the administrator reviews results "
        "on the school laptop. The suite prepares printable reports, keeps academic history and supports "
        "reviewed year-end promotions and senior CGPA calculations.\n\n"
        "Each school is set up with its own database and online connection. Ask for a demonstration using sample records."
    )
    if contact.strip():
        introduction += "\n\nContact · " + contact.strip()
    introduction = st.text_area("Introduction to share", value=introduction, height=220)
    st.download_button("Download introduction", introduction, "academic-suite-introduction.txt", "text/plain")
