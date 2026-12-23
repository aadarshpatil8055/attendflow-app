from datetime import date, datetime, time
from email.message import EmailMessage
import base64
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import smtplib
from zoneinfo import ZoneInfo
from cryptography.fernet import Fernet, InvalidToken
import pandas as pd
import streamlit as st

try:
  import psycopg
except Exception:
  psycopg = None

try:
  from twilio.rest import Client as TwilioClient
except Exception:
  TwilioClient = None

STATE_FILE = Path("teacher_portal_data.json")
LOCAL_KEY_FILE = Path(".attendflow_fernet.key")
IST_TZ = ZoneInfo("Asia/Kolkata")

DEFAULT_OVERALL_BREAKDOWN_COLS = [
    "Overall TUT Att.",
    "Overall TH Att.",
    "Overall PR Att.",
]

META_HEADER_TOKENS = {
    "sr no",
    "sr. no",
    "roll no",
    "roll_no",
    "roll",
    "name",
    "student name",
    "student_name",
    "email",
    "student email",
    "parent_email",
    "parent email",
    "phone",
    "mobile",
}


def ist_now() -> datetime:
  return datetime.now(IST_TZ)


def ist_today() -> date:
  return ist_now().date()


def parse_reminder_datetime_ist(rem_date_str: str, rem_time_str: str) -> datetime | None:
  d_clean = str(rem_date_str or "").strip()
  t_clean = str(rem_time_str or "09:00").strip()
  if not d_clean:
    return None
  for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
    try:
      if fmt == "%Y-%m-%d":
        parsed_d = datetime.strptime(d_clean, fmt).date()
        t_parts = t_clean.split(":")
        hh = int(t_parts[0]) if len(t_parts) >= 1 else 0
        mm = int(t_parts[1]) if len(t_parts) >= 2 else 0
        return datetime(
            parsed_d.year, parsed_d.month, parsed_d.day, hh, mm, tzinfo=IST_TZ
        )
      parsed_dt = datetime.strptime(f"{d_clean} {t_clean}", fmt)
      return parsed_dt.replace(tzinfo=IST_TZ)
    except Exception:
      continue
  return None


DEFAULT_STUDENT_ALERT_SUBJECT = "Low Attendance Warning ({class_name}): {name}"
DEFAULT_STUDENT_ALERT_BODY = (
    "Dear {name},\n\n"
    "This is a reminder for {class_name} (Roll No: {roll_no}) that your"
    " overall attendance is currently {attendance}%, which is below the"
    " required {threshold}% limit as of {date}.\n"
    "Please attend classes regularly to cover the shortfall.\n\n"
    "Regards,\nClass Teacher"
)

DEFAULT_PARENT_ALERT_SUBJECT = "Low Attendance Alert ({class_name}): {name}"
DEFAULT_PARENT_ALERT_BODY = (
    "Dear Parent of {name},\n\n"
    "This is to inform you that {name} ({class_name}, Roll No: {roll_no})"
    " currently has {attendance}% overall attendance, which is below the"
    " required {threshold}% attendance limit as of {date}.\n"
    "Please ensure regular attendance.\n\n"
    "Regards,\nClass Teacher"
)

DEFAULT_SUBJECT_STUDENT_ALERT_SUBJECT = (
    "Low {subject_name} Attendance ({class_name}): {name}"
)
DEFAULT_SUBJECT_STUDENT_ALERT_BODY = (
    "Dear {name},\n\n"
    "This is a reminder for {class_name} (Roll No: {roll_no}) that your"
    " {subject_name} attendance is currently {attendance}%, which is below"
    " the required {threshold}% limit as of {date}.\n"
    "Please attend upcoming {subject_name} classes regularly.\n\n"
    "Regards,\nClass Teacher"
)

DEFAULT_SUBJECT_PARENT_ALERT_SUBJECT = (
    "Low {subject_name} Attendance Alert ({class_name}): {name}"
)
DEFAULT_SUBJECT_PARENT_ALERT_BODY = (
    "Dear Parent of {name},\n\n"
    "This is to inform you that {name} ({class_name}, Roll No: {roll_no})"
    " currently has {attendance}% attendance in {subject_name}, which is below"
    " the required {threshold}% attendance limit as of {date}.\n"
    "Please ensure regular attendance.\n\n"
    "Regards,\nClass Teacher"
)

DEFAULT_SUBJECTS_BY_CLASS = {
    "class_1": [
        "Overall TUT Att.",
        "Overall TH Att.",
        "Overall PR Att.",
        "Math",
        "Science",
        "English",
    ],
    "class_2": [
        "Overall TUT Att.",
        "Overall TH Att.",
        "Overall PR Att.",
        "Physics",
        "Chemistry",
        "Calculus",
    ],
}

DEFAULT_STUDENTS_CLASS_1 = [
    {
        "roll_no": "101",
        "name": "Aadarsh Patil",
        "email": "aadarshpatil7620@gmail.com",
        "parent_email": "aadarshpatil80555@gmail.com",
        "phone": "",
        "present_units": 0.0,
        "total_units": 0.0,
        "attendance_pct": 0.0,
        "has_attendance": False,
        "subjects": {},
    },
    {
        "roll_no": "102",
        "name": "Priya Patel",
        "email": "priya.student@example.com",
        "parent_email": "priya.parent@example.com",
        "phone": "",
        "present_units": 0.0,
        "total_units": 0.0,
        "attendance_pct": 0.0,
        "has_attendance": False,
        "subjects": {},
    },
]

DEFAULT_STUDENTS_CLASS_2 = [
    {
        "roll_no": "201",
        "name": "Aarav Kulkarni",
        "email": "aarav.student201@example.com",
        "parent_email": "aarav.parent201@example.com",
        "phone": "",
        "present_units": 0.0,
        "total_units": 0.0,
        "attendance_pct": 0.0,
        "has_attendance": False,
        "subjects": {},
    },
    {
        "roll_no": "202",
        "name": "Meera Joshi",
        "email": "meera.student202@example.com",
        "parent_email": "meera.parent202@example.com",
        "phone": "",
        "present_units": 0.0,
        "total_units": 0.0,
        "attendance_pct": 0.0,
        "has_attendance": False,
        "subjects": {},
    },
]

PERSONAL_PRESETS = {
    "Custom Message": {
        "student_subject": "Notice for {name} — {class_name} ({date})",
        "student_body": (
            "Dear {name},\n\n"
            "This is a personal update for {class_name} (Roll No:"
            " {roll_no}):\n\n"
            "[Write your message for the student here]\n\n"
            "Regards,\nClass Teacher"
        ),
        "parent_subject": (
            "Parent Notice regarding {name} — {class_name} ({date})"
        ),
        "parent_body": (
            "Dear Parent of {name},\n\n"
            "This is a personal update regarding your ward {name}"
            " ({class_name}, Roll No: {roll_no}):\n\n"
            "[Write your message for the parent here]\n\n"
            "Regards,\nClass Teacher"
        ),
    },
    "Parent-Teacher Meeting": {
        "student_subject": "Parent-Teacher Meeting Schedule — {class_name}",
        "student_body": (
            "Dear {name},\n\n"
            "Please inform your parents that a brief meeting is scheduled for"
            " {class_name} (Roll No: {roll_no}) on {date}.\n"
            "Ensure you bring your class record book.\n\n"
            "Regards,\nClass Teacher"
        ),
        "parent_subject": (
            "Parent-Teacher Meeting Invitation — {name} ({class_name})"
        ),
        "parent_body": (
            "Dear Parent of {name},\n\n"
            "You are invited to a brief meeting regarding {name}'s academic"
            " progress in {class_name} (Roll No: {roll_no}) on {date}.\n"
            "Please reply or contact the class office to confirm your"
            " slot.\n\n"
            "Regards,\nClass Teacher"
        ),
    },
    "Assignment / Lab Submission": {
        "student_subject": "Pending Submission Reminder — {class_name}",
        "student_body": (
            "Dear {name},\n\n"
            "This is a reminder for {class_name} (Roll No: {roll_no}, issued"
            " {date}) to complete and submit your pending assignment or lab"
            " work on time.\n\n"
            "Regards,\nClass Teacher"
        ),
        "parent_subject": (
            "Pending Submission Update for {name} — {class_name}"
        ),
        "parent_body": (
            "Dear Parent of {name},\n\n"
            "This is to inform you that {name} ({class_name}, Roll No:"
            " {roll_no}) has a pending assignment or lab submission as of"
            " {date}.\n"
            "Kindly ensure it is completed on time.\n\n"
            "Regards,\nClass Teacher"
        ),
    },
    "Exam & Assessment Notice": {
        "student_subject": "Upcoming Assessment Notice — {class_name}",
        "student_body": (
            "Dear {name},\n\n"
            "Please note the upcoming assessment schedule for {class_name}"
            " (Roll No: {roll_no}), issued on {date}.\n"
            "Ensure all preparation materials and notes are ready.\n\n"
            "Regards,\nClass Teacher"
        ),
        "parent_subject": (
            "Upcoming Assessment Schedule — {name} ({class_name})"
        ),
        "parent_body": (
            "Dear Parent of {name},\n\n"
            "Please note the upcoming assessment schedule for your ward {name}"
            " in {class_name} (Roll No: {roll_no}), issued on {date}.\n"
            "We appreciate your support in their preparation.\n\n"
            "Regards,\nClass Teacher"
        ),
    },
}

SLOTS_CONFIG = [
    {
        "id": "slot_1",
        "step": "01",
        "circle_label": "Alerts",
        "tag": "ATTENDANCE ALERTS",
        "title": "Send Attendance Alert",
        "summary": (
            "Upload attendance sheets (.xlsx / .csv) where the last column is"
            " Overall Attendance for Slot 01 alerts, and send separate"
            " low-attendance alerts to Students ('Dear {name}') and Parents"
            " ('Dear Parent of {name}')."
        ),
        "points": [
            (
                "Reads the last column as Overall Attendance for Slot 01 alerts"
                " while routing subjects and TUT/TH/PR to the Subject slot."
            ),
            (
                "Automatically sends separate low-attendance emails to Student"
                " Email ('Dear {name}') and Parent Email ('Dear Parent of"
                " {name}') by default, with optional SMS/WhatsApp if Twilio"
                " is enabled."
            ),
            (
                "Edit either template in Slot 01 anytime, or toggle off"
                " student warning emails if you only want parent alerts."
            ),
        ],
    },
    {
        "id": "slot_2",
        "step": "02",
        "circle_label": "Personal",
        "tag": "PERSONAL & CLASS MAILS",
        "title": "Personal Notification Send Email",
        "summary": (
            "Send separate customized messages to Students ('Dear {name}') and"
            " Parents ('Dear Parent of {name}') with independent message"
            " editors."
        ),
        "points": [
            (
                "Edit the Student Message ('Dear {name}') and Parent Message"
                " ('Dear Parent of {name}') independently before sending."
            ),
            (
                "Target individual student(s) in the active class or select"
                " specific/all classes."
            ),
            (
                "Supports {name}, {class_name}, {roll_no}, and {date} in both"
                " student and parent messages."
            ),
        ],
    },
    {
        "id": "slot_6",
        "step": "03",
        "circle_label": "Reminders",
        "tag": "DATE & TIME REMINDERS",
        "title": "Scheduled Reminders",
        "summary": (
            "Schedule a reminder for a specific IST date and time for chosen"
            " class(es) or total classes; when that date & time arrives, a"
            " notification email goes to the teacher and reminder emails go to"
            " students."
        ),
        "points": [
            (
                "Choose Specific Class(es) or Total Classes (All Classes) and"
                " set both target reminder date and exact IST time (HH:MM)."
            ),
            (
                "When the scheduled IST date & time arrives, sends a Teacher"
                " Notification email and Student Reminder emails ('Dear"
                " {name}')."
            ),
            (
                "Supports {name}, {class_name}, {roll_no}, {title},"
                " {reminder_date}, and {reminder_time} placeholders, plus"
                " manual Send Now."
            ),
        ],
    },
    {
        "id": "slot_7",
        "step": "04",
        "circle_label": "Subjects",
        "tag": "SUBJECT PERFORMANCE & DEFAULTERS",
        "title": "Subject Performance & Defaulters",
        "summary": (
            "Includes default Overall TUT Att., Overall TH Att., and Overall"
            " PR Att. alongside all subject columns; click any circular ring"
            " card to inspect defaulters and send subject alerts."
        ),
        "points": [
            (
                "Pre-includes default Overall TUT Att., Overall TH Att., and"
                " Overall PR Att. in every class plus all subject columns from"
                " uploaded sheets."
            ),
            (
                "Parses cells like '9/11 (82%)' or percentages/units and"
                " supports Clear % for the active subject."
            ),
            (
                "Click any subject ring card to inspect subject-specific"
                " defaulters, export CSV, or email subject defaulters directly."
            ),
        ],
    },
    {
        "id": "slot_4",
        "step": "05",
        "circle_label": "Trace Log",
        "tag": "DELIVERY AUDIT & LOGS",
        "title": "Trace Emails",
        "summary": (
            "Trace all dispatched attendance alerts, personal notifications,"
            " and scheduled reminders with filters and CSV export."
        ),
        "points": [
            (
                "Tracks sent counts, failed/skipped counts, timestamps, and"
                " error notes."
            ),
            (
                "Filter logs by class or mail type (Attendance Alert, Personal"
                " Notification, Scheduled Reminder)."
            ),
            ("Export the trace log as CSV or clear history anytime."),
        ],
    },
    {
        "id": "slot_5",
        "step": "06",
        "circle_label": "Roster",
        "tag": "STUDENT ROSTER",
        "title": "Adding Student Info",
        "summary": (
            "Add individual students or bulk-import Student Info (.csv /"
            " .xlsx) with Roll No, Name, Student Email, Parent Email, and"
            " Phone."
        ),
        "points": [
            (
                "Add single students (Roll No, Student Name, Student Email,"
                " Parent Email, Phone) to the active class."
            ),
            (
                "Import .csv or .xlsx rosters (including parent_email and"
                " phone) to replace or merge by Roll No."
            ),
            (
                "Edit contact details while calculated overall % stays"
                " protected from manual edits."
            ),
        ],
    },
    {
        "id": "slot_3",
        "step": "07",
        "circle_label": "Defaulters",
        "tag": "SHORTFALL ANALYTICS",
        "title": "Defaulter List",
        "summary": (
            "Inspect students below the class overall attendance limit, see"
            " recovery classes needed, and export or email defaulters &"
            " parents."
        ),
        "points": [
            (
                "Lists students strictly below the active class's overall"
                " attendance cutoff %."
            ),
            (
                "Shows shortfall % and estimated consecutive present classes"
                " needed to reach the cutoff."
            ),
            (
                "Download CSV or send separate low-attendance alert emails to"
                " defaulters' students and parents in one click."
            ),
        ],
    },
]


def is_valid_email(val: str) -> bool:
  s = str(val or "").strip()
  return "@" in s and "." in s.split("@")[-1]


def normalize_phone_e164(raw_phone: str, default_cc: str = "+91") -> str:
  digits = re.sub(r"\D", "", str(raw_phone or ""))
  if not digits:
    return ""
  if len(digits) == 10:
    return f"{default_cc}{digits}"
  if digits.startswith("91") and len(digits) == 12:
    return f"+{digits}"
  return f"+{digits}"


def is_valid_e164_phone(phone_val: str) -> bool:
  return bool(re.fullmatch(r"\+[1-9]\d{7,14}", str(phone_val or "").strip()))


def has_twilio_configured() -> bool:
  sid = str(st.session_state.get("twilio_account_sid", "")).strip()
  tok = str(st.session_state.get("twilio_auth_token", "")).strip()
  sms_from = str(st.session_state.get("twilio_sms_from", "")).strip()
  wa_from = str(st.session_state.get("twilio_whatsapp_from", "")).strip()
  return bool(
      TwilioClient is not None and sid and tok and (sms_from or wa_from)
  )


def send_twilio_sms(to_phone: str, body_text: str) -> tuple[bool, str]:
  formatted_to = normalize_phone_e164(to_phone)
  if not is_valid_e164_phone(formatted_to):
    return False, f"Invalid SMS phone number: {to_phone}"
  if TwilioClient is None:
    return False, "Twilio SDK not installed. Run: pip install twilio"
  sid = str(st.session_state.get("twilio_account_sid", "")).strip()
  tok = str(st.session_state.get("twilio_auth_token", "")).strip()
  sms_from = str(st.session_state.get("twilio_sms_from", "")).strip()
  if not sid or not tok or not sms_from:
    return False, "Twilio SMS credentials or SMS From number not configured."
  try:
    client = TwilioClient(sid, tok)
    msg = client.messages.create(
        body=body_text, from_=sms_from, to=formatted_to
    )
    return True, f"SMS sent ({msg.sid})"
  except Exception as exc:
    return False, f"SMS failed ({formatted_to}): {exc}"


def send_twilio_whatsapp(to_phone: str, body_text: str) -> tuple[bool, str]:
  formatted_to = normalize_phone_e164(to_phone)
  if not is_valid_e164_phone(formatted_to):
    return False, f"Invalid WhatsApp number: {to_phone}"
  if TwilioClient is None:
    return False, "Twilio SDK not installed. Run: pip install twilio"
  sid = str(st.session_state.get("twilio_account_sid", "")).strip()
  tok = str(st.session_state.get("twilio_auth_token", "")).strip()
  wa_from = str(st.session_state.get("twilio_whatsapp_from", "")).strip()
  if not sid or not tok or not wa_from:
    return (
        False,
        "Twilio WhatsApp credentials or WhatsApp From number not configured.",
    )
  wa_sender = (
      wa_from if wa_from.startswith("whatsapp:") else f"whatsapp:{wa_from}"
  )
  try:
    client = TwilioClient(sid, tok)
    msg = client.messages.create(
        body=body_text, from_=wa_sender, to=f"whatsapp:{formatted_to}"
    )
    return True, f"WhatsApp sent ({msg.sid})"
  except Exception as exc:
    return False, f"WhatsApp failed ({formatted_to}): {exc}"


def normalize_subject_name(raw_name: str) -> str:
  cleaned = re.sub(r"\s+", " ", str(raw_name or "").strip())
  return cleaned[:32]


def format_circle_badge_text(label: str) -> str:
  cleaned = normalize_subject_name(label)
  if not cleaned:
    return "SUB"
  if len(cleaned) <= 8:
    return cleaned
  words = cleaned.split(" ")
  if len(words) >= 2 and all(len(w) <= 7 for w in words[:2]):
    return f"{words[0]}<br>{words[1]}"
  return cleaned[:8]


def get_secret_or_env(key_name: str) -> str:
  try:
    if key_name in st.secrets and str(st.secrets[key_name]).strip():
      return str(st.secrets[key_name]).strip()
  except Exception:
    pass
  return str(os.environ.get(key_name, "")).strip()


def get_database_url() -> str:
  return get_secret_or_env("DATABASE_URL")


def get_fernet() -> Fernet:
  explicit_key = get_secret_or_env("APP_ENCRYPTION_KEY")
  if explicit_key:
    try:
      return Fernet(explicit_key.encode("utf-8"))
    except Exception:
      pass

  db_url = get_database_url()
  if db_url:
    derived = base64.urlsafe_b64encode(
        hashlib.sha256(f"attendflow-app-pw:{db_url}".encode("utf-8")).digest()
    )
    return Fernet(derived)

  if not LOCAL_KEY_FILE.exists():
    try:
      LOCAL_KEY_FILE.write_bytes(Fernet.generate_key())
    except Exception:
      pass

  if LOCAL_KEY_FILE.exists():
    try:
      return Fernet(LOCAL_KEY_FILE.read_bytes().strip())
    except Exception:
      pass

  fallback_seed = hashlib.sha256(b"attendflow-local-fallback-key").digest()
  return Fernet(base64.urlsafe_b64encode(fallback_seed))


def normalize_app_password(raw_pw: str) -> str:
  return "".join(str(raw_pw or "").split()).replace("-", "")


def is_valid_16char_app_password(raw_pw: str) -> bool:
  cleaned = normalize_app_password(raw_pw)
  return len(cleaned) == 16 and cleaned.isalnum()


def mask_app_password(plain_pw: str) -> str:
  cleaned = normalize_app_password(plain_pw)
  if not cleaned:
    return "Not configured"
  if len(cleaned) <= 8:
    return "•" * len(cleaned)
  return f"{cleaned[:4]} •••• •••• {cleaned[-4:]}"


def encrypt_app_password(plain_pw: str) -> str:
  cleaned = normalize_app_password(plain_pw)
  if not cleaned:
    return ""
  token = get_fernet().encrypt(cleaned.encode("utf-8"))
  return f"enc::{token.decode('utf-8')}"


def decrypt_app_password(stored_val: str) -> str:
  raw = str(stored_val or "").strip()
  if not raw:
    return ""
  if raw.startswith("enc::"):
    cipher_part = raw[5:].encode("utf-8")
    try:
      return get_fernet().decrypt(cipher_part).decode("utf-8")
    except InvalidToken:
      return ""
  return normalize_app_password(raw)


def ensure_db_table(db_url: str) -> None:
  if not db_url or psycopg is None:
    return
  with psycopg.connect(db_url, connect_timeout=10) as conn:
    with conn.cursor() as cur:
      cur.execute("""
          create table if not exists teacher_workspaces (
            teacher_email text primary key,
            state_json jsonb not null default '{}'::jsonb,
            updated_at timestamptz not null default now()
          );
          """)
    conn.commit()


def load_all_teacher_workspaces_from_db() -> dict[str, dict]:
  db_url = get_database_url()
  if not db_url or psycopg is None:
    return {}
  results: dict[str, dict] = {}
  try:
    ensure_db_table(db_url)
    with psycopg.connect(db_url, connect_timeout=10) as conn:
      with conn.cursor() as cur:
        cur.execute("select teacher_email, state_json from teacher_workspaces")
        for t_email, s_json in cur.fetchall():
          clean_e = str(t_email or "").strip().lower()
          if not clean_e:
            continue
          if isinstance(s_json, dict):
            results[clean_e] = s_json
          elif isinstance(s_json, str):
            parsed = json.loads(s_json)
            if isinstance(parsed, dict):
              results[clean_e] = parsed
  except Exception as e:
    st.session_state.db_status_msg = f"DB read warning: {e}"
  return results


def load_teacher_record_from_db(teacher_email: str) -> dict:
  clean_email = str(teacher_email or "").strip().lower()
  db_url = get_database_url()
  if not clean_email or not db_url or psycopg is None:
    return {}
  try:
    ensure_db_table(db_url)
    with psycopg.connect(db_url, connect_timeout=10) as conn:
      with conn.cursor() as cur:
        cur.execute(
            "select state_json from teacher_workspaces where teacher_email ="
            " %s",
            (clean_email,),
        )
        row = cur.fetchone()
        if row and isinstance(row[0], dict):
          return row[0]
        if row and isinstance(row[0], str):
          parsed = json.loads(row[0])
          return parsed if isinstance(parsed, dict) else {}
  except Exception as e:
    st.session_state.db_status_msg = f"DB read warning: {e}"
  return {}


def save_teacher_record_to_db(
    teacher_email: str, workspace_payload: dict
) -> bool:
  clean_email = str(teacher_email or "").strip().lower()
  db_url = get_database_url()
  if not clean_email or not db_url or psycopg is None:
    return False
  try:
    ensure_db_table(db_url)
    serialized = json.dumps(workspace_payload)
    with psycopg.connect(db_url, connect_timeout=10) as conn:
      with conn.cursor() as cur:
        cur.execute(
            """
            insert into teacher_workspaces (teacher_email, state_json, updated_at)
            values (%s, %s::jsonb, now())
            on conflict (teacher_email)
            do update set state_json = excluded.state_json, updated_at = now()
            """,
            (clean_email, serialized),
        )
      conn.commit()
    st.session_state.db_status_msg = ""
    return True
  except Exception as e:
    st.session_state.db_status_msg = f"DB save warning: {e}"
    return False


def hash_password(plain_password: str, salt: str | None = None) -> dict:
  clean_salt = salt or secrets.token_hex(16)
  digest = hashlib.sha256(
      f"{clean_salt}:{plain_password}".encode("utf-8")
  ).hexdigest()
  return {"salt": clean_salt, "hash": digest}


def verify_password(plain_password: str, auth_record: dict | None) -> bool:
  if not isinstance(auth_record, dict):
    return False
  salt = str(auth_record.get("salt", ""))
  expected = str(auth_record.get("hash", ""))
  if not salt or not expected:
    return False
  computed = hashlib.sha256(
      f"{salt}:{plain_password}".encode("utf-8")
  ).hexdigest()
  return secrets.compare_digest(computed, expected)


def sanitize_subject_records(raw_subjects) -> dict[str, dict]:
  clean_map: dict[str, dict] = {}
  if not isinstance(raw_subjects, dict):
    return clean_map
  for subj_key, sdata in raw_subjects.items():
    sname = normalize_subject_name(subj_key)
    if not sname or not isinstance(sdata, dict):
      continue
    has_att = bool(sdata.get("has_attendance", False))
    pres_u = float(sdata.get("present_units", 0.0) or 0.0)
    tot_u = float(sdata.get("total_units", 0.0) or 0.0)
    if tot_u > 0:
      pct = round(max(0.0, min(100.0, (pres_u / tot_u) * 100.0)), 1)
      has_att = True
    elif has_att:
      pct = round(
          max(0.0, min(100.0, float(sdata.get("attendance_pct", 0.0) or 0.0))),
          1,
      )
      pres_u = pct
      tot_u = 100.0
    else:
      pct = 0.0
      pres_u = 0.0
      tot_u = 0.0
    clean_map[sname] = {
        "present_units": pres_u,
        "total_units": tot_u,
        "attendance_pct": pct,
        "has_attendance": has_att,
    }
  return clean_map


def sanitize_student_record(student: dict, fallback_roll: str) -> dict:
  roll = str(student.get("roll_no", fallback_roll)).strip() or fallback_roll
  name = str(student.get("name", "Student")).strip()
  email = str(student.get("email", "")).strip()
  parent_email = str(student.get("parent_email", "")).strip()
  raw_phone = str(student.get("phone", "") or "").strip()
  phone = normalize_phone_e164(raw_phone) if raw_phone else ""

  has_pct = bool(student.get("has_attendance", False))
  pres_u = float(student.get("present_units", 0.0) or 0.0)
  tot_u = float(student.get("total_units", 0.0) or 0.0)

  if tot_u > 0:
    pct = round(max(0.0, min(100.0, (pres_u / tot_u) * 100.0)), 1)
    has_pct = True
  elif has_pct:
    pct = round(
        max(0.0, min(100.0, float(student.get("attendance_pct", 0.0) or 0.0))),
        1,
    )
    pres_u = pct
    tot_u = 100.0
  else:
    pct = 0.0
    pres_u = 0.0
    tot_u = 0.0

  return {
      "roll_no": roll,
      "name": name,
      "email": email,
      "parent_email": parent_email,
      "phone": phone,
      "present_units": pres_u,
      "total_units": tot_u,
      "attendance_pct": pct,
      "has_attendance": has_pct,
      "subjects": sanitize_subject_records(student.get("subjects")),
  }


def make_default_class(
    class_id: str,
    class_name: str,
    threshold: int = 75,
    students: list[dict] | None = None,
    subjects: list[str] | None = None,
) -> dict:
  roster = (
      [
          sanitize_student_record(s, str(i + 101))
          for i, s in enumerate(students)
          if isinstance(s, dict)
      ]
      if students is not None
      else []
  )
  subj_list: list[str] = []
  for def_col in DEFAULT_OVERALL_BREAKDOWN_COLS:
    norm_d = normalize_subject_name(def_col)
    if norm_d and norm_d.lower() not in {x.lower() for x in subj_list}:
      subj_list.append(norm_d)

  for item in subjects or DEFAULT_SUBJECTS_BY_CLASS.get(
      class_id, ["Mathematics", "Science", "English"]
  ):
    norm_s = normalize_subject_name(item)
    if norm_s and norm_s.lower() not in {x.lower() for x in subj_list}:
      subj_list.append(norm_s)
  return {
      "id": class_id,
      "name": class_name,
      "threshold": int(threshold),
      "subjects": subj_list,
      "students": roster,
  }


def make_default_classes() -> dict[str, dict]:
  return {
      "class_1": make_default_class(
          "class_1",
          "Class A - General",
          threshold=75,
          students=DEFAULT_STUDENTS_CLASS_1,
          subjects=DEFAULT_SUBJECTS_BY_CLASS["class_1"],
      ),
      "class_2": make_default_class(
          "class_2",
          "Class B - Honours",
          threshold=80,
          students=DEFAULT_STUDENTS_CLASS_2,
          subjects=DEFAULT_SUBJECTS_BY_CLASS["class_2"],
      ),
  }


def normalize_classes(raw_classes) -> tuple[dict[str, dict], str]:
  classes_map: dict[str, dict] = {}
  if isinstance(raw_classes, dict) and raw_classes:
    for cid, cdata in raw_classes.items():
      if not isinstance(cdata, dict):
        continue
      clean_cid = str(cid).strip() or f"class_{len(classes_map) + 1}"
      cname = str(cdata.get("name", clean_cid)).strip() or clean_cid
      cthresh = int(cdata.get("threshold", 75) or 75)
      cstuds = [
          sanitize_student_record(s, str(i + 101))
          for i, s in enumerate(cdata.get("students") or [])
          if isinstance(s, dict)
      ]

      subj_list: list[str] = []
      for def_col in DEFAULT_OVERALL_BREAKDOWN_COLS:
        norm_d = normalize_subject_name(def_col)
        if norm_d and norm_d.lower() not in {x.lower() for x in subj_list}:
          subj_list.append(norm_d)

      raw_subjs = cdata.get("subjects")
      if isinstance(raw_subjs, list):
        for s_item in raw_subjs:
          sn = normalize_subject_name(s_item)
          if sn and sn.lower() not in {x.lower() for x in subj_list}:
            subj_list.append(sn)
      for st_obj in cstuds:
        for sk in (st_obj.get("subjects") or {}).keys():
          sn = normalize_subject_name(sk)
          if sn and sn.lower() not in {x.lower() for x in subj_list}:
            subj_list.append(sn)
      if not subj_list and raw_subjs is None:
        subj_list = list(
            DEFAULT_SUBJECTS_BY_CLASS.get(
                clean_cid, ["Mathematics", "Science", "English"]
            )
        )

      classes_map[clean_cid] = {
          "id": clean_cid,
          "name": cname,
          "threshold": cthresh,
          "subjects": subj_list,
          "students": cstuds,
      }

  if not classes_map:
    classes_map = make_default_classes()

  first_id = next(iter(classes_map.keys()))
  return classes_map, first_id


def get_active_class() -> dict:
  classes_map: dict[str, dict] = st.session_state.get("classes", {})
  if not classes_map:
    classes_map, first_id = normalize_classes(None)
    st.session_state.classes = classes_map
    st.session_state.active_class_id = first_id

  active_id = str(st.session_state.get("active_class_id", "")).strip()
  if active_id not in classes_map:
    active_id = next(iter(classes_map.keys()))
    st.session_state.active_class_id = active_id
  return classes_map[active_id]


def set_active_class_id(new_class_id: str, persist: bool = True) -> None:
  classes_map: dict[str, dict] = st.session_state.get("classes", {})
  clean_id = str(new_class_id or "").strip()
  if clean_id in classes_map:
    st.session_state.active_class_id = clean_id
    if persist:
      save_persistent_data()


def build_workspace_payload(email_key: str) -> dict:
  active_cls = get_active_class()
  clean_email = str(email_key or "").strip().lower()
  accounts_map = st.session_state.get("teacher_accounts", {})
  acct_entry = (
      accounts_map.get(clean_email, {})
      if isinstance(accounts_map, dict)
      else {}
  )

  current_app_pw = normalize_app_password(
      st.session_state.get("teacher_app_password", "")
  )
  stored_enc_pw = (
      encrypt_app_password(current_app_pw)
      if current_app_pw
      else str(acct_entry.get("encrypted_app_password", ""))
  )

  raw_tw_tok = str(st.session_state.get("twilio_auth_token", "") or "").strip()
  stored_enc_tw_tok = (
      encrypt_app_password(raw_tw_tok)
      if raw_tw_tok
      else str(acct_entry.get("encrypted_twilio_auth_token", ""))
  )

  return {
      "password": acct_entry.get("password"),
      "encrypted_app_password": stored_enc_pw,
      "twilio_account_sid": str(
          st.session_state.get("twilio_account_sid", "") or ""
      ).strip(),
      "encrypted_twilio_auth_token": stored_enc_tw_tok,
      "twilio_sms_from": str(
          st.session_state.get("twilio_sms_from", "") or ""
      ).strip(),
      "twilio_whatsapp_from": str(
          st.session_state.get("twilio_whatsapp_from", "") or ""
      ).strip(),
      "classes": st.session_state.get("classes", {}),
      "active_class_id": st.session_state.get(
          "active_class_id", active_cls["id"]
      ),
      "auto_send_on_upload": bool(
          st.session_state.get("auto_send_on_upload", True)
      ),
      "alert_include_student": bool(
          st.session_state.get("alert_include_student", True)
      ),
      "slot7_include_parent_alert": bool(
          st.session_state.get("slot7_include_parent_alert", True)
      ),
      "student_subject_template": str(
          st.session_state.get(
              "student_subject_template",
              DEFAULT_STUDENT_ALERT_SUBJECT,
          )
      ),
      "student_body_template": str(
          st.session_state.get(
              "student_body_template",
              DEFAULT_STUDENT_ALERT_BODY,
          )
      ),
      "subject_template": str(
          st.session_state.get(
              "subject_template",
              DEFAULT_PARENT_ALERT_SUBJECT,
          )
      ),
      "body_template": str(
          st.session_state.get(
              "body_template",
              DEFAULT_PARENT_ALERT_BODY,
          )
      ),
      "subject_student_subject_template": str(
          st.session_state.get(
              "subject_student_subject_template",
              DEFAULT_SUBJECT_STUDENT_ALERT_SUBJECT,
          )
      ),
      "subject_student_body_template": str(
          st.session_state.get(
              "subject_student_body_template",
              DEFAULT_SUBJECT_STUDENT_ALERT_BODY,
          )
      ),
      "subject_parent_subject_template": str(
          st.session_state.get(
              "subject_parent_subject_template",
              DEFAULT_SUBJECT_PARENT_ALERT_SUBJECT,
          )
      ),
      "subject_parent_body_template": str(
          st.session_state.get(
              "subject_parent_body_template",
              DEFAULT_SUBJECT_PARENT_ALERT_BODY,
          )
      ),
      "scheduled_reminders": st.session_state.get("scheduled_reminders", []),
      "dispatch_history": st.session_state.get("dispatch_history", []),
  }


def apply_workspace_to_session(email_key: str, data: dict) -> None:
  clean_email = str(email_key or "").strip().lower()
  if not isinstance(data, dict):
    data = {}

  saved_enc_pw = str(data.get("encrypted_app_password", "") or "").strip()
  decrypted_pw = decrypt_app_password(saved_enc_pw)

  saved_enc_tw = str(data.get("encrypted_twilio_auth_token", "") or "").strip()
  decrypted_tw = decrypt_app_password(saved_enc_tw)

  prev_acct = (
      st.session_state.teacher_accounts.get(clean_email, {})
      if isinstance(st.session_state.teacher_accounts, dict)
      else {}
  )
  pw_obj = (
      data.get("password")
      if isinstance(data.get("password"), dict)
      else prev_acct.get("password")
  )
  st.session_state.teacher_accounts[clean_email] = {
      "password": pw_obj,
      "encrypted_app_password": saved_enc_pw
      or prev_acct.get("encrypted_app_password", ""),
      "encrypted_twilio_auth_token": saved_enc_tw
      or prev_acct.get("encrypted_twilio_auth_token", ""),
  }
  st.session_state.teacher_app_password = decrypted_pw
  st.session_state.twilio_account_sid = str(
      data.get("twilio_account_sid", "") or ""
  ).strip()
  st.session_state.twilio_auth_token = decrypted_tw
  st.session_state.twilio_sms_from = str(
      data.get("twilio_sms_from", "") or ""
  ).strip()
  st.session_state.twilio_whatsapp_from = str(
      data.get("twilio_whatsapp_from", "") or ""
  ).strip()

  classes_map, first_id = normalize_classes(data.get("classes"))
  st.session_state.classes = classes_map
  saved_active = str(data.get("active_class_id", first_id)).strip()
  st.session_state.active_class_id = (
      saved_active if saved_active in classes_map else first_id
  )

  st.session_state.auto_send_on_upload = bool(
      data.get("auto_send_on_upload", True)
  )
  st.session_state.alert_include_student = bool(
      data.get("alert_include_student", True)
  )
  st.session_state.slot7_include_parent_alert = bool(
      data.get("slot7_include_parent_alert", True)
  )
  st.session_state.student_subject_template = str(
      data.get("student_subject_template") or DEFAULT_STUDENT_ALERT_SUBJECT
  )
  st.session_state.student_body_template = str(
      data.get("student_body_template") or DEFAULT_STUDENT_ALERT_BODY
  )
  st.session_state.subject_template = str(
      data.get("subject_template") or DEFAULT_PARENT_ALERT_SUBJECT
  )
  st.session_state.body_template = str(
      data.get("body_template") or DEFAULT_PARENT_ALERT_BODY
  )
  st.session_state.subject_student_subject_template = str(
      data.get("subject_student_subject_template")
      or DEFAULT_SUBJECT_STUDENT_ALERT_SUBJECT
  )
  st.session_state.subject_student_body_template = str(
      data.get("subject_student_body_template")
      or DEFAULT_SUBJECT_STUDENT_ALERT_BODY
  )
  st.session_state.subject_parent_subject_template = str(
      data.get("subject_parent_subject_template")
      or DEFAULT_SUBJECT_PARENT_ALERT_SUBJECT
  )
  st.session_state.subject_parent_body_template = str(
      data.get("subject_parent_body_template")
      or DEFAULT_SUBJECT_PARENT_ALERT_BODY
  )
  raw_rems = data.get("scheduled_reminders")
  st.session_state.scheduled_reminders = (
      list(raw_rems) if isinstance(raw_rems, list) else []
  )
  raw_hist = data.get("dispatch_history")
  st.session_state.dispatch_history = (
      list(raw_hist) if isinstance(raw_hist, list) else []
  )


def load_local_fallback() -> dict:
  if STATE_FILE.exists():
    try:
      data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
      return data if isinstance(data, dict) else {}
    except Exception:
      return {}
  return {}


def save_local_fallback(all_local: dict) -> None:
  if get_database_url():
    return
  try:
    STATE_FILE.write_text(json.dumps(all_local, indent=2), encoding="utf-8")
  except Exception:
    pass


def save_persistent_data(email_override: str | None = None) -> bool:
  clean_email = (
      str(
          email_override
          if email_override is not None
          else st.session_state.get("teacher_email", "")
      )
      .strip()
      .lower()
  )
  if not clean_email:
    return False
  payload = build_workspace_payload(clean_email)
  if get_database_url():
    return save_teacher_record_to_db(clean_email, payload)
  local_all = load_local_fallback()
  workspaces = (
      dict(local_all.get("workspaces"))
      if isinstance(local_all.get("workspaces"), dict)
      else {}
  )
  workspaces[clean_email] = payload
  local_all["workspaces"] = workspaces
  local_all["last_email"] = clean_email
  save_local_fallback(local_all)
  return True


def load_teacher_workspace(email_key: str) -> dict:
  clean_email = str(email_key or "").strip().lower()
  if not clean_email:
    return {}
  if get_database_url():
    return load_teacher_record_from_db(clean_email)
  local_all = load_local_fallback()
  workspaces = (
      local_all.get("workspaces")
      if isinstance(local_all.get("workspaces"), dict)
      else {}
  )
  return workspaces.get(clean_email, {}) if isinstance(workspaces, dict) else {}


def find_student_progress_by_role_email(email_query: str, role: str) -> list[dict]:
  target_email = str(email_query or "").strip().lower()
  clean_role = str(role or "parent").strip().lower()
  if not target_email:
    return []

  all_workspaces: dict[str, dict] = {}
  if get_database_url():
    all_workspaces = load_all_teacher_workspaces_from_db()
  else:
    local_all = load_local_fallback()
    raw_ws = local_all.get("workspaces")
    if isinstance(raw_ws, dict):
      all_workspaces = {
          str(k).strip().lower(): v
          for k, v in raw_ws.items()
          if isinstance(v, dict)
      }

  cur_teacher = str(st.session_state.get("teacher_email", "")).strip().lower()
  if cur_teacher or st.session_state.get("classes"):
    session_payload = build_workspace_payload(cur_teacher or "default_session")
    all_workspaces[cur_teacher or "default_session"] = session_payload

  if not all_workspaces:
    all_workspaces["default_demo"] = {"classes": make_default_classes()}

  matches: list[dict] = []
  seen_keys: set[tuple[str, str, str]] = set()

  for ws_key, ws_data in all_workspaces.items():
    if not isinstance(ws_data, dict):
      continue
    classes_map, _ = normalize_classes(ws_data.get("classes"))
    for cid, c_obj in classes_map.items():
      cname = str(c_obj.get("name", cid)).strip()
      cutoff = int(c_obj.get("threshold", 75) or 75)
      class_subjects = [
          normalize_subject_name(s)
          for s in (c_obj.get("subjects") or [])
          if normalize_subject_name(s)
      ]
      for idx, st_obj in enumerate(c_obj.get("students") or []):
        if not isinstance(st_obj, dict):
          continue
        s_mail = str(st_obj.get("email") or "").strip().lower()
        p_mail = str(st_obj.get("parent_email") or "").strip().lower()

        if clean_role == "student":
          if s_mail != target_email:
            continue
        else:
          if not p_mail or p_mail != target_email:
            continue
          if s_mail and p_mail == s_mail:
            continue

        s_clean = sanitize_student_record(st_obj, str(idx + 101))
        dedup_key = (ws_key, cid, s_clean["roll_no"].lower())
        if dedup_key in seen_keys:
          continue
        seen_keys.add(dedup_key)

        has_att = bool(s_clean["has_attendance"])
        pct = float(s_clean["attendance_pct"])
        pres_u = float(s_clean["present_units"])
        tot_u = float(s_clean["total_units"])
        shortfall = round(max(0.0, float(cutoff) - pct), 1) if has_att else 0.0
        is_defaulter = has_att and (pct < cutoff)
        recovery_cls = (
            estimate_recovery_classes(pres_u, tot_u, cutoff)
            if is_defaulter
            else 0
        )

        if not has_att:
          status = "Pending Upload"
        elif is_defaulter:
          status = "Defaulter"
        elif pct < cutoff + 5.0:
          status = "Borderline"
        else:
          status = "Safe"

        subj_records = (
            s_clean.get("subjects")
            if isinstance(s_clean.get("subjects"), dict)
            else {}
        )
        ordered_subj_names = list(class_subjects)
        for sk in subj_records.keys():
          norm_sk = normalize_subject_name(sk)
          if norm_sk and norm_sk.lower() not in {
              x.lower() for x in ordered_subj_names
          }:
            ordered_subj_names.append(norm_sk)

        subj_rows: list[dict] = []
        for s_nm in ordered_subj_names:
          matched_s = None
          for rk, rv in subj_records.items():
            if normalize_subject_name(rk).lower() == s_nm.lower() and isinstance(
                rv, dict
            ):
              matched_s = rv
              break
          s_has = (
              bool(matched_s.get("has_attendance", False))
              if matched_s
              else False
          )
          s_pres = (
              float(matched_s.get("present_units", 0.0) or 0.0)
              if matched_s
              else 0.0
          )
          s_tot = (
              float(matched_s.get("total_units", 0.0) or 0.0)
              if matched_s
              else 0.0
          )
          s_pct = (
              round(float(matched_s.get("attendance_pct", 0.0) or 0.0), 1)
              if s_has
              else 0.0
          )
          s_short = (
              round(max(0.0, float(cutoff) - s_pct), 1) if s_has else 0.0
          )
          s_def = s_has and (s_pct < cutoff)
          s_rec = (
              estimate_recovery_classes(s_pres, s_tot, cutoff) if s_def else 0
          )
          if not s_has:
            s_status = "Pending Upload"
          elif s_def:
            s_status = "Defaulter"
          elif s_pct < cutoff + 5.0:
            s_status = "Borderline"
          else:
            s_status = "Safe"

          subj_rows.append({
              "Subject": s_nm,
              "Present": round(s_pres, 1),
              "Total": round(s_tot, 1),
              "Attendance %": s_pct,
              "Shortfall %": s_short,
              "Est. Classes Needed": s_rec,
              "Status": s_status,
              "Has Data": s_has,
          })

        matches.append({
            "teacher_workspace": ws_key,
            "class_id": cid,
            "class_name": cname,
            "threshold": cutoff,
            "roll_no": s_clean["roll_no"],
            "name": s_clean["name"],
            "email": s_clean["email"],
            "parent_email": s_clean["parent_email"],
            "phone": s_clean["phone"],
            "present_units": round(pres_u, 1),
            "total_units": round(tot_u, 1),
            "attendance_pct": pct,
            "shortfall": shortfall,
            "recovery_classes": recovery_cls,
            "has_attendance": has_att,
            "status": status,
            "subjects": subj_rows,
        })

  return matches


def clear_active_class_percentages() -> None:
  active_cls = get_active_class()
  preserved_name = str(active_cls.get("name", "Class")).strip()
  for idx, s in enumerate(active_cls.get("students", [])):
    if isinstance(s, dict):
      s["roll_no"] = str(s.get("roll_no", idx + 101)).strip()
      s["present_units"] = 0.0
      s["total_units"] = 0.0
      s["attendance_pct"] = 0.0
      s["has_attendance"] = False
  save_persistent_data()
  st.session_state.last_banner_msg = (
      f"Cleared calculated overall attendance for [{preserved_name}] at"
      f" {ist_now().strftime('%I:%M:%S %p')} IST — student info and subject"
      " records kept."
  )


def clear_subject_attendance(class_obj: dict, subject_name: str) -> None:
  clean_subj = normalize_subject_name(subject_name)
  if not clean_subj:
    return
  preserved_name = str(class_obj.get("name", "Class")).strip()
  for s in class_obj.get("students", []):
    if isinstance(s, dict) and isinstance(s.get("subjects"), dict):
      keys_to_drop = [
          k
          for k in s["subjects"].keys()
          if normalize_subject_name(k).lower() == clean_subj.lower()
      ]
      for kd in keys_to_drop:
        del s["subjects"][kd]
  save_persistent_data()
  st.session_state.last_banner_msg = (
      f"Cleared calculated attendance for [{preserved_name} • {clean_subj}] at"
      f" {ist_now().strftime('%I:%M:%S %p')} IST — student info and other"
      " subjects kept."
  )


def verify_gmail_login(sender_email: str, app_password: str) -> None:
  cleaned_pw = normalize_app_password(app_password)
  with smtplib.SMTP("smtp.gmail.com", 587, timeout=15) as smtp:
    smtp.starttls()
    smtp.login(sender_email.strip(), cleaned_pw)


def render_message_text(
    template_str: str,
    student_name: str,
    attendance: float,
    threshold: int,
    class_name: str,
    roll_no: str = "",
    subject_name: str = "",
) -> str:
  values = {
      "name": str(student_name),
      "attendance": f"{float(attendance):.1f}",
      "threshold": str(threshold),
      "date": str(ist_today()),
      "class_name": str(class_name),
      "roll_no": str(roll_no),
      "subject_name": str(subject_name),
  }
  out = str(template_str)
  for k, v in values.items():
    out = out.replace(f"{{{k}}}", v)
  return out


# ==========================================
# TEACHER EXCEL FORMAT PARSER & RING CARDS
# ==========================================
def _find_attendance_header_row(df_raw: pd.DataFrame) -> int:
  for r_idx in range(min(25, len(df_raw))):
    row_vals = [
        str(v).strip().lower() for v in df_raw.iloc[r_idx].tolist() if pd.notna(v)
    ]
    if any(k in row_vals for k in ("roll no", "roll_no", "roll")) and any(
        k in row_vals for k in ("name", "student name", "student_name")
    ):
      return r_idx
  return 0


def parse_attendance_cell_value(val) -> dict:
  """Parses cells like '9/11 (82%)', '100%', '84.31%', '0/0 (0%)', 'P', or numeric values."""
  if val is None or pd.isna(val):
    return {"has_value": False, "present": 0.0, "total": 0.0, "pct": 0.0}

  if isinstance(val, (int, float)):
    num = float(val)
    if math.isnan(num):
      return {"has_value": False, "present": 0.0, "total": 0.0, "pct": 0.0}
    pct = round(max(0.0, min(100.0, num)), 1)
    return {"has_value": True, "present": pct, "total": 100.0, "pct": pct}

  raw = str(val).strip()
  if not raw:
    return {"has_value": False, "present": 0.0, "total": 0.0, "pct": 0.0}

  low = raw.lower()
  if low in {"p", "present", "yes", "y", "true"}:
    return {"has_value": True, "present": 1.0, "total": 1.0, "pct": 100.0}
  if low in {"a", "absent", "no", "n", "false"}:
    return {"has_value": True, "present": 0.0, "total": 1.0, "pct": 0.0}

  frac_match = re.search(r"(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)", raw)
  if frac_match:
    p_val = float(frac_match.group(1))
    t_val = float(frac_match.group(2))
    if t_val <= 0:
      return {"has_value": False, "present": 0.0, "total": 0.0, "pct": 0.0}
    pct_match = re.search(r"\((\d+(?:\.\d+)?)\s*%\)", raw)
    if pct_match:
      pct = round(max(0.0, min(100.0, float(pct_match.group(1)))), 1)
    else:
      pct = round(max(0.0, min(100.0, (p_val / t_val) * 100.0)), 1)
    return {
        "has_value": True,
        "present": round(p_val, 1),
        "total": round(t_val, 1),
        "pct": pct,
    }

  cleaned_num = raw.rstrip("%").strip()
  try:
    pct = round(max(0.0, min(100.0, float(cleaned_num))), 1)
    return {"has_value": True, "present": pct, "total": 100.0, "pct": pct}
  except ValueError:
    return {"has_value": False, "present": 0.0, "total": 0.0, "pct": 0.0}


def import_teacher_attendance_dataframe(
    active_cls: dict,
    df_raw: pd.DataFrame,
    forced_subject_name: str | None = None,
) -> int:
  """Teacher sheet layout:
    - Last column -> Overall Total attendance (for Slot 01 Send Attendance Alert)
    - 3 columns before last -> Overall TUT Att., Overall TH Att., Overall PR Att. (in Subject slot)
    - Remaining columns -> Subjects (in Subject slot)
    If forced_subject_name is provided (single-subject upload in Slot 04), also stores under that subject.
    """
  if df_raw is None or df_raw.empty:
    return 0

  hdr_idx = _find_attendance_header_row(df_raw)
  headers = [
      str(c).strip() if pd.notna(c) and str(c).strip() else f"Col_{i}"
      for i, c in enumerate(df_raw.iloc[hdr_idx].tolist())
  ]
  data_df = df_raw.iloc[hdr_idx + 1 :].copy()
  data_df.columns = headers
  data_df = data_df.dropna(how="all")

  valid_col_indices = [
      i
      for i, h in enumerate(headers)
      if not h.startswith("Col_") or data_df.iloc[:, i].notna().any()
  ]
  if len(valid_col_indices) < 5:
    return 0

  trimmed_cols = [headers[i] for i in valid_col_indices]
  work_df = data_df.iloc[:, valid_col_indices].copy()
  work_df.columns = trimmed_cols
  lower_cols = [c.lower() for c in trimmed_cols]

  subj_list = active_cls.setdefault("subjects", [])
  for def_col in DEFAULT_OVERALL_BREAKDOWN_COLS:
    norm_def = normalize_subject_name(def_col)
    if norm_def and norm_def.lower() not in {
        str(x).strip().lower() for x in subj_list
    }:
      subj_list.append(norm_def)

  clean_forced = (
      normalize_subject_name(forced_subject_name) if forced_subject_name else ""
  )
  if clean_forced and clean_forced.lower() not in {
      str(x).strip().lower() for x in subj_list
  }:
    subj_list.append(clean_forced)

  overall_total_col = trimmed_cols[-1]
  pr_col = trimmed_cols[-2]
  th_col = trimmed_cols[-3]
  tut_col = trimmed_cols[-4]
  reserved_pos = {
      len(trimmed_cols) - 1,
      len(trimmed_cols) - 2,
      len(trimmed_cols) - 3,
      len(trimmed_cols) - 4,
  }

  subject_cols = []
  for pos, col_name in enumerate(trimmed_cols):
    if pos in reserved_pos or lower_cols[pos] in META_HEADER_TOKENS:
      continue
    clean_s = normalize_subject_name(col_name)
    if clean_s:
      subject_cols.append((col_name, clean_s))
      if clean_s.lower() not in {str(x).strip().lower() for x in subj_list}:
        subj_list.append(clean_s)

  cur_students = active_cls.setdefault("students", [])
  by_roll = {
      str(s.get("roll_no", "")).strip().lower(): s for s in cur_students
  }
  by_name = {
      str(s.get("name", "")).strip().lower(): s
      for s in cur_students
      if str(s.get("name", "")).strip()
  }

  updated_students = 0
  for idx, row in work_df.iterrows():
    roll_val = ""
    for rk in ("roll no", "roll_no", "roll"):
      if rk in lower_cols:
        v = row.iloc[lower_cols.index(rk)]
        if pd.notna(v) and str(v).strip():
          roll_val = str(v).strip()
          break

    name_val = ""
    for nk in ("name", "student name", "student_name"):
      if nk in lower_cols:
        v = row.iloc[lower_cols.index(nk)]
        if pd.notna(v) and str(v).strip():
          name_val = str(v).strip()
          break

    if not roll_val and not name_val:
      continue

    target = (by_roll.get(roll_val.lower()) if roll_val else None) or (
        by_name.get(name_val.lower()) if name_val else None
    )
    if target is None:
      fallback_roll = roll_val or str(idx + 101)
      target = {
          "roll_no": fallback_roll,
          "name": name_val or f"Student {fallback_roll}",
          "email": "",
          "parent_email": "",
          "phone": "",
          "present_units": 0.0,
          "total_units": 0.0,
          "attendance_pct": 0.0,
          "has_attendance": False,
          "subjects": {},
      }
      cur_students.append(target)
      by_roll[fallback_roll.lower()] = target
      if name_val:
        by_name[name_val.lower()] = target

    s_map = target.setdefault("subjects", {})

    # 1) Default 3 overall breakdown entries in Subject slot
    for src_col, label_name in [
        (tut_col, "Overall TUT Att."),
        (th_col, "Overall TH Att."),
        (pr_col, "Overall PR Att."),
    ]:
      parsed = parse_attendance_cell_value(row.get(src_col))
      if parsed["has_value"] and parsed["total"] > 0:
        s_map[label_name] = {
            "present_units": parsed["present"],
            "total_units": parsed["total"],
            "attendance_pct": parsed["pct"],
            "has_attendance": True,
        }

    # 2) All remaining subject columns in Subject slot
    for raw_sc, clean_sc in subject_cols:
      parsed = parse_attendance_cell_value(row.get(raw_sc))
      if parsed["has_value"] and parsed["total"] > 0:
        s_map[clean_sc] = {
            "present_units": parsed["present"],
            "total_units": parsed["total"],
            "attendance_pct": parsed["pct"],
            "has_attendance": True,
        }

    # 3) Last column -> Overall Total for Slot 01 (Send Attendance Alert)
    tot_parsed = parse_attendance_cell_value(row.get(overall_total_col))
    if tot_parsed["has_value"] and tot_parsed["total"] > 0:
      target["present_units"] = tot_parsed["present"]
      target["total_units"] = tot_parsed["total"]
      target["attendance_pct"] = tot_parsed["pct"]
      target["has_attendance"] = True
      if clean_forced:
        s_map[clean_forced] = {
            "present_units": tot_parsed["present"],
            "total_units": tot_parsed["total"],
            "attendance_pct": tot_parsed["pct"],
            "has_attendance": True,
        }
      updated_students += 1

  return updated_students


def process_uploaded_attendance_files(
    active_cls: dict,
    file_objects: list,
    forced_subject_name: str | None = None,
) -> tuple[int, int, list[str]]:
  files_processed = 0
  total_updated = 0
  errors: list[str] = []

  for f_obj in file_objects:
    if f_obj is None:
      continue
    try:
      fname = (getattr(f_obj, "name", "") or "").lower()
      if fname.endswith(".xlsx"):
        xl = pd.ExcelFile(f_obj)
        dfs = [
            pd.read_excel(f_obj, sheet_name=sh, header=None)
            for sh in xl.sheet_names
        ]
      else:
        dfs = [pd.read_csv(f_obj, header=None)]

      sheet_updated = 0
      for df in dfs:
        sheet_updated += import_teacher_attendance_dataframe(
            active_cls, df, forced_subject_name=forced_subject_name
        )

      if sheet_updated > 0:
        files_processed += 1
        total_updated += sheet_updated
      else:
        errors.append(
            f"Could not parse attendance rows in '{getattr(f_obj, 'name', 'file')}'. Ensure Roll No/Name, subjects, 3 overall breakdown columns (TUT/TH/PR), and final Overall Attendance column are present."
        )
    except Exception as exc:
      errors.append(f"Error reading '{getattr(f_obj, 'name', 'file')}': {exc}")

  return files_processed, total_updated, errors


def render_ring_attendance_card_html(
    title_top: str,
    pct: float,
    present_val: float,
    total_val: float,
    badge_label: str,
    threshold: int = 75,
) -> str:
  radius = 30
  circumference = 2 * math.pi * radius
  clamped_pct = max(0.0, min(100.0, float(pct)))
  dash_offset = circumference * (1.0 - clamped_pct / 100.0)
  ring_color = "#059669" if clamped_pct >= threshold else "#2563eb"
  if total_val <= 0 and clamped_pct == 0:
    ring_color = "#cbd5e1"
  frac_text = (
      f"{int(present_val) if float(present_val).is_integer() else present_val}"
      f" / {int(total_val) if float(total_val).is_integer() else total_val}"
      if total_val > 0
      else "/ 0"
  )
  return f"""
    <div class="ring-att-card">
        <div class="ring-att-top">{title_top}</div>
        <div class="ring-att-body">
            <svg class="ring-svg" viewBox="0 0 76 76">
                <circle cx="38" cy="38" r="{radius}" fill="none" stroke="#e2e8f0" stroke-width="6" />
                <circle class="ring-progress" cx="38" cy="38" r="{radius}" fill="none"
                        stroke="{ring_color}" stroke-width="6" stroke-linecap="round"
                        stroke-dasharray="{circumference:.2f}"
                        stroke-dashoffset="{dash_offset:.2f}"
                        transform="rotate(-90 38 38)" />
            </svg>
            <div class="ring-pct-center" style="color: {ring_color};">{clamped_pct:.1f}%</div>
            <div class="ring-att-pill">{badge_label}</div>
        </div>
        <div class="ring-att-frac">{frac_text}</div>
    </div>
    """


def execute_reminder_dispatch(
    rem_item: dict, trigger_reason: str = "Scheduled Date & Time Reached"
) -> tuple[int, int, bool, list[str]]:
  sender_email = str(st.session_state.get("teacher_email", "")).strip()
  app_password = normalize_app_password(
      st.session_state.get("teacher_app_password", "")
  )
  if not sender_email or not app_password:
    return (
        0,
        0,
        False,
        [
            "Missing Teacher Gmail or saved 16-character Gmail App Password."
            " Open the App Password Manager above to configure it."
        ],
    )

  classes_map: dict[str, dict] = st.session_state.get("classes", {})
  scope_mode = str(rem_item.get("scope_mode", "Specific Class(es)")).strip()
  if scope_mode == "Total Classes (All Classes)":
    target_cids = list(classes_map.keys())
  else:
    target_cids = [
        cid for cid in (rem_item.get("class_ids") or []) if cid in classes_map
    ]

  title_txt = str(rem_item.get("title", "Class Reminder")).strip()
  rem_date_str = str(rem_item.get("reminder_date", str(ist_today()))).strip()
  rem_time_str = str(rem_item.get("reminder_time", "09:00")).strip()
  stud_subj_tpl = str(
      rem_item.get(
          "student_subject",
          "Reminder: {title} ({reminder_date} {reminder_time} IST)",
      )
  )
  stud_body_tpl = str(
      rem_item.get(
          "student_body",
          "Dear {name},\n\nThis is a reminder for {class_name} regarding"
          " {title} scheduled on {reminder_date} at {reminder_time}"
          " IST.\n\nRegards,\nClass Teacher",
      )
  )
  teacher_subj_tpl = str(
      rem_item.get(
          "teacher_subject",
          "Teacher Reminder Alert: {title} ({reminder_date} {reminder_time}"
          " IST)",
      )
  )
  teacher_body_tpl = str(
      rem_item.get(
          "teacher_body",
          "Hello Teacher,\n\nYour scheduled reminder '{title}' for"
          " {classes_summary} is due now ({reminder_date} {reminder_time}"
          " IST).\nReminder emails have been dispatched to {student_count}"
          " student(s).\n\nRegards,\nAttendFlow Studio",
      )
  )

  target_class_names = [classes_map[cid]["name"] for cid in target_cids]
  classes_summary = (
      "Total Classes (" + ", ".join(target_class_names) + ")"
      if scope_mode == "Total Classes (All Classes)"
      else ", ".join(target_class_names)
  ) or "Selected Classes"

  sent_ok = 0
  sent_fail = 0
  teacher_notified = False
  errors: list[str] = []
  per_class_stats: dict[str, dict] = {}
  total_valid_students = 0

  for cid in target_cids:
    c_obj = classes_map[cid]
    for st_item in c_obj.get("students") or []:
      if isinstance(st_item, dict) and is_valid_email(
          st_item.get("email", "")
      ):
        total_valid_students += 1

  def _fill_rem(tpl: str, mapping: dict[str, str]) -> str:
    txt = str(tpl)
    for k, v in mapping.items():
      txt = txt.replace(f"{{{k}}}", v)
    return txt

  try:
    with smtplib.SMTP("smtp.gmail.com", 587, timeout=25) as smtp:
      smtp.starttls()
      smtp.login(sender_email, app_password)

      today_ist_str = str(ist_today())
      t_mapping = {
          "title": title_txt,
          "reminder_date": rem_date_str,
          "reminder_time": rem_time_str,
          "date": today_ist_str,
          "classes_summary": classes_summary,
          "student_count": str(total_valid_students),
      }
      try:
        msg_t = EmailMessage()
        msg_t["Subject"] = _fill_rem(teacher_subj_tpl, t_mapping)
        msg_t["From"] = sender_email
        msg_t["To"] = sender_email
        msg_t.set_content(_fill_rem(teacher_body_tpl, t_mapping))
        smtp.send_message(msg_t)
        teacher_notified = True
      except Exception as t_exc:
        errors.append(f"Teacher notification email failed: {t_exc}")

      for cid in target_cids:
        c_obj = classes_map[cid]
        cname = str(c_obj.get("name", "Class")).strip()
        bucket = per_class_stats.setdefault(
            cname,
            {
                "threshold": c_obj.get("threshold", 75),
                "ok": 0,
                "fail": 0,
                "names": [],
            },
        )
        for idx, st_item in enumerate(c_obj.get("students") or []):
          if not isinstance(st_item, dict):
            continue
          s_name = str(st_item.get("name", "Student")).strip()
          s_roll = str(st_item.get("roll_no", idx + 101)).strip()
          s_email = str(st_item.get("email") or "").strip()

          if not is_valid_email(s_email):
            sent_fail += 1
            bucket["fail"] += 1
            errors.append(
                f"[{cname}] {s_name} (Roll {s_roll}): missing or invalid"
                " Student Email"
            )
            continue

          s_mapping = {
              "name": s_name,
              "class_name": cname,
              "roll_no": s_roll,
              "title": title_txt,
              "reminder_date": rem_date_str,
              "reminder_time": rem_time_str,
              "date": today_ist_str,
          }
          try:
            msg_s = EmailMessage()
            msg_s["Subject"] = _fill_rem(stud_subj_tpl, s_mapping)
            msg_s["From"] = sender_email
            msg_s["To"] = s_email
            msg_s.set_content(_fill_rem(stud_body_tpl, s_mapping))
            smtp.send_message(msg_s)
            sent_ok += 1
            bucket["ok"] += 1
            bucket["names"].append(f"{s_name} ({s_email})")
          except Exception as s_exc:
            sent_fail += 1
            bucket["fail"] += 1
            errors.append(f"[{cname}] {s_name} ({s_email}): {s_exc}")

    today_str = str(ist_today())
    ts_str = ist_now().strftime("%Y-%m-%d %H:%M IST")
    teacher_note = (
        " + Teacher Notified"
        if teacher_notified
        else " (Teacher Notify Failed)"
    )
    if not per_class_stats:
      st.session_state.dispatch_history.insert(
          0,
          {
              "timestamp": ts_str,
              "mail_type": "Scheduled Reminder",
              "class_name": classes_summary,
              "date": today_str,
              "trigger": f"{trigger_reason}: {title_txt}{teacher_note}",
              "cutoff": "N/A",
              "sent": int(sent_ok),
              "failed": int(sent_fail),
              "recipients": f"Teacher ({sender_email})"
              if teacher_notified
              else "None",
          },
      )
    else:
      for cname, b_info in per_class_stats.items():
        recip_preview = ", ".join(b_info["names"][:5])
        if len(b_info["names"]) > 5:
          recip_preview += f" (+{len(b_info['names']) - 5} more)"
        st.session_state.dispatch_history.insert(
            0,
            {
                "timestamp": ts_str,
                "mail_type": "Scheduled Reminder",
                "class_name": cname,
                "date": today_str,
                "trigger": f"{trigger_reason}: {title_txt}{teacher_note}",
                "cutoff": f"{b_info['threshold']}%",
                "sent": int(b_info["ok"]),
                "failed": int(b_info["fail"]),
                "recipients": recip_preview if recip_preview else "None",
            },
        )
  except Exception as smtp_exc:
    return 0, 0, False, [f"Gmail SMTP error: {smtp_exc}"]

  return sent_ok, sent_fail, teacher_notified, errors


def process_due_scheduled_reminders() -> list[str]:
  if not st.session_state.get("logged_in"):
    return []
  sender_email = str(st.session_state.get("teacher_email", "")).strip()
  app_password = normalize_app_password(
      st.session_state.get("teacher_app_password", "")
  )
  if not sender_email or not app_password:
    return []

  reminders = st.session_state.get("scheduled_reminders", [])
  if not isinstance(reminders, list) or not reminders:
    return []

  now_ist = ist_now()
  notifications: list[str] = []
  any_changed = False

  for rem in reminders:
    if not isinstance(rem, dict):
      continue
    if str(rem.get("status", "Scheduled")) != "Scheduled":
      continue
    rem_date = str(rem.get("reminder_date", "")).strip()
    rem_time = str(rem.get("reminder_time", "09:00")).strip()
    target_dt = parse_reminder_datetime_ist(rem_date, rem_time)
    if target_dt is not None and target_dt <= now_ist:
      ok, fail, t_ok, errs = execute_reminder_dispatch(
          rem, trigger_reason=f"Due Time ({rem_date} {rem_time} IST)"
      )
      rem["status"] = "Sent"
      rem["sent_at"] = ist_now().strftime("%Y-%m-%d %H:%M IST")
      rem["last_result"] = (
          f"Teacher Notified: {'Yes' if t_ok else 'No'} | Students Sent:"
          f" {ok}, Failed: {fail}"
      )
      any_changed = True
      t_msg = (
          f"Teacher notified ({sender_email})"
          if t_ok
          else "Teacher email failed"
      )
      notifications.append(
          f"Due Reminder '{rem.get('title', 'Reminder')}' ({rem_date}"
          f" {rem_time} IST) triggered: {t_msg} • Sent {ok} student reminder"
          f" email(s) ({fail} failed)."
      )
      for e in errs[:3]:
        notifications.append(f"Warning: {e}")

  if any_changed:
    save_persistent_data()
  return notifications


def load_spreadsheet_dataframe(file_obj, sheet_name=None) -> pd.DataFrame:
  filename = (getattr(file_obj, "name", "") or "").lower()
  if filename.endswith(".xlsx"):
    df = pd.read_excel(file_obj, sheet_name=sheet_name)
  else:
    df = pd.read_csv(file_obj)
  df.columns = [str(col).strip().lower() for col in df.columns]
  return df


def add_subject_to_class(
    class_obj: dict, raw_subject_name: str
) -> tuple[bool, str]:
  clean_subj = normalize_subject_name(raw_subject_name)
  if not clean_subj:
    return False, "Enter a subject name first."
  subjects = class_obj.setdefault("subjects", [])
  existing_match = next(
      (s for s in subjects if str(s).strip().lower() == clean_subj.lower()),
      None,
  )
  if existing_match:
    return (
        False,
        f"Subject '{existing_match}' already exists in {class_obj['name']}.",
    )
  subjects.append(clean_subj)
  return True, f"Added subject '{clean_subj}' to {class_obj['name']}."


def delete_subject_from_class(
    class_obj: dict, subject_name: str
) -> tuple[bool, str]:
  clean_subj = normalize_subject_name(subject_name)
  subjects = class_obj.setdefault("subjects", [])
  kept = [s for s in subjects if str(s).strip().lower() != clean_subj.lower()]
  if len(kept) == len(subjects):
    return False, f"Subject '{clean_subj}' not found in {class_obj['name']}."
  class_obj["subjects"] = kept
  for st_obj in class_obj.get("students") or []:
    if isinstance(st_obj, dict) and isinstance(st_obj.get("subjects"), dict):
      keys_to_drop = [
          k
          for k in st_obj["subjects"].keys()
          if normalize_subject_name(k).lower() == clean_subj.lower()
      ]
      for kd in keys_to_drop:
        del st_obj["subjects"][kd]
  return True, f"Deleted subject '{clean_subj}' from {class_obj['name']}."


def compute_subject_summary(
    students: list, subject_name: str, threshold: int
) -> pd.DataFrame:
  cutoff = int(threshold)
  clean_subj = normalize_subject_name(subject_name)
  rows = []
  for idx, s in enumerate(students):
    if not isinstance(s, dict):
      continue
    roll = str(s.get("roll_no", idx + 101)).strip()
    name = str(s.get("name", "Student")).strip()
    email = str(s.get("email", "")).strip()
    parent_email = str(s.get("parent_email", "")).strip()
    phone = str(s.get("phone", "") or "").strip()

    s_map = s.get("subjects") if isinstance(s.get("subjects"), dict) else {}
    matched_entry = None
    for k, v in s_map.items():
      if normalize_subject_name(k).lower() == clean_subj.lower() and isinstance(
          v, dict
      ):
        matched_entry = v
        break

    has_att = (
        bool(matched_entry.get("has_attendance", False))
        if matched_entry
        else False
    )
    pres_u = (
        float(matched_entry.get("present_units", 0.0) or 0.0)
        if matched_entry
        else 0.0
    )
    tot_u = (
        float(matched_entry.get("total_units", 0.0) or 0.0)
        if matched_entry
        else 0.0
    )
    pct = (
        round(float(matched_entry.get("attendance_pct", 0.0) or 0.0), 1)
        if has_att
        else 0.0
    )
    shortfall = round(max(0.0, float(cutoff) - pct), 1) if has_att else 0.0
    is_defaulter = has_att and (pct < cutoff)
    recovery_cls = (
        estimate_recovery_classes(pres_u, tot_u, cutoff) if is_defaulter else 0
    )

    if not has_att:
      status = "Pending Upload"
    elif is_defaulter:
      status = "Defaulter"
    elif pct < cutoff + 5.0:
      status = "Borderline"
    else:
      status = "Safe"

    rows.append({
        "roll_no": roll,
        "name": name,
        "email": email,
        "parent_email": parent_email,
        "phone": phone,
        "present_units": round(pres_u, 1),
        "total_units": round(tot_u, 1),
        "attendance": pct,
        "shortfall": shortfall,
        "recovery_classes": recovery_cls,
        "has_attendance": has_att,
        "status": status,
    })

  return pd.DataFrame(rows)


def estimate_recovery_classes(
    present_u: float, total_u: float, threshold_pct: int
) -> int:
  target_ratio = float(threshold_pct) / 100.0
  if target_ratio >= 1.0 or total_u <= 0:
    return 0
  if (present_u / total_u) >= target_ratio:
    return 0
  denom = 1.0 - target_ratio
  if denom <= 0:
    return 0
  needed = (target_ratio * total_u - present_u) / denom
  return max(1, int(math.ceil(needed)))


def init_state() -> None:
  if "logged_in" not in st.session_state:
    st.session_state.logged_in = False
  if "auth_tab" not in st.session_state:
    st.session_state.auth_tab = "Sign In"
  if "portal_lookup_email" not in st.session_state:
    st.session_state.portal_lookup_email = ""
  if "portal_role" not in st.session_state:
    st.session_state.portal_role = "parent"
  if "portal_active" not in st.session_state:
    st.session_state.portal_active = False
  if "current_view" not in st.session_state:
    st.session_state.current_view = "hub"
  if "teacher_accounts" not in st.session_state:
    st.session_state.teacher_accounts = {}
  if "teacher_email" not in st.session_state:
    st.session_state.teacher_email = ""
  if "teacher_app_password" not in st.session_state:
    st.session_state.teacher_app_password = ""
  if "twilio_account_sid" not in st.session_state:
    st.session_state.twilio_account_sid = ""
  if "twilio_auth_token" not in st.session_state:
    st.session_state.twilio_auth_token = ""
  if "twilio_sms_from" not in st.session_state:
    st.session_state.twilio_sms_from = ""
  if "twilio_whatsapp_from" not in st.session_state:
    st.session_state.twilio_whatsapp_from = ""
  if "enable_extra_sms" not in st.session_state:
    st.session_state.enable_extra_sms = False
  if "enable_extra_whatsapp" not in st.session_state:
    st.session_state.enable_extra_whatsapp = False
  if "loaded_email_key" not in st.session_state:
    st.session_state.loaded_email_key = ""
  if "classes" not in st.session_state:
    st.session_state.classes = make_default_classes()
  if "active_class_id" not in st.session_state:
    st.session_state.active_class_id = "class_1"
  if "slot7_selected_subject" not in st.session_state:
    st.session_state.slot7_selected_subject = "Overall TUT Att."
  if "slot7_include_parent_alert" not in st.session_state:
    st.session_state.slot7_include_parent_alert = True
  if "auto_send_on_upload" not in st.session_state:
    st.session_state.auto_send_on_upload = True
  if "alert_include_student" not in st.session_state:
    st.session_state.alert_include_student = True
  if "include_parent_in_personal" not in st.session_state:
    st.session_state.include_parent_in_personal = True
  if "student_subject_template" not in st.session_state:
    st.session_state.student_subject_template = DEFAULT_STUDENT_ALERT_SUBJECT
  if "student_body_template" not in st.session_state:
    st.session_state.student_body_template = DEFAULT_STUDENT_ALERT_BODY
  if "subject_template" not in st.session_state:
    st.session_state.subject_template = DEFAULT_PARENT_ALERT_SUBJECT
  if "body_template" not in st.session_state:
    st.session_state.body_template = DEFAULT_PARENT_ALERT_BODY
  if "subject_student_subject_template" not in st.session_state:
    st.session_state.subject_student_subject_template = (
        DEFAULT_SUBJECT_STUDENT_ALERT_SUBJECT
    )
  if "subject_student_body_template" not in st.session_state:
    st.session_state.subject_student_body_template = (
        DEFAULT_SUBJECT_STUDENT_ALERT_BODY
    )
  if "subject_parent_subject_template" not in st.session_state:
    st.session_state.subject_parent_subject_template = (
        DEFAULT_SUBJECT_PARENT_ALERT_SUBJECT
    )
  if "subject_parent_body_template" not in st.session_state:
    st.session_state.subject_parent_body_template = (
        DEFAULT_SUBJECT_PARENT_ALERT_BODY
    )
  if "scheduled_reminders" not in st.session_state:
    st.session_state.scheduled_reminders = []
  if "dispatch_history" not in st.session_state:
    st.session_state.dispatch_history = []
  if "last_banner_msg" not in st.session_state:
    st.session_state.last_banner_msg = None
  if "db_status_msg" not in st.session_state:
    st.session_state.db_status_msg = ""


def ensure_email_loaded(email_key: str, force_reload: bool = False) -> dict:
  clean_email = str(email_key or "").strip().lower()
  if not clean_email:
    return {}
  if (
      not force_reload
      and st.session_state.get("loaded_email_key") == clean_email
  ):
    acct = st.session_state.teacher_accounts.get(clean_email, {})
    return (
        {
            "password": acct.get("password"),
            "encrypted_app_password": acct.get("encrypted_app_password", ""),
            "encrypted_twilio_auth_token": acct.get(
                "encrypted_twilio_auth_token", ""
            ),
        }
        if isinstance(acct, dict)
        else {}
    )
  rec = load_teacher_workspace(clean_email)
  if rec:
    apply_workspace_to_session(clean_email, rec)
  else:
    st.session_state.classes = make_default_classes()
    st.session_state.active_class_id = "class_1"
    st.session_state.scheduled_reminders = []
    st.session_state.dispatch_history = []
  st.session_state.loaded_email_key = clean_email
  return rec if isinstance(rec, dict) else {}


def logout_teacher_session() -> None:
  st.session_state.logged_in = False
  st.session_state.portal_active = False
  st.session_state.auth_tab = "Sign In"
  st.session_state.loaded_email_key = ""


def compute_student_summary(students: list, threshold: int) -> pd.DataFrame:
  cutoff = int(threshold)
  rows = []
  for idx, s in enumerate(students):
    if not isinstance(s, dict):
      continue
    roll = str(s.get("roll_no", idx + 101)).strip()
    name = str(s.get("name", "Student")).strip()
    email = str(s.get("email", "")).strip()
    parent_email = str(s.get("parent_email", "")).strip()
    phone = str(s.get("phone", "") or "").strip()
    has_pct = bool(s.get("has_attendance", False))
    pres_u = float(s.get("present_units", 0.0) or 0.0)
    tot_u = float(s.get("total_units", 0.0) or 0.0)
    pct = (
        round(float(s.get("attendance_pct", 0.0) or 0.0), 1)
        if has_pct
        else 0.0
    )
    shortfall = round(max(0.0, float(cutoff) - pct), 1) if has_pct else 0.0
    is_defaulter = has_pct and (pct < cutoff)
    recovery_cls = (
        estimate_recovery_classes(pres_u, tot_u, cutoff) if is_defaulter else 0
    )

    if not has_pct:
      status = "Pending Upload"
    elif is_defaulter:
      status = "Defaulter"
    elif pct < cutoff + 5.0:
      status = "Borderline"
    else:
      status = "Safe"

    rows.append({
        "roll_no": roll,
        "name": name,
        "email": email,
        "parent_email": parent_email,
        "phone": phone,
        "present_units": round(pres_u, 1),
        "total_units": round(tot_u, 1),
        "attendance": pct,
        "shortfall": shortfall,
        "recovery_classes": recovery_cls,
        "has_attendance": has_pct,
        "status": status,
    })

  return pd.DataFrame(rows)


def _send_extra_channels_for_student(
    s_name: str,
    s_phone: str,
    s_att: float,
    threshold: int,
    class_name: str,
    roll_no: str,
    custom_body: str | None = None,
) -> list[str]:
  notes: list[str] = []
  use_sms = bool(st.session_state.get("enable_extra_sms", False))
  use_wa = bool(st.session_state.get("enable_extra_whatsapp", False))
  if not (use_sms or use_wa) or not s_phone:
    return notes

  msg_txt = custom_body or (
      f"Attendance Alert ({class_name}): {s_name} (Roll {roll_no}) has"
      f" {s_att:.1f}% attendance, below the {threshold}% limit as of"
      f" {ist_today()}."
  )
  if use_sms:
    ok_s, info_s = send_twilio_sms(s_phone, msg_txt)
    notes.append(
        f"{s_name} [SMS]: {info_s}"
        if not ok_s
        else f"{s_name} [SMS {s_phone}]"
    )
  if use_wa:
    ok_w, info_w = send_twilio_whatsapp(s_phone, msg_txt)
    notes.append(
        f"{s_name} [WhatsApp]: {info_w}"
        if not ok_w
        else f"{s_name} [WhatsApp {s_phone}]"
    )
  return notes


def dispatch_defaulter_emails(
    defaulters_df: pd.DataFrame, trigger_label: str, class_obj: dict
) -> tuple[int, int, list[str]]:
  sent_ok = 0
  sent_fail = 0
  sent_names = []
  errors: list[str] = []
  threshold = int(class_obj.get("threshold", 75))
  class_name = str(class_obj.get("name", "Class"))
  today_str = str(ist_today())

  sender_email = str(st.session_state.get("teacher_email", "")).strip()
  app_password = normalize_app_password(
      st.session_state.get("teacher_app_password", "")
  )
  include_student_alert = bool(
      st.session_state.get("alert_include_student", True)
  )

  if not sender_email or not app_password:
    return (
        0,
        len(defaulters_df),
        [
            "Missing Teacher Gmail or saved 16-character Gmail App Password."
            " Open the App Password Manager above to update it."
        ],
    )

  try:
    with smtplib.SMTP("smtp.gmail.com", 587, timeout=25) as smtp:
      smtp.starttls()
      smtp.login(sender_email, app_password)

      for _, student in defaulters_df.iterrows():
        s_name = str(student.get("name", "Student")).strip()
        s_roll = str(student.get("roll_no", "")).strip()
        s_email = str(student.get("email") or "").strip()
        p_email = str(student.get("parent_email") or "").strip()
        s_phone = str(student.get("phone") or "").strip()
        s_att = float(student.get("attendance", 0.0))

        if is_valid_email(p_email):
          try:
            p_subj = render_message_text(
                st.session_state.subject_template,
                s_name,
                s_att,
                threshold,
                class_name,
                s_roll,
            )
            p_body = render_message_text(
                st.session_state.body_template,
                s_name,
                s_att,
                threshold,
                class_name,
                s_roll,
            )
            msg_p = EmailMessage()
            msg_p["Subject"] = p_subj
            msg_p["From"] = sender_email
            msg_p["To"] = p_email
            msg_p.set_content(p_body)
            smtp.send_message(msg_p)
            sent_ok += 1
            sent_names.append(f"{s_name} [Parent: {p_email}, {s_att}%]")
          except Exception as exc:
            sent_fail += 1
            errors.append(f"{s_name} [Parent {p_email}]: {exc}")
        else:
          sent_fail += 1
          errors.append(
              f"{s_name} (Roll {s_roll}): missing or invalid Parent Email"
          )

        if include_student_alert:
          if is_valid_email(s_email):
            try:
              s_subj = render_message_text(
                  st.session_state.student_subject_template,
                  s_name,
                  s_att,
                  threshold,
                  class_name,
                  s_roll,
              )
              s_body = render_message_text(
                  st.session_state.student_body_template,
                  s_name,
                  s_att,
                  threshold,
                  class_name,
                  s_roll,
              )
              msg_s = EmailMessage()
              msg_s["Subject"] = s_subj
              msg_s["From"] = sender_email
              msg_s["To"] = s_email
              msg_s.set_content(s_body)
              smtp.send_message(msg_s)
              sent_ok += 1
              sent_names.append(f"{s_name} [Student: {s_email}, {s_att}%]")
            except Exception as exc:
              sent_fail += 1
              errors.append(f"{s_name} [Student {s_email}]: {exc}")
          else:
            sent_fail += 1
            errors.append(
                f"{s_name} (Roll {s_roll}): missing or invalid Student Email"
            )

        for extra_note in _send_extra_channels_for_student(
            s_name, s_phone, s_att, threshold, class_name, s_roll
        ):
          if (
              "failed" in extra_note.lower()
              or "invalid" in extra_note.lower()
              or "missing" in extra_note.lower()
              or "not installed" in extra_note.lower()
          ):
            sent_fail += 1
            errors.append(extra_note)
          else:
            sent_ok += 1
            sent_names.append(extra_note)
  except Exception as smtp_exc:
    return 0, len(defaulters_df), [f"Gmail SMTP error: {smtp_exc}"]

  mode_tag = (
      "Separate Student & Parent"
      if include_student_alert
      else "Parent Only"
  )
  err_note = f" | Errors: {'; '.join(errors[:2])}" if errors else ""
  st.session_state.dispatch_history.insert(
      0,
      {
          "timestamp": ist_now().strftime("%Y-%m-%d %H:%M IST"),
          "mail_type": "Attendance Alert",
          "class_name": class_name,
          "date": today_str,
          "trigger": f"{trigger_label} [{mode_tag}]{err_note}",
          "cutoff": f"{threshold}%",
          "sent": int(sent_ok),
          "failed": int(sent_fail),
          "recipients": ", ".join(sent_names) if sent_names else "None",
      },
  )
  save_persistent_data()
  return sent_ok, sent_fail, errors


def dispatch_subject_defaulter_emails(
    defaulters_df: pd.DataFrame,
    subject_name: str,
    class_obj: dict,
    include_parent: bool,
    student_subj_tpl: str,
    student_body_tpl: str,
    parent_subj_tpl: str,
    parent_body_tpl: str,
) -> tuple[int, int, list[str]]:
  sent_ok = 0
  sent_fail = 0
  sent_names = []
  errors: list[str] = []
  threshold = int(class_obj.get("threshold", 75))
  class_name = str(class_obj.get("name", "Class"))
  clean_subj = normalize_subject_name(subject_name)
  today_str = str(ist_today())

  sender_email = str(st.session_state.get("teacher_email", "")).strip()
  app_password = normalize_app_password(
      st.session_state.get("teacher_app_password", "")
  )

  if not sender_email or not app_password:
    return (
        0,
        len(defaulters_df),
        [
            "Missing Teacher Gmail or saved 16-character Gmail App Password."
            " Open the App Password Manager above to update it."
        ],
    )

  try:
    with smtplib.SMTP("smtp.gmail.com", 587, timeout=25) as smtp:
      smtp.starttls()
      smtp.login(sender_email, app_password)

      for _, student in defaulters_df.iterrows():
        s_name = str(student.get("name", "Student")).strip()
        s_roll = str(student.get("roll_no", "")).strip()
        s_email = str(student.get("email") or "").strip()
        p_email = str(student.get("parent_email") or "").strip()
        s_att = float(student.get("attendance", 0.0))

        if is_valid_email(s_email):
          try:
            s_subj = render_message_text(
                student_subj_tpl,
                s_name,
                s_att,
                threshold,
                class_name,
                s_roll,
                subject_name=clean_subj,
            )
            s_body = render_message_text(
                student_body_tpl,
                s_name,
                s_att,
                threshold,
                class_name,
                s_roll,
                subject_name=clean_subj,
            )
            msg_s = EmailMessage()
            msg_s["Subject"] = s_subj
            msg_s["From"] = sender_email
            msg_s["To"] = s_email
            msg_s.set_content(s_body)
            smtp.send_message(msg_s)
            sent_ok += 1
            sent_names.append(
                f"{s_name} [Student: {s_email}, {clean_subj} {s_att}%]"
            )
          except Exception as exc:
            sent_fail += 1
            errors.append(f"{s_name} [Student {s_email}]: {exc}")
        else:
          sent_fail += 1
          errors.append(
              f"{s_name} (Roll {s_roll}): missing or invalid Student Email"
          )

        if include_parent:
          if is_valid_email(p_email):
            try:
              p_subj = render_message_text(
                  parent_subj_tpl,
                  s_name,
                  s_att,
                  threshold,
                  class_name,
                  s_roll,
                  subject_name=clean_subj,
              )
              p_body = render_message_text(
                  parent_body_tpl,
                  s_name,
                  s_att,
                  threshold,
                  class_name,
                  s_roll,
                  subject_name=clean_subj,
              )
              msg_p = EmailMessage()
              msg_p["Subject"] = p_subj
              msg_p["From"] = sender_email
              msg_p["To"] = p_email
              msg_p.set_content(p_body)
              smtp.send_message(msg_p)
              sent_ok += 1
              sent_names.append(
                  f"{s_name} [Parent: {p_email}, {clean_subj} {s_att}%]"
              )
            except Exception as exc:
              sent_fail += 1
              errors.append(f"{s_name} [Parent {p_email}]: {exc}")
          else:
            sent_fail += 1
            errors.append(
                f"{s_name} (Roll {s_roll}): missing or invalid Parent Email"
            )
  except Exception as smtp_exc:
    return 0, len(defaulters_df), [f"Gmail SMTP error: {smtp_exc}"]

  mode_tag = "Student + Parent" if include_parent else "Student Only"
  err_note = f" | Errors: {'; '.join(errors[:2])}" if errors else ""
  st.session_state.dispatch_history.insert(
      0,
      {
          "timestamp": ist_now().strftime("%Y-%m-%d %H:%M IST"),
          "mail_type": "Attendance Alert",
          "class_name": class_name,
          "date": today_str,
          "trigger": (
              f"Subject Defaulter Alert ({clean_subj}) [{mode_tag}]{err_note}"
          ),
          "cutoff": f"{threshold}%",
          "sent": int(sent_ok),
          "failed": int(sent_fail),
          "recipients": ", ".join(sent_names) if sent_names else "None",
      },
  )
  save_persistent_data()
  return sent_ok, sent_fail, errors


def send_personal_notification_emails(
    student_subject: str,
    student_body: str,
    parent_subject: str,
    parent_body: str,
    target_pairs: list[tuple[dict, dict]],
    include_parent: bool,
    trigger_label: str,
) -> tuple[int, int, list[str]]:
  sent_ok = 0
  sent_fail = 0
  errors: list[str] = []

  sender_email = str(st.session_state.get("teacher_email", "")).strip()
  app_password = normalize_app_password(
      st.session_state.get("teacher_app_password", "")
  )

  if not sender_email or not app_password:
    return (
        0,
        len(target_pairs),
        [
            "Missing Teacher Gmail or saved 16-character Gmail App Password."
            " Open the App Password Manager above to update it."
        ],
    )

  today_str = str(ist_today())
  per_class_stats: dict[str, dict] = {}

  def _render_personal(tpl: str, rep: dict[str, str]) -> str:
    txt = str(tpl)
    for k, v in rep.items():
      txt = txt.replace(f"{{{k}}}", v)
    return txt

  try:
    with smtplib.SMTP("smtp.gmail.com", 587, timeout=25) as smtp:
      smtp.starttls()
      smtp.login(sender_email, app_password)

      for idx, (class_obj, student) in enumerate(target_pairs):
        if not isinstance(class_obj, dict) or not isinstance(student, dict):
          continue
        class_name = str(class_obj.get("name", "Class")).strip()
        threshold_val = int(class_obj.get("threshold", 75) or 75)
        stat_bucket = per_class_stats.setdefault(
            class_name,
            {
                "threshold": threshold_val,
                "ok": 0,
                "fail": 0,
                "names": [],
            },
        )

        s_name = str(student.get("name", "Student")).strip()
        s_roll = str(student.get("roll_no", idx + 101)).strip()
        s_email = str(student.get("email") or "").strip()
        p_email = str(student.get("parent_email") or "").strip()
        s_phone = str(student.get("phone") or "").strip()
        s_att = float(student.get("attendance_pct", 0.0) or 0.0)

        replacements = {
            "name": s_name,
            "class_name": class_name,
            "roll_no": s_roll,
            "date": today_str,
        }

        if is_valid_email(s_email):
          try:
            msg_s = EmailMessage()
            msg_s["Subject"] = _render_personal(student_subject, replacements)
            msg_s["From"] = sender_email
            msg_s["To"] = s_email
            msg_s.set_content(_render_personal(student_body, replacements))
            smtp.send_message(msg_s)
            sent_ok += 1
            stat_bucket["ok"] += 1
            stat_bucket["names"].append(f"{s_name} [Student: {s_email}]")
          except Exception as exc:
            sent_fail += 1
            stat_bucket["fail"] += 1
            errors.append(
                f"[{class_name}] {s_name} [Student {s_email}]: {exc}"
            )
        else:
          sent_fail += 1
          stat_bucket["fail"] += 1
          errors.append(
              f"[{class_name}] {s_name} (Roll {s_roll}): missing or invalid"
              " Student Email"
          )

        if include_parent:
          if is_valid_email(p_email):
            try:
              msg_p = EmailMessage()
              msg_p["Subject"] = _render_personal(parent_subject, replacements)
              msg_p["From"] = sender_email
              msg_p["To"] = p_email
              msg_p.set_content(_render_personal(parent_body, replacements))
              smtp.send_message(msg_p)
              sent_ok += 1
              stat_bucket["ok"] += 1
              stat_bucket["names"].append(f"{s_name} [Parent: {p_email}]")
            except Exception as exc:
              sent_fail += 1
              stat_bucket["fail"] += 1
              errors.append(
                  f"[{class_name}] {s_name} [Parent {p_email}]: {exc}"
              )
          else:
            sent_fail += 1
            stat_bucket["fail"] += 1
            errors.append(
                f"[{class_name}] {s_name} (Roll {s_roll}): Include Parent"
                " selected, but Parent Email is missing or invalid"
            )

        rendered_extra_body = _render_personal(student_body, replacements)
        for extra_note in _send_extra_channels_for_student(
            s_name,
            s_phone,
            s_att,
            threshold_val,
            class_name,
            s_roll,
            custom_body=rendered_extra_body,
        ):
          if (
              "failed" in extra_note.lower()
              or "invalid" in extra_note.lower()
              or "missing" in extra_note.lower()
              or "not installed" in extra_note.lower()
          ):
            sent_fail += 1
            stat_bucket["fail"] += 1
            errors.append(f"[{class_name}] {extra_note}")
          else:
            sent_ok += 1
            stat_bucket["ok"] += 1
            stat_bucket["names"].append(extra_note)

      ts_str = ist_now().strftime("%Y-%m-%d %H:%M IST")
      parent_tag = " + Parents" if include_parent else ""
      for cname, st_info in per_class_stats.items():
        recip_preview = ", ".join(st_info["names"][:5])
        if len(st_info["names"]) > 5:
          recip_preview += f" (+{len(st_info['names']) - 5} more)"
        st.session_state.dispatch_history.insert(
            0,
            {
                "timestamp": ts_str,
                "mail_type": "Personal Notification",
                "class_name": cname,
                "date": today_str,
                "trigger": (
                    f"{trigger_label}{parent_tag}:"
                    f" {str(student_subject).strip()[:32]}"
                ),
                "cutoff": f"{st_info['threshold']}%",
                "sent": int(st_info["ok"]),
                "failed": int(st_info["fail"]),
                "recipients": recip_preview if recip_preview else "None",
            },
        )
  except Exception as smtp_exc:
    return 0, len(target_pairs), [f"Gmail SMTP error: {smtp_exc}"]

  save_persistent_data()
  return sent_ok, sent_fail, errors


def render_app_password_manager(key_prefix: str) -> None:
  current_pw = normalize_app_password(
      st.session_state.get("teacher_app_password", "")
  )
  masked_label = mask_app_password(current_pw)
  status_pill = (
      "Encrypted & Saved"
      if is_valid_16char_app_password(current_pw)
      else "Action Required"
  )

  with st.expander(
      f"Gmail 16-Character App Password Manager ({masked_label} • {status_pill})",
      expanded=not is_valid_16char_app_password(current_pw),
  ):
    st.caption(
        "Saved automatically after your first sign-in so future logins only"
        " need your **Gmail** and **Portal Password**. Update it anytime"
        " below if needed."
    )
    with st.form(f"change_app_pw_form_{key_prefix}", clear_on_submit=True):
      new_pw_raw = st.text_input(
          "New 16-Character Gmail App Password",
          type="password",
          placeholder="xxxx xxxx xxxx xxxx (16 characters)",
          max_chars=24,
      )
      verify_smtp_chk = st.checkbox(
          "Verify Gmail SMTP connection before saving",
          value=True,
      )
      submitted = st.form_submit_button(
          "Update 16-Character App Password", type="primary"
      )

      if submitted:
        cleaned_new_pw = normalize_app_password(new_pw_raw)
        if not is_valid_16char_app_password(cleaned_new_pw):
          st.error(
              "Please enter a valid **16-character** alphanumeric Gmail App"
              " Password."
          )
          st.stop()

        if verify_smtp_chk:
          try:
            with st.spinner(
                "Verifying new 16-character App Password with Gmail..."
            ):
              verify_gmail_login(st.session_state.teacher_email, cleaned_new_pw)
          except Exception as exc:
            st.error(f"Gmail verification failed: {exc}")
            st.stop()

        st.session_state.teacher_app_password = cleaned_new_pw
        acct_map = st.session_state.teacher_accounts.setdefault(
            st.session_state.teacher_email, {}
        )
        acct_map["encrypted_app_password"] = encrypt_app_password(cleaned_new_pw)
        saved = save_persistent_data()
        if get_database_url() and not saved:
          st.error(
              st.session_state.db_status_msg
              or "Updated in session, but failed to sync to database."
          )
          st.stop()

        st.session_state.last_banner_msg = (
            "16-character Gmail App Password updated and saved securely!"
        )
        st.rerun()


def render_twilio_manager(key_prefix: str) -> None:
  tw_active = has_twilio_configured()
  sid_val = str(st.session_state.get("twilio_account_sid", "") or "").strip()
  status_txt = (
      f"Configured ({sid_val[:6]}...)"
      if sid_val
      else "Optional • Off (Email Only)"
  )
  with st.expander(
      f"Optional Extra Messaging (Twilio SMS / WhatsApp — {status_txt})",
      expanded=False,
  ):
    st.caption(
        "Normal Gmail email works without Twilio. Add Twilio credentials here"
        " only if you want SMS or WhatsApp alongside Email."
    )
    with st.form(f"twilio_cfg_form_{key_prefix}"):
      in_sid = st.text_input(
          "Twilio Account SID",
          value=sid_val,
          placeholder="ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
      )
      in_tok = st.text_input(
          "Twilio Auth Token",
          type="password",
          placeholder="Enter new or keep existing Auth Token",
      )
      in_sms = st.text_input(
          "Twilio SMS From Number",
          value=str(st.session_state.get("twilio_sms_from", "") or ""),
          placeholder="+1234567890",
      )
      in_wa = st.text_input(
          "Twilio WhatsApp From Number",
          value=str(st.session_state.get("twilio_whatsapp_from", "") or ""),
          placeholder="whatsapp:+14155238886",
      )
      if st.form_submit_button("Save Twilio Settings", type="primary"):
        st.session_state.twilio_account_sid = in_sid.strip()
        if in_tok.strip():
          st.session_state.twilio_auth_token = in_tok.strip()
        st.session_state.twilio_sms_from = in_sms.strip()
        st.session_state.twilio_whatsapp_from = in_wa.strip()
        save_persistent_data()
        st.session_state.last_banner_msg = "Twilio settings saved!"
        st.rerun()

    if tw_active:
      c_sms, c_wa = st.columns(2)
      with c_sms:
        sms_chk = st.checkbox(
            "Send SMS to Student Phone",
            value=bool(st.session_state.get("enable_extra_sms", False)),
            key=f"chk_sms_{key_prefix}",
        )
        if sms_chk != st.session_state.enable_extra_sms:
          st.session_state.enable_extra_sms = sms_chk
      with c_wa:
        wa_chk = st.checkbox(
            "Send WhatsApp to Student Phone",
            value=bool(st.session_state.get("enable_extra_whatsapp", False)),
            key=f"chk_wa_{key_prefix}",
        )
        if wa_chk != st.session_state.enable_extra_whatsapp:
          st.session_state.enable_extra_whatsapp = wa_chk


def render_quick_class_switcher(active_cls: dict, key_prefix: str) -> None:
  classes_map: dict[str, dict] = st.session_state.classes
  class_ids = list(classes_map.keys())
  current_id = active_cls["id"]

  with st.container(border=True):
    qs1, qs2 = st.columns([1.8, 2.2], vertical_alignment="center")
    with qs1:
      chosen_id = st.selectbox(
          "Switch Active Class",
          options=class_ids,
          index=class_ids.index(current_id),
          format_func=(
              lambda cid: (
                  f"{classes_map[cid]['name']} ({classes_map[cid]['threshold']}%)"
              )
          ),
          key=f"{key_prefix}_quick_class_select_{current_id}",
      )
      if chosen_id != current_id:
        set_active_class_id(chosen_id, persist=True)
        st.rerun()
    with qs2:
      st.caption(
          f"Active Workspace Class: **{active_cls['name']}** • Cutoff"
          f" **{active_cls['threshold']}%** •"
          f" **{len(active_cls.get('students') or [])}** Students •"
          f" **{len(active_cls.get('subjects') or [])}** Subjects"
      )


def render_class_bar(active_cls: dict, key_prefix: str) -> None:
  classes_map: dict[str, dict] = st.session_state.classes
  class_ids = list(classes_map.keys())
  current_id = active_cls["id"]

  with st.container(border=True):
    st.markdown("#### Active Class Setup")
    c1, c2, c3, c4 = st.columns(
        [1.25, 1.45, 0.85, 1.15], vertical_alignment="bottom"
    )

    with c1:
      selected_id = st.selectbox(
          "Select Class",
          options=class_ids,
          index=class_ids.index(current_id),
          format_func=(
              lambda cid: (
                  f"{classes_map[cid]['name']} ({classes_map[cid]['threshold']}%)"
              )
          ),
          key=f"{key_prefix}_select_class",
      )
      if selected_id != current_id:
        set_active_class_id(selected_id, persist=True)
        st.rerun()

    with c2:
      draft_name = st.text_input(
          "Class Name",
          value=str(active_cls.get("name", "")),
          key=f"{key_prefix}_draft_class_name_{current_id}",
      )

    with c3:
      draft_limit = st.number_input(
          "Class Limit %",
          min_value=50,
          max_value=95,
          value=int(active_cls.get("threshold", 75)),
          step=1,
          key=f"{key_prefix}_draft_class_limit_{current_id}",
      )

    with c4:
      with st.popover("New / Delete Class", use_container_width=True):
        new_cls_name = st.text_input(
            "New Class Name",
            placeholder="e.g., Grade 12 - Science",
            key=f"{key_prefix}_new_cls_name",
        )
        new_cls_limit = st.number_input(
            "New Class Limit %",
            min_value=50,
            max_value=95,
            value=75,
            step=1,
            key=f"{key_prefix}_new_cls_limit",
        )
        if st.button(
            "Create Class",
            type="primary",
            key=f"{key_prefix}_create_cls_btn",
            use_container_width=True,
        ):
          clean_n = new_cls_name.strip() or f"Class {len(classes_map) + 1}"
          new_id = f"class_{int(ist_now().timestamp() * 1000)}"
          classes_map[new_id] = make_default_class(
              new_id,
              clean_n,
              threshold=int(new_cls_limit),
              students=[],
              subjects=list(DEFAULT_OVERALL_BREAKDOWN_COLS)
              + ["Mathematics", "Science", "English"],
          )
          set_active_class_id(new_id, persist=True)
          st.rerun()

        if len(classes_map) > 1:
          st.divider()
          if st.button(
              f"Delete '{active_cls['name']}'",
              key=f"{key_prefix}_del_cls_btn",
              use_container_width=True,
          ):
            del classes_map[current_id]
            set_active_class_id(next(iter(classes_map.keys())), persist=True)
            st.rerun()

    st.write("")
    sc1, sc2, sc3 = st.columns([1.3, 1.15, 2.25], vertical_alignment="center")
    with sc1:
      if st.button(
          "Save Class Details",
          type="primary",
          key=f"{key_prefix}_save_class_details_{current_id}",
          use_container_width=True,
      ):
        clean_new_name = (
            draft_name.strip() or str(active_cls.get("name", "Class"))
        )
        active_cls["name"] = clean_new_name
        active_cls["threshold"] = int(draft_limit)
        save_persistent_data()
        st.session_state.last_banner_msg = (
            f"Saved class details: {clean_new_name} (Limit:"
            f" {int(draft_limit)}%)."
        )
        st.rerun()
    with sc2:
      if st.button(
          "Clear %",
          key=f"{key_prefix}_clear_pct_btn_{current_id}",
          use_container_width=True,
      ):
        clear_active_class_percentages()
        st.rerun()
    with sc3:
      st.caption(
          "Save class name/limit or clear calculated overall attendance while"
          " keeping student info."
      )


def render_role_progress_portal(lookup_email: str, role: str) -> None:
  clean_email = str(lookup_email or "").strip().lower()
  clean_role = (
      "student" if str(role or "").strip().lower() == "student" else "parent"
  )
  role_label = "Student" if clean_role == "student" else "Parent"
  matches = find_student_progress_by_role_email(clean_email, clean_role)

  st.markdown(
      f"""
      <div class="studio-banner">
          <div class="studio-banner-row">
              <div>
                  <div class="studio-brand">AttendFlow • {role_label} Progress Portal</div>
                  <h1 class="studio-title">Student Attendance &amp; Subject Progress</h1>
                  <p class="studio-sub">{role_label} Account: <strong>{clean_email}</strong> • Timezone: <strong>IST (Asia/Kolkata)</strong> • Checked at <strong>{ist_now().strftime('%I:%M:%S %p')}</strong></p>
              </div>
              <span class="studio-badge">Read-Only {role_label} View</span>
          </div>
      </div>
      """,
      unsafe_allow_html=True,
  )

  top_a, top_b, top_c = st.columns([2.2, 0.9, 1.0], vertical_alignment="center")
  with top_a:
    st.caption(
        f"Showing overall and subject-wise attendance for {role_label} Email"
        f" **{clean_email}**."
    )
  with top_b:
    if st.button(
        "Refresh Data", key="portal_refresh_btn", use_container_width=True
    ):
      st.rerun()
  with top_c:
    if st.button(
        "Back to Login",
        key="portal_back_login_btn",
        type="primary",
        use_container_width=True,
    ):
      st.session_state.portal_active = False
      st.rerun()

  if not matches:
    if clean_role == "parent":
      st.warning(
          f"No student record was found linked to Parent Email"
          f" **{clean_email}**. Make sure this email is entered in the"
          " **Parent Email** column (not only the Student Email column)."
      )
    else:
      st.warning(
          f"No student record was found linked to Student Email"
          f" **{clean_email}**. Please confirm with your class teacher that"
          " this email is entered as `email` in the student roster."
      )
    return

  if len(matches) > 1:
    record_labels = [
        f"{m['name']} — {m['class_name']} (Roll {m['roll_no']})"
        for m in matches
    ]
    chosen_idx = st.selectbox(
        "Select Linked Student / Class Record",
        options=list(range(len(matches))),
        format_func=lambda i: record_labels[i],
        key="portal_record_selector",
    )
    rec = matches[chosen_idx]
  else:
    rec = matches[0]

  with st.container(border=True):
    st.markdown(f"### {rec['name']} (Roll No: {rec['roll_no']})")
    st.caption(
        f"Class: **{rec['class_name']}** • Required Attendance Cutoff:"
        f" **{rec['threshold']}%** • Student Email:"
        f" **{rec['email'] or 'Not assigned'}** • Parent Email:"
        f" **{rec['parent_email'] or 'Not assigned'}**"
    )

    m1, m2, m3, m4 = st.columns(4)
    if rec["has_attendance"]:
      m1.metric("Overall Present %", f"{rec['attendance_pct']:.1f}%")
      m2.metric(
          "Classes Attended", f"{rec['present_units']} / {rec['total_units']}"
      )
      m3.metric("Attendance Status", rec["status"])
      if rec["status"] == "Defaulter":
        m4.metric(
            "Recovery Needed",
            f"{rec['recovery_classes']} classes",
            delta=f"-{rec['shortfall']:.1f}% below cutoff",
            delta_color="inverse",
        )
      else:
        m4.metric("Shortfall %", f"{rec['shortfall']:.1f}%")
    else:
      m1.metric("Overall Present %", "Pending")
      m2.metric("Classes Attended", "0.0 / 0.0")
      m3.metric("Attendance Status", "Pending Upload")
      m4.metric("Shortfall %", "0.0%")

    if rec["has_attendance"] and rec["status"] == "Defaulter":
      st.error(
          f"**{rec['name']}** is currently **{rec['shortfall']:.1f}%** below"
          f" the **{rec['threshold']}%** class attendance requirement."
          f" Estimated consecutive present classes needed to reach"
          f" {rec['threshold']}%: **{rec['recovery_classes']}**."
      )
    elif rec["has_attendance"]:
      st.success(
          f"**{rec['name']}** meets the **{rec['threshold']}%** attendance"
          f" requirement ({rec['status']})."
      )
    else:
      st.info("Overall attendance has not been uploaded for this student yet.")

  with st.container(border=True):
    st.subheader(f"Subject-Wise Progress — {rec['name']}")
    subj_rows = rec.get("subjects") or []
    if not subj_rows:
      st.info("No subjects configured or uploaded for this class yet.")
    else:
      marked_subjs = [r for r in subj_rows if r.get("Has Data")]
      if marked_subjs:
        cols_cnt = min(4, len(marked_subjs))
        for start_i in range(0, len(marked_subjs), cols_cnt):
          chunk = marked_subjs[start_i : start_i + cols_cnt]
          sc_cols = st.columns(cols_cnt)
          for i, s_item in enumerate(chunk):
            sc_cols[i].markdown(
                render_ring_attendance_card_html(
                    title_top=s_item["Subject"],
                    pct=float(s_item["Attendance %"]),
                    present_val=float(s_item["Present"]),
                    total_val=float(s_item["Total"]),
                    badge_label=s_item["Status"],
                    threshold=int(rec["threshold"]),
                ),
                unsafe_allow_html=True,
            )

      st.write("")
      subj_df = pd.DataFrame(subj_rows)[
          [
              "Subject",
              "Present",
              "Total",
              "Attendance %",
              "Shortfall %",
              "Est. Classes Needed",
              "Status",
          ]
      ]
      st.dataframe(
          subj_df,
          use_container_width=True,
          hide_index=True,
          column_config={
              "Subject": "Subject",
              "Present": st.column_config.NumberColumn("Present", format="%.1f"),
              "Total": st.column_config.NumberColumn("Total", format="%.1f"),
              "Attendance %": st.column_config.NumberColumn(
                  "Attendance %", format="%.1f%%"
              ),
              "Shortfall %": st.column_config.NumberColumn(
                  "Shortfall %", format="%.1f%%"
              ),
              "Est. Classes Needed": st.column_config.NumberColumn(
                  "Est. Classes Needed", format="%d"
              ),
              "Status": "Status",
          },
      )


# ==========================================
# PAGE CONFIG & EXECUTIVE EDITORIAL STYLING + ANIMATIONS
# ==========================================
st.set_page_config(
    page_title="AttendFlow • Class Teacher Studio",
    page_icon="AF",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,600;9..144,700&family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');

    html, body, [class*="css"] {
        font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif;
        color: #111827;
    }

    h1, h2, h3, .editorial-serif {
        font-family: 'Fraunces', Georgia, serif;
        letter-spacing: -0.02em;
    }

    [data-testid="collapsedControl"] { display: none; }
    section[data-testid="stSidebar"] { display: none; }

    .stApp {
        background:
            radial-gradient(circle at 8% 4%, rgba(15, 118, 110, 0.08) 0%, transparent 38%),
            radial-gradient(circle at 92% 10%, rgba(180, 83, 9, 0.06) 0%, transparent 36%),
            linear-gradient(180deg, #f8fafc 0%, #f1f5f9 100%);
    }

    .block-container {
        padding-top: 1.35rem;
        padding-bottom: 3rem;
        max-width: 1200px;
    }

    @keyframes fadeSlideUp {
        from {
            opacity: 0;
            transform: translateY(10px);
        }
        to {
            opacity: 1;
            transform: translateY(0);
        }
    }

    @keyframes cardPopIn {
        0% {
            opacity: 0;
            transform: translateY(10px) scale(0.98);
        }
        100% {
            opacity: 1;
            transform: translateY(0) scale(1);
        }
    }

    [data-testid="stVerticalBlockBorderWrapper"] {
        background: #ffffff;
        border-radius: 16px !important;
        border: 1px solid #e2e8f0 !important;
        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04), 0 10px 24px -18px rgba(15, 23, 42, 0.16);
        animation: fadeSlideUp 0.34s cubic-bezier(0.22, 1, 0.36, 1) both;
    }

    .stButton > button,
    .stFormSubmitButton > button {
        border-radius: 10px !important;
        font-weight: 600 !important;
        transition: all 0.18s cubic-bezier(0.22, 1, 0.36, 1);
    }

    .stButton > button[kind="primary"],
    .stFormSubmitButton > button[kind="primary"] {
        background: linear-gradient(135deg, #0f172a 0%, #0f766e 100%) !important;
        border: 1px solid #0f766e !important;
        color: #ffffff !important;
        box-shadow: 0 6px 16px -8px rgba(15, 118, 110, 0.55);
    }
    .stButton > button[kind="primary"]:hover,
    .stFormSubmitButton > button[kind="primary"]:hover {
        filter: brightness(1.06);
        transform: translateY(-1px);
    }

    .login-hero {
        background: linear-gradient(145deg, #0f172a 0%, #115e59 58%, #0f766e 100%);
        border: 1px solid rgba(255, 255, 255, 0.14);
        border-radius: 22px;
        padding: 2.2rem 2.0rem;
        color: #ffffff;
        box-shadow: 0 24px 48px -22px rgba(15, 23, 42, 0.55);
        height: 100%;
        animation: fadeSlideUp 0.35s ease both;
    }
    .login-pill {
        display: inline-block;
        background: rgba(255, 255, 255, 0.12);
        border: 1px solid rgba(255, 255, 255, 0.24);
        color: #99f6e4;
        font-size: 0.72rem;
        font-weight: 700;
        letter-spacing: 0.11em;
        text-transform: uppercase;
        padding: 0.34rem 0.88rem;
        border-radius: 999px;
        margin-bottom: 1rem;
    }
    .login-hero-title {
        font-size: 2.05rem;
        font-weight: 700;
        line-height: 1.16;
        margin: 0 0 0.8rem 0;
        color: #ffffff;
    }
    .login-hero-sub {
        font-size: 0.94rem;
        line-height: 1.58;
        color: #e2e8f0;
        margin: 0 0 1.3rem 0;
    }
    .login-feature-list {
        display: flex;
        flex-direction: column;
        gap: 0.72rem;
    }
    .login-feature-item {
        background: rgba(255, 255, 255, 0.08);
        border: 1px solid rgba(255, 255, 255, 0.14);
        border-radius: 14px;
        padding: 0.78rem 0.98rem;
        font-size: 0.86rem;
        color: #f1f5f9;
        transition: transform 0.2s ease, background 0.2s ease;
    }
    .login-feature-item:hover {
        transform: translateX(3px);
        background: rgba(255, 255, 255, 0.12);
    }
    .login-feature-item strong {
        color: #ffffff;
        display: block;
        margin-bottom: 0.14rem;
        font-size: 0.9rem;
    }

    .studio-banner {
        background: linear-gradient(125deg, #0f172a 0%, #134e4a 56%, #0f766e 100%);
        border: 1px solid rgba(255, 255, 255, 0.14);
        border-radius: 18px;
        padding: 1.45rem 1.8rem;
        color: #ffffff;
        margin-bottom: 1.15rem;
        box-shadow: 0 16px 32px -18px rgba(15, 23, 42, 0.55);
        animation: fadeSlideUp 0.3s ease both;
    }
    .studio-banner-row {
        display: flex;
        justify-content: space-between;
        align-items: center;
        flex-wrap: wrap;
        gap: 0.85rem;
    }
    .studio-brand {
        font-size: 0.72rem;
        text-transform: uppercase;
        letter-spacing: 0.12em;
        color: #99f6e4;
        font-weight: 700;
        margin-bottom: 0.25rem;
    }
    .studio-title {
        margin: 0;
        font-size: 1.7rem;
        font-weight: 700;
        color: #ffffff;
    }
    .studio-sub {
        margin: 0.32rem 0 0 0;
        color: #e2e8f0;
        font-size: 0.89rem;
    }
    .studio-badge {
        background: rgba(255, 255, 255, 0.12);
        border: 1px solid rgba(255, 255, 255, 0.22);
        padding: 0.42rem 0.95rem;
        border-radius: 999px;
        font-size: 0.82rem;
        font-weight: 600;
        color: #ffffff;
    }

    .module-row-compact {
        display: flex;
        align-items: center;
        gap: 1.05rem;
    }
    .module-circle-icon {
        width: 72px;
        height: 72px;
        min-width: 72px;
        border-radius: 50%;
        background: linear-gradient(145deg, #f0fdfa 0%, #ccfbf1 100%);
        border: 2px solid #0f766e;
        color: #115e59;
        display: flex;
        align-items: center;
        justify-content: center;
        text-align: center;
        padding: 0.28rem;
        font-size: 0.7rem;
        font-weight: 800;
        line-height: 1.12;
        box-shadow: 0 6px 14px -6px rgba(15, 118, 110, 0.35);
        transition: transform 0.22s ease;
    }
    .module-row-compact:hover .module-circle-icon {
        transform: scale(1.06);
    }
    .module-tag {
        font-size: 0.71rem;
        font-weight: 700;
        letter-spacing: 0.09em;
        color: #0f766e;
        text-transform: uppercase;
    }
    .module-title-only {
        margin: 0.12rem 0 0 0;
        font-size: 1.18rem;
        font-weight: 700;
        color: #0f172a;
    }
    .slot-guide-box {
        background: #ffffff;
        border: 1px solid #cbd5e1;
        border-left: 4px solid #0f766e;
        border-radius: 14px;
        padding: 1rem 1.25rem;
        margin-bottom: 1rem;
        animation: fadeSlideUp 0.32s ease both;
    }
    .slot-guide-title {
        display: flex;
        align-items: center;
        gap: 0.75rem;
        font-size: 1.02rem;
        font-weight: 700;
        color: #0f172a;
        margin: 0 0 0.45rem 0;
    }
    .slot-guide-circle {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        width: 56px;
        height: 56px;
        min-width: 56px;
        border-radius: 50%;
        background: #f0fdfa;
        border: 2px solid #0f766e;
        color: #115e59;
        font-size: 0.65rem;
        font-weight: 800;
        line-height: 1.08;
        text-align: center;
        padding: 0.2rem;
    }
    .module-points {
        margin: 0;
        padding-left: 1.15rem;
        color: #334155;
        font-size: 0.89rem;
        line-height: 1.58;
    }

    /* Circular Ring Cards (matching screenshot aesthetic & smooth animation) */
    .ring-att-card {
        background: linear-gradient(180deg, #ffffff 0%, #f8fafc 100%);
        border: 1px solid #e2e8f0;
        border-radius: 14px;
        padding: 0.85rem 0.95rem;
        margin-bottom: 0.45rem;
        position: relative;
        animation: cardPopIn 0.36s cubic-bezier(0.22, 1, 0.36, 1) both;
        transition: transform 0.22s ease, box-shadow 0.22s ease, border-color 0.22s ease;
    }
    .ring-att-card:hover {
        transform: translateY(-4px);
        box-shadow: 0 14px 24px -12px rgba(15, 23, 42, 0.22);
        border-color: #94a3b8;
    }
    .ring-att-card.active-ring-card {
        border-color: #0f766e;
        box-shadow: 0 12px 24px -12px rgba(15, 118, 110, 0.35);
    }
    .ring-att-top {
        font-size: 0.78rem;
        font-weight: 700;
        color: #1e293b;
        margin-bottom: 0.42rem;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
    }
    .ring-att-body {
        position: relative;
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 0.45rem;
    }
    .ring-svg {
        width: 76px;
        height: 76px;
        min-width: 76px;
    }
    .ring-progress {
        transition: stroke-dashoffset 0.7s cubic-bezier(0.22, 1, 0.36, 1);
    }
    .ring-pct-center {
        position: absolute;
        left: 14px;
        top: 28px;
        width: 48px;
        text-align: center;
        font-size: 0.76rem;
        font-weight: 800;
    }
    .ring-att-pill {
        background: #e2e8f0;
        color: #1e293b;
        font-size: 0.72rem;
        font-weight: 600;
        padding: 0.24rem 0.65rem;
        border-radius: 999px;
        text-align: center;
    }
    .ring-att-frac {
        font-size: 0.78rem;
        font-weight: 700;
        color: #0f172a;
        margin-top: 0.35rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

init_state()

# ==========================================
# PAGE 1: LOGIN, SETUP, STUDENT LOGIN & PARENT LOGIN
# ==========================================
if not st.session_state.logged_in:
  if st.session_state.portal_active:
    render_role_progress_portal(
        st.session_state.portal_lookup_email,
        st.session_state.portal_role,
    )
    st.stop()

  db_connected = bool(get_database_url())
  storage_badge = (
      "Cloud Synced • Independent Teacher Workspaces"
      if db_connected
      else "Local Mode • Independent Teacher Workspaces"
  )

  if st.session_state.db_status_msg:
    st.warning(st.session_state.db_status_msg)

  left_hero, right_auth = st.columns([1.08, 1.14], gap="large")

  with left_hero:
    st.markdown(
        f"""
        <div class="login-hero">
            <div class="login-pill">AttendFlow • Executive Teacher, Student &amp; Parent Studio</div>
            <h1 class="login-hero-title">Attendance Alerts, Subject Tracking &amp; Role Portals</h1>
            <p class="login-hero-sub">
                Upload teacher attendance sheets where Overall Attendance goes to
                Slot 01 alerts and subjects + default TUT/TH/PR entries go to
                the Subject slot, with separate Student and Parent logins.
            </p>
            <div class="login-feature-list">
                <div class="login-feature-item">
                    <strong>Separate Student Login &amp; Parent Login</strong>
                    Student Login checks assigned student email; Parent Login checks assigned parent email independently.
                </div>
                <div class="login-feature-item">
                    <strong>Exact IST Date &amp; Time Reminders</strong>
                    Schedule reminders with an IST date and HH:MM time so they trigger only when that timestamp arrives.
                </div>
                <div class="login-feature-item">
                    <strong>Optional Extra Messaging (Twilio SMS / WhatsApp)</strong>
                    Use normal Gmail email by default, or toggle optional Twilio credentials to send SMS and WhatsApp messages.
                </div>
            </div>
            <div style="margin-top: 1.25rem; font-size: 0.8rem; color: #99f6e4;">
                Status: {storage_badge} • Timezone: IST (Asia/Kolkata)
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

  with right_auth:
    with st.container(border=True):
      st.markdown("### Welcome to AttendFlow")
      st.caption(
          "Teachers can **Sign In**, complete **First-Time Setup**, or **Reset"
          " Password**. Students and parents can use **Student Login** or"
          " **Parent Login** with their respective email."
      )

      auth_modes = [
          "Sign In",
          "First-Time Setup",
          "Reset Password",
          "Student Login",
          "Parent Login",
      ]
      mode_choice = st.radio(
          "Account Action",
          options=auth_modes,
          index=auth_modes.index(
              st.session_state.auth_tab
              if st.session_state.auth_tab in auth_modes
              else "Sign In"
          ),
          horizontal=True,
          label_visibility="collapsed",
          key="auth_mode_radio",
      )
      st.session_state.auth_tab = mode_choice
      st.divider()

      if mode_choice == "Sign In":
        si_email = st.text_input(
            "Teacher Gmail Address",
            value=st.session_state.teacher_email,
            placeholder="teacher@gmail.com",
            key="si_email_input",
        )
        si_pwd = st.text_input(
            "Portal Password",
            type="password",
            placeholder="Enter your portal password",
            key="si_pwd_input",
        )
        clean_si_email = si_email.strip().lower()

        if st.button(
            "Sign In with Gmail & Password",
            type="primary",
            key="si_submit_btn",
            use_container_width=True,
        ):
          if not clean_si_email:
            st.warning("Please enter your Gmail address.")
          elif not si_pwd:
            st.warning("Please enter your portal password.")
          else:
            rec = ensure_email_loaded(clean_si_email, force_reload=True)
            acct = st.session_state.teacher_accounts.get(clean_si_email, {})
            pw_record = (
                acct.get("password")
                if isinstance(acct, dict) and acct.get("password")
                else rec.get("password")
            )
            if not rec and not acct:
              st.info(
                  f"No account found for **{clean_si_email}** yet. Switch to"
                  " **First-Time Setup**."
              )
            elif not verify_password(si_pwd, pw_record):
              st.error("Incorrect portal password.")
            else:
              saved_enc_pw = str(
                  rec.get("encrypted_app_password")
                  or (
                      acct.get("encrypted_app_password")
                      if isinstance(acct, dict)
                      else ""
                  )
                  or ""
              ).strip()
              st.session_state.teacher_email = clean_si_email
              st.session_state.teacher_app_password = decrypt_app_password(
                  saved_enc_pw
              )
              st.session_state.logged_in = True
              st.session_state.portal_active = False
              st.session_state.current_view = "hub"
              save_persistent_data(clean_si_email)
              st.rerun()

      elif mode_choice == "First-Time Setup":
        ca_email = st.text_input(
            "Teacher Gmail Address",
            value=st.session_state.teacher_email,
            placeholder="teacher@gmail.com",
            key="ca_email_input",
        )
        ca_pwd = st.text_input(
            "Create Portal Password",
            type="password",
            placeholder="Minimum 4 characters",
            key="ca_pwd_input",
        )
        ca_confirm = st.text_input(
            "Confirm Portal Password",
            type="password",
            placeholder="Re-enter portal password",
            key="ca_confirm_input",
        )
        ca_app_pass = st.text_input(
            "16-Character Gmail App Password",
            type="password",
            placeholder="xxxx xxxx xxxx xxxx (16 characters)",
            max_chars=24,
            key="ca_app_pass_input",
        )
        cleaned_ca_app = normalize_app_password(ca_app_pass)
        st.caption(f"App Password length: **{len(cleaned_ca_app)} / 16**")

        use_extra_twilio = st.checkbox(
            "Optional: Enable Extra Messaging System (Twilio SMS / WhatsApp)",
            value=False,
            key="ca_use_twilio_chk",
        )
        ca_tw_sid = ""
        ca_tw_tok = ""
        ca_tw_sms = ""
        ca_tw_wa = ""
        if use_extra_twilio:
          st.caption(
              "Leave blank if you only want our normal Gmail email system."
          )
          ca_tw_sid = st.text_input(
              "Twilio Account SID",
              placeholder="ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
              key="ca_tw_sid_input",
          )
          ca_tw_tok = st.text_input(
              "Twilio Auth Token",
              type="password",
              placeholder="Your Twilio Auth Token",
              key="ca_tw_tok_input",
          )
          ca_tw_sms = st.text_input(
              "Twilio SMS From Number (optional)",
              placeholder="+1234567890",
              key="ca_tw_sms_input",
          )
          ca_tw_wa = st.text_input(
              "Twilio WhatsApp From Number (optional)",
              placeholder="whatsapp:+14155238886",
              key="ca_tw_wa_input",
          )

        clean_ca_email = ca_email.strip().lower()

        if st.button(
            "Save App Password & Create Workspace",
            type="primary",
            key="ca_submit_btn",
            use_container_width=True,
        ):
          if not clean_ca_email or "@" not in clean_ca_email:
            st.warning("Please enter a valid Gmail address.")
          elif len(ca_pwd) < 4:
            st.warning("Portal password must be at least 4 characters.")
          elif ca_pwd != ca_confirm:
            st.error("Portal passwords do not match.")
          elif not is_valid_16char_app_password(cleaned_ca_app):
            st.error(
                "Please enter a valid **16-character** alphanumeric Gmail App"
                " Password."
            )
          else:
            existing_rec = load_teacher_workspace(clean_ca_email)
            if (clean_ca_email in st.session_state.teacher_accounts) or (
                isinstance(existing_rec, dict) and existing_rec.get("password")
            ):
              st.warning(
                  f"**{clean_ca_email}** already has an account. Switch to"
                  " **Sign In** or **Reset Password**."
              )
            else:
              enc_pw = encrypt_app_password(cleaned_ca_app)
              st.session_state.teacher_accounts[clean_ca_email] = {
                  "password": hash_password(ca_pwd),
                  "encrypted_app_password": enc_pw,
              }
              st.session_state.teacher_email = clean_ca_email
              st.session_state.teacher_app_password = cleaned_ca_app
              st.session_state.twilio_account_sid = ca_tw_sid.strip()
              st.session_state.twilio_auth_token = ca_tw_tok.strip()
              st.session_state.twilio_sms_from = ca_tw_sms.strip()
              st.session_state.twilio_whatsapp_from = ca_tw_wa.strip()
              st.session_state.classes = make_default_classes()
              st.session_state.active_class_id = "class_1"
              st.session_state.scheduled_reminders = []
              st.session_state.dispatch_history = []
              st.session_state.loaded_email_key = clean_ca_email
              saved_ok = save_persistent_data(clean_ca_email)
              if db_connected and not saved_ok:
                st.error(
                    st.session_state.db_status_msg
                    or "Failed to save account to database."
                )
              else:
                st.session_state.logged_in = True
                st.session_state.portal_active = False
                st.session_state.current_view = "hub"
                st.rerun()

      elif mode_choice == "Reset Password":
        rp_email = st.text_input(
            "Account Gmail Address",
            value=st.session_state.teacher_email,
            placeholder="teacher@gmail.com",
            key="rp_email_input",
        )
        rp_new_pwd = st.text_input(
            "New Portal Password",
            type="password",
            placeholder="Enter new password (min 4 characters)",
            key="rp_new_pwd_input",
        )
        rp_confirm = st.text_input(
            "Confirm New Portal Password",
            type="password",
            placeholder="Re-enter new password",
            key="rp_confirm_input",
        )
        rp_app_pass = st.text_input(
            "New 16-Character Gmail App Password (optional)",
            type="password",
            placeholder="Leave blank to keep saved one",
            max_chars=24,
            key="rp_app_pass_input",
        )
        clean_rp_email = rp_email.strip().lower()
        cleaned_rp_app = normalize_app_password(rp_app_pass)

        if st.button(
            "Save New Password & Sign In",
            type="primary",
            key="rp_submit_btn",
            use_container_width=True,
        ):
          if not clean_rp_email:
            st.warning("Please enter your Gmail address.")
          elif len(rp_new_pwd) < 4:
            st.warning("New password must be at least 4 characters.")
          elif rp_new_pwd != rp_confirm:
            st.error("New passwords do not match.")
          elif cleaned_rp_app and not is_valid_16char_app_password(
              cleaned_rp_app
          ):
            st.error("New Gmail App Password must be **16 characters**.")
          else:
            rec = ensure_email_loaded(clean_rp_email, force_reload=True)
            existing_enc = str(
                rec.get("encrypted_app_password")
                or (
                    st.session_state.teacher_accounts.get(clean_rp_email, {}).get(
                        "encrypted_app_password", ""
                    )
                )
                or ""
            ).strip()
            final_enc_pw = (
                encrypt_app_password(cleaned_rp_app)
                if cleaned_rp_app
                else existing_enc
            )
            st.session_state.teacher_accounts[clean_rp_email] = {
                "password": hash_password(rp_new_pwd),
                "encrypted_app_password": final_enc_pw,
            }
            st.session_state.teacher_email = clean_rp_email
            st.session_state.teacher_app_password = decrypt_app_password(
                final_enc_pw
            )
            st.session_state.loaded_email_key = clean_rp_email
            saved_ok = save_persistent_data(clean_rp_email)
            if db_connected and not saved_ok:
              st.error(
                  st.session_state.db_status_msg
                  or "Failed to save updated password."
              )
            else:
              st.session_state.logged_in = True
              st.session_state.portal_active = False
              st.session_state.current_view = "hub"
              st.rerun()

      elif mode_choice == "Student Login":
        st.markdown("#### Student Progress Login")
        st.caption(
            "Enter your assigned **Student Email** to view your overall"
            " attendance % and subject-wise attendance %."
        )
        sl_email = st.text_input(
            "Assigned Student Email Address",
            value=(
                st.session_state.portal_lookup_email
                if st.session_state.portal_role == "student"
                else ""
            ),
            placeholder="student@example.com",
            key="sl_email_input",
        )
        clean_sl_email = sl_email.strip().lower()

        if st.button(
            "View Student Progress",
            type="primary",
            key="sl_submit_btn",
            use_container_width=True,
        ):
          if not is_valid_email(clean_sl_email):
            st.warning("Please enter a valid student email address.")
          else:
            st.session_state.portal_lookup_email = clean_sl_email
            st.session_state.portal_role = "student"
            st.session_state.portal_active = True
            st.rerun()

      else:
        st.markdown("#### Parent Progress Login")
        st.caption(
            "Enter the **Parent Email** assigned to your child to view"
            " overall attendance % and subject-wise attendance %."
        )
        pl_email = st.text_input(
            "Assigned Parent Email Address",
            value=(
                st.session_state.portal_lookup_email
                if st.session_state.portal_role == "parent"
                else ""
            ),
            placeholder="parent@example.com",
            key="pl_email_input",
        )
        clean_pl_email = pl_email.strip().lower()

        if st.button(
            "View Child Progress (Parent)",
            type="primary",
            key="pl_submit_btn",
            use_container_width=True,
        ):
          if not is_valid_email(clean_pl_email):
            st.warning("Please enter a valid parent email address.")
          else:
            st.session_state.portal_lookup_email = clean_pl_email
            st.session_state.portal_role = "parent"
            st.session_state.portal_active = True
            st.rerun()

  st.stop()

ensure_email_loaded(st.session_state.teacher_email)
due_reminder_alerts = process_due_scheduled_reminders()
active_cls = get_active_class()
class_threshold = int(active_cls.get("threshold", 75))

summary_df = compute_student_summary(
    active_cls.get("students", []),
    threshold=class_threshold,
)
defaulters_df = (
    summary_df[summary_df["status"] == "Defaulter"].copy()
    if not summary_df.empty
    else pd.DataFrame()
)

# ==========================================
# PAGE 2: MAIN HUB (TITLES ONLY)
# ==========================================
if st.session_state.current_view == "hub":
  st.markdown(
      f"""
      <div class="studio-banner">
          <div class="studio-banner-row">
              <div>
                  <div class="studio-brand">AttendFlow • Class Teacher Hub • {active_cls['name']}</div>
                  <h1 class="studio-title">Workspace Slots</h1>
                  <p class="studio-sub">Signed in as <strong>{st.session_state.teacher_email}</strong> • Active Class: <strong>{active_cls['name']}</strong> ({len(st.session_state.classes)} total classes) • Timezone: <strong>IST (Asia/Kolkata)</strong></p>
              </div>
              <span class="studio-badge">Alert Limit: &lt; {class_threshold}%</span>
          </div>
      </div>
      """,
      unsafe_allow_html=True,
  )

  if st.session_state.db_status_msg:
    st.warning(st.session_state.db_status_msg)

  for alert_txt in due_reminder_alerts:
    st.info(alert_txt)

  render_app_password_manager(key_prefix="hub")
  render_twilio_manager(key_prefix="hub")
  render_class_bar(active_cls, key_prefix="hub")

  with st.container(border=True):
    tc1, tc2, tc3 = st.columns([2.4, 0.95, 0.95], vertical_alignment="center")
    with tc1:
      st.caption("Select a slot below to open it.")
    with tc2:
      if st.button(
          "Clear %", key="hub_clear_pct_btn", use_container_width=True
      ):
        clear_active_class_percentages()
        st.rerun()
    with tc3:
      if st.button("Logout", key="hub_logout_btn", use_container_width=True):
        logout_teacher_session()
        st.rerun()

  if st.session_state.last_banner_msg:
    st.success(str(st.session_state.last_banner_msg))

  st.write("")
  total_emails_sent = sum(
      int(item.get("sent", 0) or 0)
      for item in st.session_state.dispatch_history
      if isinstance(item, dict)
  )
  pending_rems_count = sum(
      1
      for r in st.session_state.scheduled_reminders
      if isinstance(r, dict) and r.get("status") == "Scheduled"
  )
  m1, m2, m3, m4, m5 = st.columns(5)
  m1.metric("Active Class", active_cls["name"])
  m2.metric("Class Students", len(summary_df))
  m3.metric(f"Defaulters (< {class_threshold}%)", len(defaulters_df))
  m4.metric("Scheduled Reminders", pending_rems_count)
  m5.metric("Total Emails Traced", total_emails_sent)

  st.divider()
  st.subheader(f"Slots — {active_cls['name']}")

  for slot in SLOTS_CONFIG:
    with st.container(border=True):
      c_left, c_right = st.columns([3.5, 1.0], vertical_alignment="center")
      with c_left:
        st.markdown(
            f"""
            <div class="module-row-compact">
                <div class="module-circle-icon">{format_circle_badge_text(slot['circle_label'])}</div>
                <div>
                    <div class="module-tag">SLOT {slot['step']} • {slot['tag']}</div>
                    <h3 class="module-title-only">{slot['title']}</h3>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
      with c_right:
        if st.button(
            f"Open Slot {slot['step']}",
            type="primary",
            key=f"open_{slot['id']}_btn",
            use_container_width=True,
        ):
          st.session_state.current_view = slot["id"]
          st.rerun()

  st.stop()

# ==========================================
# PAGE 3: SUB-PAGES FOR EACH SLOT
# ==========================================
active_slot_meta = next(
    (s for s in SLOTS_CONFIG if s["id"] == st.session_state.current_view),
    SLOTS_CONFIG[0],
)

st.markdown(
    f"""
    <div class="studio-banner">
        <div class="studio-banner-row">
            <div>
                <div class="studio-brand">{active_cls['name']} • SLOT {active_slot_meta['step']} • {active_slot_meta['circle_label']}</div>
                <h1 class="studio-title">{active_slot_meta['title']}</h1>
            </div>
            <span class="studio-badge">{active_cls['name']} • Limit &lt; {class_threshold}%</span>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

nav_cols = st.columns(
    [1.05, 0.66, 0.66, 0.66, 0.66, 0.66, 0.66, 0.66, 0.78, 0.78],
    gap="small",
)
with nav_cols[0]:
  if st.button("All Slots", key="sp_nav_hub", use_container_width=True):
    st.session_state.current_view = "hub"
    st.rerun()

for idx, slot_item in enumerate(SLOTS_CONFIG):
  with nav_cols[idx + 1]:
    is_here = st.session_state.current_view == slot_item["id"]
    if st.button(
        f"S{slot_item['step']}",
        help=f"Slot {slot_item['step']}: {slot_item['title']}",
        key=f"sp_nav_{slot_item['id']}",
        type="primary" if is_here else "secondary",
        use_container_width=True,
    ):
      st.session_state.current_view = slot_item["id"]
      st.rerun()

with nav_cols[8]:
  if st.button("Clear %", key="sp_clear_pct_btn", use_container_width=True):
    if (
        st.session_state.current_view == "slot_7"
        and st.session_state.get("slot7_selected_subject")
    ):
      clear_subject_attendance(
          active_cls, st.session_state.slot7_selected_subject
      )
    else:
      clear_active_class_percentages()
    st.rerun()

with nav_cols[9]:
  if st.button("Logout", key="sp_logout_btn", use_container_width=True):
    logout_teacher_session()
    st.rerun()

for alert_txt in due_reminder_alerts:
  st.info(alert_txt)

render_app_password_manager(
    key_prefix=f"sp_{active_cls['id']}_{st.session_state.current_view}"
)
render_twilio_manager(
    key_prefix=f"sp_{active_cls['id']}_{st.session_state.current_view}"
)
render_class_bar(
    active_cls,
    key_prefix=f"sp_{active_cls['id']}_{st.session_state.current_view}",
)

slot_points_html = "".join(f"<li>{pt}</li>" for pt in active_slot_meta["points"])
st.markdown(
    f"""
    <div class="slot-guide-box">
        <div class="slot-guide-title">
            <span class="slot-guide-circle">{format_circle_badge_text(active_slot_meta['circle_label'])}</span>
            <span>About Slot {active_slot_meta['step']}: {active_slot_meta['title']}</span>
        </div>
        <p style="margin: 0 0 0.45rem 0; color: #334155; font-size: 0.9rem;">{active_slot_meta['summary']}</p>
        <ul class="module-points">{slot_points_html}</ul>
    </div>
    """,
    unsafe_allow_html=True,
)

if st.session_state.last_banner_msg:
  st.success(str(st.session_state.last_banner_msg))

st.write("")
class_students = active_cls.get("students", [])

# ------------------------------------------
# SLOT 01: SEND ATTENDANCE ALERT (OVERALL TOTAL ONLY)
# ------------------------------------------
if st.session_state.current_view == "slot_1":
  with st.container(border=True):
    st.subheader("Attendance Report Upload (Last Column = Overall Total)")
    st.caption(
        f"Upload attendance sheets (.xlsx or .csv) for **{active_cls['name']}**."
        " The **last column** is used as **Overall Total** for Slot 01 alerts,"
        " while the 3 preceding overall columns (`Overall TUT Att.`, `Overall"
        " TH Att.`, `Overall PR Att.`) and all remaining subject columns are"
        " routed to the **Subject slot (Slot 04)**."
    )

    up_c1, up_c2 = st.columns(2, gap="large")
    with up_c1:
      marked_batch_files = st.file_uploader(
          "Attendance Upload Box A (Division / Primary Sheet)",
          type=["csv", "xlsx"],
          accept_multiple_files=True,
          key=f"marked_att_box_a_{active_cls['id']}",
      )
    with up_c2:
      marked_extra_files = st.file_uploader(
          "Attendance Upload Box B (Additional Sheets)",
          type=["csv", "xlsx"],
          accept_multiple_files=True,
          key=f"marked_att_box_b_{active_cls['id']}",
      )

    opt_c1, opt_c2 = st.columns(2)
    with opt_c1:
      send_on_calc_chk = st.checkbox(
          "Automatically send low-attendance alerts after reading Overall Total",
          value=bool(st.session_state.auto_send_on_upload),
          key=f"send_on_calc_checkbox_{active_cls['id']}",
      )
      if send_on_calc_chk != st.session_state.auto_send_on_upload:
        st.session_state.auto_send_on_upload = send_on_calc_chk
        save_persistent_data()

    with opt_c2:
      inc_stud_alert_chk = st.checkbox(
          "Send separate Student Warning ('Dear {name}') alongside Parent Alert"
          " ('Dear Parent of {name}')",
          value=bool(st.session_state.alert_include_student),
          key=f"alert_inc_student_checkbox_{active_cls['id']}",
      )
      if inc_stud_alert_chk != st.session_state.alert_include_student:
        st.session_state.alert_include_student = inc_stud_alert_chk
        save_persistent_data()
        st.rerun()

    combined_marked_files = list(marked_batch_files or []) + list(
        marked_extra_files or []
    )

    if st.button(
        f"Process Attendance & Send Overall Alerts ({len(combined_marked_files)}"
        " File(s))",
        type="primary",
        key=f"calc_marked_att_btn_{active_cls['id']}",
        disabled=(len(combined_marked_files) == 0),
        use_container_width=True,
    ):
      files_ok, studs_ok, parse_errs = process_uploaded_attendance_files(
          active_cls, combined_marked_files
      )
      for err_item in parse_errs:
        st.warning(err_item)

      if studs_ok > 0:
        save_persistent_data()
        new_summary = compute_student_summary(
            active_cls.get("students", []),
            threshold=class_threshold,
        )
        new_defaulters = new_summary[new_summary["status"] == "Defaulter"]

        if st.session_state.auto_send_on_upload and not new_defaulters.empty:
          with st.spinner(
              "Overall Total updated — sending separate Student & Parent"
              " low-attendance alerts..."
          ):
            ok, fail, send_errs = dispatch_defaulter_emails(
                new_defaulters,
                trigger_label="Auto After Attendance Sheet Upload",
                class_obj=active_cls,
            )
          st.session_state.last_banner_msg = (
              f"[{active_cls['name']}] Processed {files_ok} file(s) for"
              f" {studs_ok} student(s) (Overall Total -> Slot 01; Subjects &"
              f" TUT/TH/PR -> Subject Slot) • Sent {ok} alert email(s), {fail}"
              " failed."
          )
          for s_err in send_errs[:5]:
            st.error(s_err)
        else:
          st.session_state.last_banner_msg = (
              f"[{active_cls['name']}] Processed {files_ok} file(s) for"
              f" {studs_ok} student(s) (Overall Total -> Slot 01; Subjects &"
              " TUT/TH/PR -> Subject Slot)."
          )
        save_persistent_data()
        st.rerun()
      elif not parse_errs:
        st.warning("No valid attendance rows found in the uploaded files.")

  with st.container(border=True):
    st.subheader("Automatic Low-Attendance Alert Templates (Student & Parent)")
    st.caption(
        "Default templates are separate and automatic—edit either message"
        " anytime. Placeholders: `{name}`, `{class_name}`, `{roll_no}`,"
        " `{attendance}`, `{threshold}`, `{date}`."
    )

    tpl_col_s, tpl_col_p = st.columns(2, gap="large")
    with tpl_col_s:
      st.markdown("#### Student Low-Attendance Template (`Dear {name}`)")
      stud_subj_in = st.text_input(
          "Student Alert Subject",
          value=st.session_state.student_subject_template,
          key="tpl_student_subject_input_slot1",
          disabled=not st.session_state.alert_include_student,
      )
      stud_body_in = st.text_area(
          "Student Alert Message",
          value=st.session_state.student_body_template,
          height=155,
          key="tpl_student_body_input_slot1",
          disabled=not st.session_state.alert_include_student,
      )

    with tpl_col_p:
      st.markdown("#### Parent Low-Attendance Template (`Dear Parent of {name}`)")
      par_subj_in = st.text_input(
          "Parent Alert Subject",
          value=st.session_state.subject_template,
          key="tpl_parent_subject_input_slot1",
      )
      par_body_in = st.text_area(
          "Parent Alert Message",
          value=st.session_state.body_template,
          height=155,
          key="tpl_parent_body_input_slot1",
      )

    sample_name = (
        str(defaulters_df.iloc[0]["name"])
        if not defaulters_df.empty
        else "Aadarsh Patil"
    )
    sample_att = (
        float(defaulters_df.iloc[0]["attendance"])
        if not defaulters_df.empty
        else 55.6
    )
    sample_roll = (
        str(defaulters_df.iloc[0]["roll_no"])
        if not defaulters_df.empty
        else "101"
    )

    with st.expander(
        f"Live Rendered Preview (Sample: {sample_name})", expanded=False
    ):
      pv_s, pv_p = st.columns(2, gap="large")
      with pv_s:
        st.markdown("**Student Email (`Dear " + sample_name + "`):**")
        st.markdown(
            "*Subject:*"
            f" {render_message_text(stud_subj_in, sample_name, sample_att, class_threshold, active_cls['name'], sample_roll)}"
        )
        st.text(
            render_message_text(
                stud_body_in,
                sample_name,
                sample_att,
                class_threshold,
                active_cls["name"],
                sample_roll,
            )
        )
      with pv_p:
        st.markdown("**Parent Email (`Dear Parent of " + sample_name + "`):**")
        st.markdown(
            "*Subject:*"
            f" {render_message_text(par_subj_in, sample_name, sample_att, class_threshold, active_cls['name'], sample_roll)}"
        )
        st.text(
            render_message_text(
                par_body_in,
                sample_name,
                sample_att,
                class_threshold,
                active_cls["name"],
                sample_roll,
            )
        )

    b1, b2 = st.columns(2)
    with b1:
      if st.button(
          "Save Student & Parent Alert Templates",
          key="save_tpl_btn_slot1",
          use_container_width=True,
      ):
        st.session_state.student_subject_template = stud_subj_in
        st.session_state.student_body_template = stud_body_in
        st.session_state.subject_template = par_subj_in
        st.session_state.body_template = par_body_in
        save_persistent_data()
        st.success("Student & Parent attendance alert templates saved!")

    with b2:
      if st.button(
          f"Send Alert to {len(defaulters_df)} Defaulter(s) Now",
          type="primary",
          key=f"manual_send_slot1_btn_{active_cls['id']}",
          disabled=defaulters_df.empty,
          use_container_width=True,
      ):
        st.session_state.student_subject_template = stud_subj_in
        st.session_state.student_body_template = stud_body_in
        st.session_state.subject_template = par_subj_in
        st.session_state.body_template = par_body_in
        with st.spinner("Sending separate Student & Parent alert emails..."):
          ok, fail, send_errs = dispatch_defaulter_emails(
              defaulters_df,
              trigger_label="Manual Attendance Alert Send",
              class_obj=active_cls,
          )
        st.success(f"Sent {ok} alert email(s), {fail} failed.")
        for s_err in send_errs[:5]:
          st.error(s_err)

  with st.container(border=True):
    st.subheader(
        f"Overall Attendance (Slot 01 Only) — {active_cls['name']}"
    )
    if not summary_df.empty:
      st.dataframe(
          summary_df[
              [
                  "roll_no",
                  "name",
                  "email",
                  "parent_email",
                  "attendance",
                  "shortfall",
                  "status",
              ]
          ],
          use_container_width=True,
          hide_index=True,
          column_config={
              "roll_no": "Roll No",
              "name": "Student Name",
              "email": "Student Email",
              "parent_email": "Parent Email",
              "attendance": st.column_config.NumberColumn(
                  "Overall %", format="%.1f%%"
              ),
              "shortfall": st.column_config.NumberColumn(
                  "Shortfall %", format="%.1f%%"
              ),
              "status": "Risk Tier",
          },
      )
    else:
      st.info("No students in this class yet. Add student info in **Slot 06**.")

# ------------------------------------------
# SLOT 02: PERSONAL NOTIFICATION SEND EMAIL
# ------------------------------------------
elif st.session_state.current_view == "slot_2":
  render_quick_class_switcher(active_cls, key_prefix="slot2")
  classes_map: dict[str, dict] = st.session_state.classes
  all_class_ids = list(classes_map.keys())
  today_ist_str = str(ist_today())

  with st.container(border=True):
    st.subheader("Personal Notification Send Email")

    recipient_scope = st.radio(
        "Select Recipient Scope",
        options=[
            "Individual Student(s) in Active Class",
            "Separate Class(es) / All Classes",
        ],
        horizontal=True,
        key="slot2_recipient_scope",
    )

    target_pairs: list[tuple[dict, dict]] = []
    scope_label = ""

    if recipient_scope == "Individual Student(s) in Active Class":
      stud_list = [
          s for s in (active_cls.get("students") or []) if isinstance(s, dict)
      ]
      if not stud_list:
        st.warning(
            f"No students in **{active_cls['name']}**. Add students in **Slot"
            " 06** first."
        )
      else:
        stud_indices = list(range(len(stud_list)))
        selected_indices = st.multiselect(
            f"Choose Student(s) from {active_cls['name']}",
            options=stud_indices,
            default=[0] if stud_indices else [],
            format_func=lambda i: (
                f"Roll {stud_list[i].get('roll_no', i + 101)} •"
                f" {stud_list[i].get('name', 'Student')}"
                f" (Student: {stud_list[i].get('email', '—')} | Parent:"
                f" {stud_list[i].get('parent_email', '—')})"
            ),
            key=f"slot2_indiv_students_{active_cls['id']}",
        )
        target_pairs = [(active_cls, stud_list[i]) for i in selected_indices]
        scope_label = f"Personal Mail ({len(target_pairs)} student(s))"
    else:
      notice_sel_key = "slot2_selected_class_ids"
      if notice_sel_key not in st.session_state:
        st.session_state[notice_sel_key] = [active_cls["id"]]
      else:
        filtered_ids = [
            cid
            for cid in st.session_state[notice_sel_key]
            if cid in classes_map
        ]
        if filtered_ids != st.session_state[notice_sel_key]:
          st.session_state[notice_sel_key] = filtered_ids
        if not st.session_state[notice_sel_key] and all_class_ids:
          st.session_state[notice_sel_key] = [active_cls["id"]]

      def _select_all_classes_slot2() -> None:
        st.session_state[notice_sel_key] = list(st.session_state.classes.keys())

      def _select_active_class_slot2() -> None:
        st.session_state[notice_sel_key] = [st.session_state.active_class_id]

      sc_col1, sc_col2, sc_col3 = st.columns(
          [2.4, 1.0, 1.0], vertical_alignment="bottom"
      )
      with sc_col1:
        chosen_class_ids = st.multiselect(
            "Target Class(es)",
            options=all_class_ids,
            format_func=lambda cid: (
                f"{classes_map[cid]['name']}"
                f" ({len(classes_map[cid].get('students') or [])} students)"
            ),
            key=notice_sel_key,
        )
      with sc_col2:
        st.button(
            "All Classes",
            key="slot2_select_all_btn",
            on_click=_select_all_classes_slot2,
            use_container_width=True,
        )
      with sc_col3:
        st.button(
            "Active Class",
            key="slot2_active_only_btn",
            on_click=_select_active_class_slot2,
            use_container_width=True,
        )

      selected_class_objs = [
          classes_map[cid] for cid in chosen_class_ids if cid in classes_map
      ]
      for c_obj in selected_class_objs:
        for st_item in c_obj.get("students") or []:
          if isinstance(st_item, dict):
            target_pairs.append((c_obj, st_item))

      scope_label = (
          "All-Class Notice"
          if len(selected_class_objs) > 1
          else "Class Notice"
      )

    p_btn_col, p_chk_col, p_info_col = st.columns(
        [1.35, 1.45, 2.0], vertical_alignment="center"
    )
    with p_btn_col:
      btn_lbl = (
          "Parent Included"
          if st.session_state.include_parent_in_personal
          else "Include Parent"
      )
      if st.button(
          btn_lbl,
          key="slot2_toggle_include_parent_btn",
          type=(
              "primary"
              if st.session_state.include_parent_in_personal
              else "secondary"
          ),
          use_container_width=True,
      ):
        st.session_state.include_parent_in_personal = (
            not st.session_state.include_parent_in_personal
        )
        st.rerun()
    with p_chk_col:
      inc_parent_val = st.checkbox(
          "Send separate Parent Email",
          value=bool(st.session_state.include_parent_in_personal),
          key="slot2_include_parent_chk",
      )
      if inc_parent_val != st.session_state.include_parent_in_personal:
        st.session_state.include_parent_in_personal = inc_parent_val
        st.rerun()

    include_parent_active = bool(st.session_state.include_parent_in_personal)

    deliverable_addresses: list[dict] = []
    for idx, (c, s) in enumerate(target_pairs):
      c_name = c["name"]
      r_no = str(s.get("roll_no", idx + 101)).strip()
      s_nm = str(s.get("name", "Student")).strip()
      s_em = str(s.get("email") or "").strip()
      p_em = str(s.get("parent_email") or "").strip()
      if is_valid_email(s_em):
        deliverable_addresses.append({
            "Class": c_name,
            "Roll No": r_no,
            "Student Name": s_nm,
            "Recipient Type": "Student (Dear " + s_nm + ")",
            "Email": s_em,
        })
      if include_parent_active and is_valid_email(p_em):
        deliverable_addresses.append({
            "Class": c_name,
            "Roll No": r_no,
            "Student Name": s_nm,
            "Recipient Type": "Parent (Dear Parent of " + s_nm + ")",
            "Email": p_em,
        })

    with p_info_col:
      st.info(
          f"Selected Students: **{len(target_pairs)}** • Outgoing Emails:"
          f" **{len(deliverable_addresses)}**"
          + (
              " *(Student + Separate Parent Mails)*"
              if include_parent_active
              else " *(Student Mails Only)*"
          )
      )

    with st.expander("Preview Outgoing Recipients", expanded=False):
      if deliverable_addresses:
        st.dataframe(
            pd.DataFrame(deliverable_addresses),
            use_container_width=True,
            hide_index=True,
        )
      else:
        st.warning("No valid recipient email addresses in current selection.")

    preset_choice = st.selectbox(
        "Quick Message Preset (Auto-fills Student & Parent Editors)",
        options=list(PERSONAL_PRESETS.keys()),
        key="slot2_preset_select",
    )
    preset_cfg = PERSONAL_PRESETS[preset_choice]

    st.caption(
        "Placeholders available in both editors: `{name}` (Student Name),"
        " `{class_name}`, `{roll_no}`, `{date}`."
    )

    if include_parent_active:
      ed_col_student, ed_col_parent = st.columns(2, gap="large")
    else:
      ed_col_student = st.container()
      ed_col_parent = None

    with ed_col_student:
      with st.container(border=True):
        st.markdown("#### Student Email Editor (`Dear {name}`)")
        st.caption("Sent to each selected student's **Student Email**.")
        student_subject = st.text_input(
            "Student Email Subject",
            value=preset_cfg["student_subject"].format(
                name="{name}",
                class_name=active_cls["name"],
                date=today_ist_str,
            ),
            key=f"slot2_student_subj_{preset_choice}",
        )
        student_body = st.text_area(
            "Student Email Message",
            value=preset_cfg["student_body"],
            height=180,
            key=f"slot2_student_body_{preset_choice}",
        )

    if include_parent_active and ed_col_parent is not None:
      with ed_col_parent:
        with st.container(border=True):
          st.markdown("#### Parent Email Editor (`Dear Parent of {name}`)")
          st.caption("Sent to each selected student's **Parent Email**.")
          parent_subject = st.text_input(
              "Parent Email Subject",
              value=preset_cfg["parent_subject"].format(
                  name="{name}",
                  class_name=active_cls["name"],
                  date=today_ist_str,
              ),
              key=f"slot2_parent_subj_{preset_choice}",
          )
          parent_body = st.text_area(
              "Parent Email Message",
              value=preset_cfg["parent_body"],
              height=180,
              key=f"slot2_parent_body_{preset_choice}",
          )
    else:
      parent_subject = preset_cfg["parent_subject"].format(
          name="{name}",
          class_name=active_cls["name"],
          date=today_ist_str,
      )
      parent_body = preset_cfg["parent_body"]

    sample_student = (
        target_pairs[0][1]
        if target_pairs
        else {"name": "Aadarsh Patil", "roll_no": "101"}
    )
    sample_cls_name = (
        target_pairs[0][0]["name"] if target_pairs else active_cls["name"]
    )
    sample_rep = {
        "name": str(sample_student.get("name", "Student")).strip(),
        "roll_no": str(sample_student.get("roll_no", "101")).strip(),
        "class_name": sample_cls_name,
        "date": today_ist_str,
    }

    def _preview_fill(txt: str) -> str:
      out = str(txt)
      for k, v in sample_rep.items():
        out = out.replace(f"{{{k}}}", v)
      return out

    with st.expander(
        f"Live Rendered Preview (Sample: {sample_rep['name']})",
        expanded=False,
    ):
      if include_parent_active:
        pv1, pv2 = st.columns(2, gap="large")
        with pv1:
          st.markdown("**Student Version (`Dear " + sample_rep["name"] + "`):**")
          st.markdown(f"*Subject:* {_preview_fill(student_subject)}")
          st.text(_preview_fill(student_body))
        with pv2:
          st.markdown(
              "**Parent Version (`Dear Parent of "
              + sample_rep["name"]
              + "`):**"
          )
          st.markdown(f"*Subject:* {_preview_fill(parent_subject)}")
          st.text(_preview_fill(parent_body))
      else:
        st.markdown("**Student Version (`Dear " + sample_rep["name"] + "`):**")
        st.markdown(f"*Subject:* {_preview_fill(student_subject)}")
        st.text(_preview_fill(student_body))

    if st.button(
        "Send Personal Notification"
        f" ({len(deliverable_addresses)} email(s))",
        type="primary",
        key="slot2_send_personal_btn",
        disabled=(len(deliverable_addresses) == 0),
        use_container_width=True,
    ):
      if not student_subject.strip() or not student_body.strip():
        st.warning("Please enter both Student Email Subject and Message.")
      elif include_parent_active and (
          not parent_subject.strip() or not parent_body.strip()
      ):
        st.warning("Please enter both Parent Email Subject and Message.")
      else:
        with st.spinner(
            "Sending personal notification"
            f" ({len(deliverable_addresses)} email(s))..."
        ):
          ok, fail, errs = send_personal_notification_emails(
              student_subject=student_subject.strip(),
              student_body=student_body.strip(),
              parent_subject=parent_subject.strip(),
              parent_body=parent_body.strip(),
              target_pairs=target_pairs,
              include_parent=include_parent_active,
              trigger_label=scope_label,
          )
        if ok > 0:
          st.success(
              f"Sent personal notification to {ok} recipient(s) ({fail}"
              " skipped/failed)."
          )
        else:
          st.error(f"Could not send email ({fail} failed).")
        for err_msg in errs[:8]:
          st.warning(err_msg)

# ------------------------------------------
# SLOT 03: SCHEDULED REMINDERS (EXACT IST DATE & TIME)
# ------------------------------------------
elif st.session_state.current_view == "slot_6":
  render_quick_class_switcher(active_cls, key_prefix="slot6")
  classes_map: dict[str, dict] = st.session_state.classes
  all_class_ids = list(classes_map.keys())
  now_ist = ist_now()
  today_ist = now_ist.date()
  default_rem_time = time(now_ist.hour, now_ist.minute)

  with st.container(border=True):
    st.subheader("Create Scheduled Reminder (Exact IST Date & Time)")
    st.caption(
        "Set a reminder for a specific **IST Date & Time** and choose"
        " **Specific Class(es)** or **Total Classes (All Classes)**. When that"
        " IST timestamp arrives, a notification email goes to you (**"
        + st.session_state.teacher_email
        + "**) and reminder emails go to students."
    )

    r_top1, r_top2, r_top3 = st.columns(
        [1.45, 0.95, 0.95], vertical_alignment="bottom"
    )
    with r_top1:
      rem_title = st.text_input(
          "Reminder Title *",
          placeholder="e.g., Internal Practical Exam / Project Submission",
          key="slot6_rem_title",
      )
    with r_top2:
      rem_date = st.date_input(
          "Reminder Date (IST) *",
          value=today_ist,
          key="slot6_rem_date",
      )
    with r_top3:
      rem_time = st.time_input(
          "Reminder Time (IST) *",
          value=default_rem_time,
          key="slot6_rem_time",
      )

    rem_time_str = rem_time.strftime("%H:%M")
    target_rem_dt = datetime(
        rem_date.year,
        rem_date.month,
        rem_date.day,
        rem_time.hour,
        rem_time.minute,
        tzinfo=IST_TZ,
    )

    rem_scope = st.radio(
        "Target Class Scope",
        options=["Specific Class(es)", "Total Classes (All Classes)"],
        horizontal=True,
        key="slot6_rem_scope",
    )

    if rem_scope == "Total Classes (All Classes)":
      chosen_rem_cids = all_class_ids
      total_rem_students = sum(
          len(classes_map[cid].get("students") or []) for cid in chosen_rem_cids
      )
      st.info(
          f"Applies to **Total Classes ({len(chosen_rem_cids)} class(es))**"
          f" covering **{total_rem_students}** total student(s) at"
          f" **{rem_date} {rem_time_str} IST**."
      )
    else:
      chosen_rem_cids = st.multiselect(
          "Choose Specific Class(es)",
          options=all_class_ids,
          default=(
              [active_cls["id"]] if active_cls["id"] in all_class_ids else []
          ),
          format_func=lambda cid: (
              f"{classes_map[cid]['name']}"
              f" ({len(classes_map[cid].get('students') or [])} students)"
          ),
          key="slot6_rem_specific_classes",
      )
      spec_students = sum(
          len(classes_map[cid].get("students") or [])
          for cid in chosen_rem_cids
          if cid in classes_map
      )
      st.info(
          f"Applies to **{len(chosen_rem_cids)} selected class(es)** covering"
          f" **{spec_students}** student(s) at **{rem_date} {rem_time_str}"
          " IST**."
      )

    ed_s_col, ed_t_col = st.columns(2, gap="large")
    with ed_s_col:
      with st.container(border=True):
        st.markdown("#### Student Reminder Email (`Dear {name}`)")
        st.caption(
            "Placeholders: `{name}`, `{class_name}`, `{roll_no}`, `{title}`,"
            " `{reminder_date}`, `{reminder_time}`"
        )
        rem_stud_subj = st.text_input(
            "Student Reminder Subject",
            value=(
                "Reminder: {title} — {class_name} ({reminder_date}"
                " {reminder_time} IST)"
            ),
            key="slot6_stud_subj",
        )
        rem_stud_body = st.text_area(
            "Student Reminder Message",
            value=(
                "Dear {name},\n\n"
                "This is an automated reminder for {class_name} (Roll No:"
                " {roll_no}) regarding:\n"
                "- Event / Task: {title}\n"
                "- Scheduled Date & Time: {reminder_date} at {reminder_time}"
                " IST\n\n"
                "Please be prepared on time.\n\n"
                "Regards,\nClass Teacher"
            ),
            height=165,
            key="slot6_stud_body",
        )

    with ed_t_col:
      with st.container(border=True):
        st.markdown("#### Teacher Notification Email")
        st.caption(
            "Placeholders: `{title}`, `{reminder_date}`, `{reminder_time}`,"
            " `{classes_summary}`, `{student_count}`"
        )
        rem_teach_subj = st.text_input(
            "Teacher Notification Subject",
            value=(
                "Teacher Reminder Due: {title} ({reminder_date}"
                " {reminder_time} IST)"
            ),
            key="slot6_teach_subj",
        )
        rem_teach_body = st.text_area(
            "Teacher Notification Message",
            value=(
                "Hello Teacher,\n\n"
                "Your scheduled reminder '{title}' for {classes_summary} is"
                " due now ({reminder_date} {reminder_time} IST).\n"
                "Student reminder emails have been sent to {student_count}"
                " student(s).\n\n"
                "Regards,\nAttendFlow Studio"
            ),
            height=165,
            key="slot6_teach_body",
        )

    if st.button(
        "Save Scheduled Reminder",
        type="primary",
        key="slot6_save_rem_btn",
        use_container_width=True,
    ):
      if not rem_title.strip():
        st.warning("Please enter a Reminder Title.")
      elif not chosen_rem_cids:
        st.warning("Please select at least one class.")
      elif not rem_stud_subj.strip() or not rem_stud_body.strip():
        st.warning("Please enter Student Reminder Subject and Message.")
      elif not rem_teach_subj.strip() or not rem_teach_body.strip():
        st.warning("Please enter Teacher Notification Subject and Message.")
      else:
        rem_id = f"rem_{int(ist_now().timestamp() * 1000)}"
        new_rem = {
            "id": rem_id,
            "title": rem_title.strip(),
            "reminder_date": str(rem_date),
            "reminder_time": rem_time_str,
            "scope_mode": rem_scope,
            "class_ids": list(chosen_rem_cids),
            "class_names": (
                "Total Classes ("
                + ", ".join(classes_map[c]["name"] for c in chosen_rem_cids)
                + ")"
                if rem_scope == "Total Classes (All Classes)"
                else ", ".join(classes_map[c]["name"] for c in chosen_rem_cids)
            ),
            "student_subject": rem_stud_subj.strip(),
            "student_body": rem_stud_body.strip(),
            "teacher_subject": rem_teach_subj.strip(),
            "teacher_body": rem_teach_body.strip(),
            "status": "Scheduled",
            "created_at": ist_now().strftime("%Y-%m-%d %H:%M IST"),
            "sent_at": "",
            "last_result": f"Waiting for {rem_date} {rem_time_str} IST",
        }
        st.session_state.scheduled_reminders.insert(0, new_rem)

        if target_rem_dt <= ist_now():
          with st.spinner(
              "Scheduled IST time has arrived — notifying teacher & sending"
              " student reminders..."
          ):
            ok, fail, t_ok, errs = execute_reminder_dispatch(
                new_rem,
                trigger_reason=f"Due Time ({rem_date} {rem_time_str} IST)",
            )
          new_rem["status"] = "Sent"
          new_rem["sent_at"] = ist_now().strftime("%Y-%m-%d %H:%M IST")
          new_rem["last_result"] = (
              f"Teacher Notified: {'Yes' if t_ok else 'No'} | Students Sent:"
              f" {ok}, Failed: {fail}"
          )
          save_persistent_data()
          st.success(
              f"Reminder '{rem_title.strip()}' triggered! Teacher notified:"
              f" {'Yes' if t_ok else 'No'} • Sent {ok} student reminder(s)"
              f" ({fail} failed)."
          )
          for e in errs[:5]:
            st.warning(e)
        else:
          save_persistent_data()
          st.success(
              f"Scheduled reminder '{rem_title.strip()}' for **{rem_date}"
              f" {rem_time_str} IST** ({new_rem['class_names']})."
          )
        st.rerun()

  with st.container(border=True):
    hdr_c1, hdr_c2 = st.columns([2.5, 1.1], vertical_alignment="center")
    with hdr_c1:
      st.subheader("Scheduled & Sent Reminders")
    with hdr_c2:
      if st.button(
          "Check Due Reminders Now",
          key="slot6_check_due_now_btn",
          use_container_width=True,
      ):
        triggered_msgs = process_due_scheduled_reminders()
        if triggered_msgs:
          for m in triggered_msgs:
            st.success(m)
        else:
          st.info(
              f"No reminders due at or before {ist_now().strftime('%Y-%m-%d %H:%M IST')}."
          )

    reminders_list = [
        r
        for r in st.session_state.get("scheduled_reminders", [])
        if isinstance(r, dict)
    ]

    if not reminders_list:
      st.info(
          "No reminders scheduled yet. Use the form above to schedule a"
          " reminder for a specific IST date and time."
      )
    else:
      rem_df = pd.DataFrame([
          {
              "Reminder Date": r.get("reminder_date", ""),
              "Time (IST)": r.get("reminder_time", "09:00"),
              "Title": r.get("title", ""),
              "Scope": r.get("scope_mode", ""),
              "Target Classes": r.get("class_names", ""),
              "Status": r.get("status", "Scheduled"),
              "Delivery Summary": r.get("last_result", ""),
          }
          for r in reminders_list
      ])
      st.dataframe(rem_df, use_container_width=True, hide_index=True)

      st.divider()
      st.caption("Manage Individual Reminders (Send Now or Delete):")
      for idx, r_item in enumerate(reminders_list):
        rc1, rc2, rc3 = st.columns([2.6, 1.0, 0.8], vertical_alignment="center")
        with rc1:
          st.markdown(
              f"**{r_item.get('title', 'Reminder')}** —"
              f" `{r_item.get('reminder_date', '')}"
              f" {r_item.get('reminder_time', '09:00')} IST` •"
              f" *{r_item.get('class_names', '')}* ({r_item.get('status', 'Scheduled')})"
          )
        with rc2:
          if st.button(
              "Send Now",
              key=f"slot6_send_now_{r_item.get('id', idx)}",
              use_container_width=True,
          ):
            with st.spinner("Sending teacher notification & student reminders..."):
              ok, fail, t_ok, errs = execute_reminder_dispatch(
                  r_item, trigger_reason="Manual Reminder Trigger"
              )
            r_item["status"] = "Sent"
            r_item["sent_at"] = ist_now().strftime("%Y-%m-%d %H:%M IST")
            r_item["last_result"] = (
                f"Teacher Notified: {'Yes' if t_ok else 'No'} | Students Sent:"
                f" {ok}, Failed: {fail}"
            )
            save_persistent_data()
            st.success(
                f"Sent '{r_item.get('title')}' — Teacher notified:"
                f" {'Yes' if t_ok else 'No'} • Students sent: {ok} ({fail}"
                " failed)."
            )
            for e in errs[:5]:
              st.warning(e)
            st.rerun()
        with rc3:
          if st.button(
              "Delete",
              key=f"slot6_del_rem_{r_item.get('id', idx)}",
              use_container_width=True,
          ):
            st.session_state.scheduled_reminders.pop(idx)
            save_persistent_data()
            st.rerun()

# ------------------------------------------
# SLOT 04: SUBJECT PERFORMANCE & DEFAULTERS (WITH DEFAULT TUT / TH / PR & RING CARDS)
# ------------------------------------------
elif st.session_state.current_view == "slot_7":
  render_quick_class_switcher(active_cls, key_prefix="slot7")
  class_subjects: list[str] = active_cls.setdefault("subjects", [])
  for def_col in DEFAULT_OVERALL_BREAKDOWN_COLS:
    norm_d = normalize_subject_name(def_col)
    if norm_d and norm_d.lower() not in {
        str(x).strip().lower() for x in class_subjects
    }:
      class_subjects.insert(0, norm_d)

  current_subj = normalize_subject_name(
      st.session_state.get("slot7_selected_subject", "")
  )
  if current_subj and current_subj.lower() not in {
      str(x).strip().lower() for x in class_subjects
  }:
    current_subj = ""
  if not current_subj and class_subjects:
    current_subj = class_subjects[0]
  st.session_state.slot7_selected_subject = current_subj

  with st.container(border=True):
    st.subheader(f"Manage Class Subjects & Overall Breakdown — {active_cls['name']}")
    st.caption(
        "Default overall breakdown entries (**Overall TUT Att.**, **Overall TH"
        " Att.**, **Overall PR Att.**) are included automatically alongside"
        " all subject columns."
    )

    sm_col1, sm_col2, sm_col3 = st.columns(
        [1.7, 0.85, 1.75], vertical_alignment="bottom"
    )
    with sm_col1:
      new_subj_input = st.text_input(
          "New Subject Name",
          placeholder="e.g., ES26101-LA or Data Structures",
          key=f"slot7_new_subj_input_{active_cls['id']}",
      )
    with sm_col2:
      if st.button(
          "Add Subject",
          type="primary",
          key=f"slot7_add_subj_btn_{active_cls['id']}",
          use_container_width=True,
      ):
        ok_add, msg_add = add_subject_to_class(active_cls, new_subj_input)
        if ok_add:
          st.session_state.slot7_selected_subject = normalize_subject_name(
              new_subj_input
          )
          save_persistent_data()
          st.success(msg_add)
          st.rerun()
        else:
          st.warning(msg_add)

    with sm_col3:
      if class_subjects:
        del_col1, del_col2 = st.columns(
            [1.6, 0.85], vertical_alignment="bottom"
        )
        with del_col1:
          subj_to_delete = st.selectbox(
              "Remove Subject",
              options=class_subjects,
              key=f"slot7_del_subj_select_{active_cls['id']}",
          )
        with del_col2:
          if st.button(
              "Delete",
              key=f"slot7_del_subj_btn_{active_cls['id']}",
              use_container_width=True,
          ):
            ok_del, msg_del = delete_subject_from_class(
                active_cls, subj_to_delete
            )
            if ok_del:
              if (
                  st.session_state.slot7_selected_subject.lower()
                  == str(subj_to_delete).strip().lower()
              ):
                st.session_state.slot7_selected_subject = (
                    active_cls["subjects"][0] if active_cls["subjects"] else ""
                )
              save_persistent_data()
              st.success(msg_del)
              st.rerun()
            else:
              st.warning(msg_del)
      else:
        st.info("No subjects configured yet for this class.")

  with st.container(border=True):
    st.subheader("Subject & Overall Breakdown Ring Cards")
    st.caption(
        "Click any circular ring card button below to inspect defaulters and"
        " upload or clear attendance for that item[cite: 1]."
    )

    if not class_subjects:
      st.info(
          f"Add at least one subject above for **{active_cls['name']}** to see"
          " ring cards."
      )
    else:
      cols_per_row = min(4, max(1, len(class_subjects)))
      for row_start in range(0, len(class_subjects), cols_per_row):
        row_subjs = class_subjects[row_start : row_start + cols_per_row]
        grid_cols = st.columns(cols_per_row, gap="medium")
        for idx_in_row, s_name in enumerate(row_subjs):
          s_df = compute_subject_summary(
              class_students, s_name, threshold=class_threshold
          )
          s_defs = (
              s_df[s_df["status"] == "Defaulter"]
              if not s_df.empty
              else pd.DataFrame()
          )
          s_calc = int(s_df["has_attendance"].sum()) if not s_df.empty else 0
          avg_pct = (
              float(s_df[s_df["has_attendance"]]["attendance"].mean())
              if s_calc > 0
              else 0.0
          )
          avg_pres = (
              float(s_df[s_df["has_attendance"]]["present_units"].mean())
              if s_calc > 0
              else 0.0
          )
          avg_tot = (
              float(s_df[s_df["has_attendance"]]["total_units"].mean())
              if s_calc > 0
              else 0.0
          )
          is_selected = (
              s_name.strip().lower() == current_subj.strip().lower()
          )
          badge_txt = (
              f"{len(s_defs)} Defaulter(s)"
              if len(s_defs) > 0
              else (f"Avg {s_calc} Marked" if s_calc > 0 else "No Data")
          )

          with grid_cols[idx_in_row]:
            st.markdown(
                render_ring_attendance_card_html(
                    title_top=s_name,
                    pct=avg_pct,
                    present_val=round(avg_pres, 1),
                    total_val=round(avg_tot, 1),
                    badge_label=badge_txt,
                    threshold=class_threshold,
                ),
                unsafe_allow_html=True,
            )
            if st.button(
                f"View {s_name}",
                type="primary" if is_selected else "secondary",
                key=f"slot7_pick_subj_{active_cls['id']}_{row_start + idx_in_row}",
                use_container_width=True,
            ):
              st.session_state.slot7_selected_subject = s_name
              st.rerun()

  active_subject = normalize_subject_name(
      st.session_state.get("slot7_selected_subject", "")
  )
  if active_subject:
    with st.container(border=True):
      st.subheader(
          f"Upload Attendance Sheet — {active_subject} ({active_cls['name']})"
      )
      st.caption(
          "Supports your teacher's Excel/CSV format: parses all subject"
          " columns and **Overall TUT Att.** / **Overall TH Att.** /"
          " **Overall PR Att.** into the Subject slot, while routing the"
          " final column to **Overall Total (Slot 01)**."
      )

      subj_up_files = st.file_uploader(
          f"Upload Attendance File(s) for {active_subject} (.csv or .xlsx)",
          type=["csv", "xlsx"],
          accept_multiple_files=True,
          key=f"slot7_subj_uploader_{active_cls['id']}_{active_subject}",
      )

      btn_calc_col, btn_clr_col = st.columns([2.2, 1.0])
      with btn_calc_col:
        calc_clicked = st.button(
            f"Import & Calculate ({len(subj_up_files or [])} File(s))",
            type="primary",
            key=f"slot7_calc_subj_btn_{active_cls['id']}_{active_subject}",
            disabled=(not subj_up_files),
            use_container_width=True,
        )
      with btn_clr_col:
        if st.button(
            f"Clear {active_subject} %",
            key=f"slot7_clear_subj_btn_{active_cls['id']}_{active_subject}",
            use_container_width=True,
        ):
          clear_subject_attendance(active_cls, active_subject)
          st.rerun()

      if calc_clicked:
        f_ok, s_ok, s_errs = process_uploaded_attendance_files(
            active_cls, list(subj_up_files or [])
        )
        for e_msg in s_errs:
          st.warning(e_msg)
        if s_ok > 0:
          save_persistent_data()
          st.session_state.last_banner_msg = (
              f"[{active_cls['name']}] Processed {f_ok} file(s) for {s_ok}"
              " student(s) — Subjects & TUT/TH/PR updated in Subject slot;"
              " Overall Total updated in Slot 01."
          )
          st.rerun()
        elif not s_errs:
          st.warning("No valid attendance rows found in uploaded files.")

    subj_summary_df = compute_subject_summary(
        class_students, active_subject, threshold=class_threshold
    )
    subj_defaulters_df = (
        subj_summary_df[subj_summary_df["status"] == "Defaulter"].copy()
        if not subj_summary_df.empty
        else pd.DataFrame()
    )

    with st.container(border=True):
      st.subheader(
          f"{active_subject} Defaulters (< {class_threshold}%) —"
          f" {active_cls['name']}"
      )
      subj_marked_cnt = (
          int(subj_summary_df["has_attendance"].sum())
          if not subj_summary_df.empty
          else 0
      )

      if subj_summary_df.empty or subj_marked_cnt == 0:
        st.info(
            f"No attendance uploaded for **{active_subject}** in"
            f" **{active_cls['name']}** yet."
        )
      elif subj_defaulters_df.empty:
        st.success(
            f"No defaulters in **{active_subject}**! All tracked students"
            f" meet or exceed {class_threshold}%."
        )
      else:
        st.dataframe(
            subj_defaulters_df[
                [
                    "roll_no",
                    "name",
                    "email",
                    "parent_email",
                    "present_units",
                    "total_units",
                    "attendance",
                    "shortfall",
                    "recovery_classes",
                ]
            ],
            use_container_width=True,
            hide_index=True,
            column_config={
                "roll_no": "Roll No",
                "name": "Student Name",
                "email": "Student Email",
                "parent_email": "Parent Email",
                "present_units": st.column_config.NumberColumn(
                    "Present", format="%.1f"
                ),
                "total_units": st.column_config.NumberColumn(
                    "Total", format="%.1f"
                ),
                "attendance": st.column_config.NumberColumn(
                    f"{active_subject} %", format="%.1f%%"
                ),
                "shortfall": st.column_config.NumberColumn(
                    "Shortfall %", format="%.1f%%"
                ),
                "recovery_classes": st.column_config.NumberColumn(
                    "Est. Classes Needed", format="%d"
                ),
            },
        )

        inc_par_subj = st.checkbox(
            "Also send separate Parent Email ('Dear Parent of {name}') for"
            f" {active_subject} defaulters",
            value=bool(st.session_state.slot7_include_parent_alert),
            key=f"slot7_inc_parent_chk_{active_cls['id']}_{active_subject}",
        )
        if inc_par_subj != st.session_state.slot7_include_parent_alert:
          st.session_state.slot7_include_parent_alert = inc_par_subj
          save_persistent_data()

        with st.expander(
            f"Edit {active_subject} Defaulter Email Templates", expanded=False
        ):
          st.caption(
              "Placeholders: `{name}`, `{subject_name}`, `{class_name}`,"
              " `{roll_no}`, `{attendance}`, `{threshold}`, `{date}`."
          )
          et1, et2 = st.columns(2, gap="large")
          with et1:
            s7_stud_subj = st.text_input(
                "Student Subject",
                value=st.session_state.subject_student_subject_template,
                key=f"slot7_stud_subj_{active_cls['id']}_{active_subject}",
            )
            s7_stud_body = st.text_area(
                "Student Message",
                value=st.session_state.subject_student_body_template,
                height=135,
                key=f"slot7_stud_body_{active_cls['id']}_{active_subject}",
            )
          with et2:
            s7_par_subj = st.text_input(
                "Parent Subject",
                value=st.session_state.subject_parent_subject_template,
                key=f"slot7_par_subj_{active_cls['id']}_{active_subject}",
                disabled=not inc_par_subj,
            )
            s7_par_body = st.text_area(
                "Parent Message",
                value=st.session_state.subject_parent_body_template,
                height=135,
                key=f"slot7_par_body_{active_cls['id']}_{active_subject}",
                disabled=not inc_par_subj,
            )

        d_col1, d_col2 = st.columns(2)
        with d_col1:
          st.download_button(
              f"Download {active_subject} Defaulters (CSV)",
              data=subj_defaulters_df[
                  [
                      "roll_no",
                      "name",
                      "email",
                      "parent_email",
                      "present_units",
                      "total_units",
                      "attendance",
                      "shortfall",
                      "recovery_classes",
                      "status",
                  ]
              ]
              .to_csv(index=False)
              .encode("utf-8"),
              file_name=(
                  f"{active_cls['id']}_{active_subject.lower().replace(' ', '_')}_defaulters_{ist_today()}.csv"
              ),
              mime="text/csv",
              key=f"slot7_dl_defs_{active_cls['id']}_{active_subject}",
              use_container_width=True,
          )
        with d_col2:
          if st.button(
              f"Send {active_subject} Alert to"
              f" {len(subj_defaulters_df)} Defaulter(s)",
              type="primary",
              key=f"slot7_send_defs_btn_{active_cls['id']}_{active_subject}",
              use_container_width=True,
          ):
            st.session_state.subject_student_subject_template = s7_stud_subj
            st.session_state.subject_student_body_template = s7_stud_body
            st.session_state.subject_parent_subject_template = s7_par_subj
            st.session_state.subject_parent_body_template = s7_par_body
            with st.spinner(
                f"Sending {active_subject} low-attendance alerts..."
            ):
              ok, fail, send_errs = dispatch_subject_defaulter_emails(
                  defaulters_df=subj_defaulters_df,
                  subject_name=active_subject,
                  class_obj=active_cls,
                  include_parent=inc_par_subj,
                  student_subj_tpl=s7_stud_subj,
                  student_body_tpl=s7_stud_body,
                  parent_subj_tpl=s7_par_subj,
                  parent_body_tpl=s7_par_body,
              )
            st.success(f"Sent {ok} {active_subject} alert email(s), {fail} failed.")
            for s_err in send_errs[:5]:
              st.error(s_err)

    with st.container(border=True):
      st.subheader(
          f"All Students Breakdown — {active_subject} ({active_cls['name']})"
      )
      if not subj_summary_df.empty:
        st.dataframe(
            subj_summary_df[
                [
                    "roll_no",
                    "name",
                    "present_units",
                    "total_units",
                    "attendance",
                    "shortfall",
                    "status",
                ]
            ],
            use_container_width=True,
            hide_index=True,
            column_config={
                "roll_no": "Roll No",
                "name": "Student Name",
                "present_units": st.column_config.NumberColumn(
                    "Present", format="%.1f"
                ),
                "total_units": st.column_config.NumberColumn(
                    "Total", format="%.1f"
                ),
                "attendance": st.column_config.NumberColumn(
                    f"{active_subject} %", format="%.1f%%"
                ),
                "shortfall": st.column_config.NumberColumn(
                    "Shortfall %", format="%.1f%%"
                ),
                "status": "Status",
            },
        )
      else:
        st.info("No students in this class yet. Add students in **Slot 06**.")

# ------------------------------------------
# SLOT 05: TRACE EMAILS
# ------------------------------------------
elif st.session_state.current_view == "slot_4":
  render_quick_class_switcher(active_cls, key_prefix="slot4")
  history_list = [
      h for h in st.session_state.dispatch_history if isinstance(h, dict)
  ]

  with st.container(border=True):
    st.subheader("Trace Emails — Delivery Log & Audit")

    if not history_list:
      st.info(
          "No emails traced yet. Dispatches from **Slot 01**, **Slot 02**, **Slot"
          " 03**, and **Slot 04** appear here automatically."
      )
    else:
      hist_df = pd.DataFrame(history_list)
      if "mail_type" not in hist_df.columns:
        hist_df["mail_type"] = "Attendance Alert"

      total_sent = int(hist_df["sent"].fillna(0).sum())
      total_failed = int(hist_df["failed"].fillna(0).sum())
      alert_dispatches = int(
          (hist_df["mail_type"] == "Attendance Alert").sum()
      )
      personal_dispatches = int(
          (hist_df["mail_type"] == "Personal Notification").sum()
      )
      reminder_dispatches = int(
          (hist_df["mail_type"] == "Scheduled Reminder").sum()
      )

      t1, t2, t3, t4, t5 = st.columns(5)
      t1.metric("Emails Delivered", total_sent)
      t2.metric("Failed / Skipped", total_failed)
      t3.metric("Alert Batches", alert_dispatches)
      t4.metric("Personal Batches", personal_dispatches)
      t5.metric("Reminder Batches", reminder_dispatches)

      st.divider()
      f1, f2 = st.columns(2)
      with f1:
        class_options = ["All Classes"] + sorted(
            hist_df["class_name"].dropna().astype(str).unique().tolist()
        )
        sel_class_filter = st.selectbox(
            "Filter by Class", options=class_options, key="trace_class_filter"
        )
      with f2:
        type_options = ["All Mail Types"] + sorted(
            hist_df["mail_type"].dropna().astype(str).unique().tolist()
        )
        sel_type_filter = st.selectbox(
            "Filter by Mail Type", options=type_options, key="trace_type_filter"
        )

      filtered_hist = hist_df.copy()
      if sel_class_filter != "All Classes":
        filtered_hist = filtered_hist[
            filtered_hist["class_name"] == sel_class_filter
        ]
      if sel_type_filter != "All Mail Types":
        filtered_hist = filtered_hist[
            filtered_hist["mail_type"] == sel_type_filter
        ]

      display_cols = [
          c
          for c in [
              "timestamp",
              "mail_type",
              "class_name",
              "trigger",
              "cutoff",
              "sent",
              "failed",
              "recipients",
          ]
          if c in filtered_hist.columns
      ]
      st.dataframe(
          filtered_hist[display_cols],
          use_container_width=True,
          hide_index=True,
      )

      ex_col1, ex_col2 = st.columns([1.5, 1.0])
      with ex_col1:
        st.download_button(
            "Download Email Trace Log (CSV)",
            data=filtered_hist[display_cols].to_csv(index=False).encode("utf-8"),
            file_name=f"trace_emails_log_{ist_today()}.csv",
            mime="text/csv",
            key="download_trace_emails_csv_btn",
            use_container_width=True,
        )
      with ex_col2:
        if st.button(
            "Clear Trace History",
            key="clear_trace_history_btn",
            use_container_width=True,
        ):
          st.session_state.dispatch_history = []
          save_persistent_data()
          st.rerun()

# ------------------------------------------
# SLOT 06: ADDING STUDENT INFO
# ------------------------------------------
elif st.session_state.current_view == "slot_5":
  render_quick_class_switcher(active_cls, key_prefix="slot5")
  left_s, right_s = st.columns([1.15, 1.35], gap="large")
  with left_s:
    with st.container(border=True):
      st.subheader(f"Add Student to {active_cls['name']}")
      with st.form(
          f"add_student_form_{active_cls['id']}", clear_on_submit=True
      ):
        f_roll = st.text_input("Roll Number", placeholder="401")
        f_name = st.text_input("Student Name *", placeholder="Patil Omkar Yogesh")
        f_email = st.text_input(
            "Student Email ID *", placeholder="omkar.student@example.com"
        )
        f_parent_email = st.text_input(
            "Parent Email ID *", placeholder="omkar.parent@example.com"
        )
        f_phone = st.text_input(
            "Phone Number (for SMS / WhatsApp)",
            placeholder="9876543210 or +919876543210",
        )
        if st.form_submit_button("Add Student", type="primary"):
          if (
              not f_name.strip()
              or not f_email.strip()
              or not f_parent_email.strip()
          ):
            st.warning(
                "Student Name, Student Email ID, and Parent Email ID are"
                " required."
            )
          else:
            new_roll = f_roll.strip() or str(len(class_students) + 101)
            norm_p = (
                normalize_phone_e164(f_phone.strip())
                if f_phone.strip()
                else ""
            )
            active_cls.setdefault("students", []).append({
                "roll_no": new_roll,
                "name": f_name.strip(),
                "email": f_email.strip(),
                "parent_email": f_parent_email.strip(),
                "phone": norm_p,
                "present_units": 0.0,
                "total_units": 0.0,
                "attendance_pct": 0.0,
                "has_attendance": False,
                "subjects": {},
            })
            save_persistent_data()
            st.success(f"Added {f_name.strip()} to {active_cls['name']}.")
            st.rerun()

    with st.container(border=True):
      st.subheader("Bulk Upload Student Info (.csv / .xlsx)")
      st.caption(
          f"Upload a spreadsheet for **{active_cls['name']}** with `name`,"
          " `email`, `parent_email`, optional `phone`, and optional `roll_no`."
      )
      info_file = st.file_uploader(
          "Upload Student Info File (.csv or .xlsx)",
          type=["csv", "xlsx"],
          key=f"student_info_uploader_{active_cls['id']}",
      )
      info_mode = st.radio(
          "Import Mode",
          options=["Replace Class Roster", "Merge / Update by Roll No"],
          horizontal=True,
          key=f"info_import_mode_{active_cls['id']}",
      )

      if info_file is not None:
        info_sheet = None
        if (getattr(info_file, "name", "") or "").lower().endswith(".xlsx"):
          xl_info = pd.ExcelFile(info_file)
          info_sheet = (
              st.selectbox(
                  "Select Sheet (Student Info)",
                  xl_info.sheet_names,
                  key=f"info_sheet_sel_{active_cls['id']}",
              )
              if len(xl_info.sheet_names) > 1
              else xl_info.sheet_names[0]
          )

        if st.button(
            "Import Student Info",
            type="primary",
            key=f"import_student_info_btn_{active_cls['id']}",
            use_container_width=True,
        ):
          try:
            df_info = load_spreadsheet_dataframe(
                info_file, sheet_name=info_sheet
            )
            if not {"name", "email"}.issubset(set(df_info.columns)):
              st.error(
                  "Student Info file must include 'name' and 'email' columns"
                  " (plus 'parent_email')."
              )
            else:
              existing_by_roll = {
                  str(s.get("roll_no", "")).strip(): s
                  for s in active_cls.get("students", [])
              }
              parsed_students = []
              for idx, r in df_info.iterrows():
                name_v = (
                    "" if pd.isna(r.get("name")) else str(r["name"]).strip()
                )
                email_v = (
                    "" if pd.isna(r.get("email")) else str(r["email"]).strip()
                )
                p_email_v = (
                    ""
                    if "parent_email" not in df_info.columns
                    or pd.isna(r.get("parent_email"))
                    else str(r["parent_email"]).strip()
                )
                phone_v = (
                    ""
                    if "phone" not in df_info.columns
                    or pd.isna(r.get("phone"))
                    else normalize_phone_e164(str(r["phone"]).strip())
                )
                roll_v = (
                    str(idx + 101)
                    if "roll_no" not in df_info.columns
                    or pd.isna(r.get("roll_no"))
                    else str(r["roll_no"]).strip()
                )
                if name_v or email_v or p_email_v:
                  prev = existing_by_roll.get(roll_v, {})
                  parsed_students.append({
                      "roll_no": roll_v,
                      "name": name_v,
                      "email": email_v,
                      "parent_email": p_email_v
                      or str(prev.get("parent_email", "")).strip(),
                      "phone": phone_v
                      or str(prev.get("phone", "") or "").strip(),
                      "present_units": float(
                          prev.get("present_units", 0.0) or 0.0
                      ),
                      "total_units": float(prev.get("total_units", 0.0) or 0.0),
                      "attendance_pct": float(
                          prev.get("attendance_pct", 0.0) or 0.0
                      ),
                      "has_attendance": bool(
                          prev.get("has_attendance", False)
                      ),
                      "subjects": sanitize_subject_records(
                          prev.get("subjects")
                      ),
                  })

              if info_mode == "Merge / Update by Roll No":
                merged_map = dict(existing_by_roll)
                for item in parsed_students:
                  merged_map[item["roll_no"]] = item
                active_cls["students"] = list(merged_map.values())
              else:
                active_cls["students"] = parsed_students

              save_persistent_data()
              st.success(
                  f"Imported Student Info for {len(parsed_students)}"
                  f" student(s) in {active_cls['name']}!"
              )
              st.rerun()
          except Exception as e:
            st.error(f"Student Info import failed: {e}")

  with right_s:
    with st.container(border=True):
      st.subheader(f"Student Directory — {active_cls['name']}")
      st.caption(
          "Edit Roll No, Name, Student Email, Parent Email, or Phone. Overall"
          " % is read-only and calculated automatically from Slot 01."
      )
      if not summary_df.empty:
        edit_df = summary_df[
            [
                "roll_no",
                "name",
                "email",
                "parent_email",
                "phone",
                "attendance",
                "status",
            ]
        ]
        edited = st.data_editor(
            edit_df,
            use_container_width=True,
            hide_index=True,
            num_rows="dynamic",
            column_config={
                "roll_no": "Roll No",
                "name": "Student Name",
                "email": "Student Email",
                "parent_email": "Parent Email",
                "phone": "Phone",
                "attendance": st.column_config.NumberColumn(
                    "Overall %", disabled=True, format="%.1f%%"
                ),
                "status": st.column_config.TextColumn("Risk Tier", disabled=True),
            },
            key=f"dir_editor_{active_cls['id']}",
        )
        if st.button(
            "Save Student Details",
            type="primary",
            key=f"save_dir_btn_{active_cls['id']}",
            use_container_width=True,
        ):
          by_roll = {
              str(s["roll_no"]).strip(): s
              for s in active_cls.get("students", [])
          }
          new_list = []
          for idx, r in edited.iterrows():
            nv = "" if pd.isna(r.get("name")) else str(r["name"]).strip()
            ev = "" if pd.isna(r.get("email")) else str(r["email"]).strip()
            pv = (
                ""
                if pd.isna(r.get("parent_email"))
                else str(r["parent_email"]).strip()
            )
            ph_raw = "" if pd.isna(r.get("phone")) else str(r["phone"]).strip()
            ph_norm = normalize_phone_e164(ph_raw) if ph_raw else ""
            rv = (
                str(idx + 101)
                if pd.isna(r.get("roll_no"))
                else str(r["roll_no"]).strip()
            )
            old = by_roll.get(rv, {})
            if nv or ev or pv:
              new_list.append({
                  "roll_no": rv,
                  "name": nv,
                  "email": ev,
                  "parent_email": pv,
                  "phone": ph_norm,
                  "present_units": float(
                      old.get("present_units", 0.0) or 0.0
                  ),
                  "total_units": float(old.get("total_units", 0.0) or 0.0),
                  "attendance_pct": float(
                      old.get("attendance_pct", 0.0) or 0.0
                  ),
                  "has_attendance": bool(old.get("has_attendance", False)),
                  "subjects": sanitize_subject_records(old.get("subjects")),
              })
          active_cls["students"] = new_list
          save_persistent_data()
          st.success(f"Student details saved for {active_cls['name']}!")
          st.rerun()
      else:
        st.info(f"No students added to {active_cls['name']} yet.")

# ------------------------------------------
# SLOT 07: DEFAULTER LIST
# ------------------------------------------
elif st.session_state.current_view == "slot_3":
  render_quick_class_switcher(active_cls, key_prefix="slot3")
  with st.container(border=True):
    st.subheader(f"Defaulter List — {active_cls['name']}")
    st.caption(
        f"Students strictly below {class_threshold}% overall attendance."
        " Clicking Send Alert Emails dispatches separate Student (`Dear"
        " {name}`) and Parent (`Dear Parent of {name}`) alerts."
    )

    calc_count = (
        int(summary_df["has_attendance"].sum()) if not summary_df.empty else 0
    )
    if summary_df.empty or calc_count == 0:
      st.info(
          f"No overall attendance calculated for **{active_cls['name']}** yet."
          " Upload an attendance sheet in **Slot 01** first."
      )
    elif defaulters_df.empty:
      st.success(
          f"Zero defaulters in {active_cls['name']}! All students meet or"
          f" exceed {class_threshold}%."
      )
    else:
      st.dataframe(
          defaulters_df[
              [
                  "roll_no",
                  "name",
                  "email",
                  "parent_email",
                  "phone",
                  "attendance",
                  "shortfall",
                  "recovery_classes",
              ]
          ],
          use_container_width=True,
          hide_index=True,
          column_config={
              "roll_no": "Roll No",
              "name": "Student Name",
              "email": "Student Email",
              "parent_email": "Parent Email",
              "phone": "Phone",
              "attendance": st.column_config.NumberColumn(
                  "Overall %", format="%.1f%%"
              ),
              "shortfall": st.column_config.NumberColumn(
                  "Shortfall %", format="%.1f%%"
              ),
              "recovery_classes": st.column_config.NumberColumn(
                  "Est. Classes Needed", format="%d"
              ),
          },
      )

      d_col1, d_col2 = st.columns(2)
      with d_col1:
        st.download_button(
            "Download Defaulter List (CSV)",
            data=defaulters_df[
                [
                    "roll_no",
                    "name",
                    "email",
                    "parent_email",
                    "phone",
                    "attendance",
                    "shortfall",
                    "recovery_classes",
                    "status",
                ]
            ]
            .to_csv(index=False)
            .encode("utf-8"),
            file_name=f"defaulter_list_{active_cls['id']}_{ist_today()}.csv",
            mime="text/csv",
            key=f"download_defaulters_csv_btn_{active_cls['id']}",
            use_container_width=True,
        )
      with d_col2:
        if st.button(
            "Send Student & Parent Alerts to"
            f" {len(defaulters_df)} Defaulter(s)",
            type="primary",
            key=f"send_defaulters_slot3_btn_{active_cls['id']}",
            use_container_width=True,
        ):
          with st.spinner(
              "Sending separate Student & Parent defaulter alerts..."
          ):
            ok, fail, send_errs = dispatch_defaulter_emails(
                defaulters_df,
                trigger_label="Defaulter List Direct Alert",
                class_obj=active_cls,
            )
          st.success(f"Sent {ok} alert email(s), {fail} failed.")
          for s_err in send_errs[:5]:
            st.error(s_err)
