import base64
import hashlib
import hmac
import json
import math
import os
import re
import smtplib
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path

import pandas as pd
import streamlit as st

try:
  import psycopg2
except ImportError:
  psycopg2 = None

try:
  from twilio.rest import Client as TwilioClient
except ImportError:
  TwilioClient = None


# ==========================================
# TIMEZONE & PERSISTENCE HELPERS (IST)
# ==========================================
IST_TZ = timezone(timedelta(hours=5, minutes=30))
APP_DATA_DIR = Path(__file__).resolve().parent / ".attendflow_data"
APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
LOCAL_DB_PATH = APP_DATA_DIR / "attendflow_store.db"

DEFAULT_OVERALL_BREAKDOWN_COLS = [
    "Overall TUT Att.",
    "Overall TH Att.",
    "Overall PR Att.",
]

SLOTS_CONFIG = [
    {
        "id": "slot_1",
        "step": "01",
        "circle_label": "Alerts",
        "tag": "OVERALL ALERTS",
        "title": "Send Attendance Alert",
        "summary": (
            "Reads Overall Total from the last column of uploaded sheets for"
            " low-attendance alerts while routing TUT/TH/PR and subjects to"
            " Slot 04."
        ),
        "points": [
            (
                "Uses the last column of uploaded attendance sheets as Overall"
                " Total for low-attendance alerts."
            ),
            (
                "Sends separate Student ('Dear {name}') and Parent ('Dear"
                " Parent of {name}') emails."
            ),
        ],
    },
    {
        "id": "slot_2",
        "step": "02",
        "circle_label": "Personal Mail",
        "tag": "PERSONAL EMAIL",
        "title": "Personal Notification Send Email",
        "summary": (
            "Send personalized emails to individual students, selected classes,"
            " or all classes with optional separate parent messages."
        ),
        "points": [
            (
                "Target individual students in the active class or any"
                " combination of classes."
            ),
            (
                "Customize Student and Parent subjects and bodies with `{name}`,"
                " `{class_name}`, `{roll_no}`, and `{date}`."
            ),
        ],
    },
    {
        "id": "slot_6",
        "step": "03",
        "circle_label": "Reminders",
        "tag": "IST SCHEDULE",
        "title": "Scheduled Reminders",
        "summary": (
            "Schedule reminders for an exact IST date and time for specific"
            " classes or all classes."
        ),
        "points": [
            (
                "Triggers teacher notification and student reminder emails when"
                " the scheduled IST timestamp arrives."
            ),
            (
                "Supports Send Now and Delete actions for every scheduled"
                " reminder."
            ),
        ],
    },
    {
        "id": "slot_7",
        "step": "04",
        "circle_label": "Subjects",
        "tag": "SUBJECT & TUT/TH/PR",
        "title": "Subject Performance & Defaulters",
        "summary": (
            "Upload all subjects at once or per subject, store every detected"
            " subject plus default Overall TUT/TH/PR entries, and open each"
            " subject's dedicated subpage by pressing its icon."
        ),
        "points": [
            (
                "Stores all subject columns and `Overall TUT Att.`, `Overall"
                " TH Att.`, and `Overall PR Att.` from uploaded sheets."
            ),
            (
                "Pressing any subject icon opens its subpage with defaulters,"
                " alert sending, and subject sheet upload."
            ),
        ],
    },
    {
        "id": "slot_4",
        "step": "05",
        "circle_label": "Trace Log",
        "tag": "DELIVERY LOG",
        "title": "Trace Emails",
        "summary": (
            "Audit all sent and failed attendance alerts, personal"
            " notifications, and scheduled reminders."
        ),
        "points": [
            "Filter delivery history by class or email type.",
            "Export filtered trace records to CSV or clear history.",
        ],
    },
    {
        "id": "slot_5",
        "step": "06",
        "circle_label": "Student Info",
        "tag": "ROSTER INFO",
        "title": "Adding Student Info",
        "summary": (
            "Add individual students, import CSV/XLSX rosters, and edit"
            " student/parent contact details."
        ),
        "points": [
            (
                "Stores `roll_no`, `name`, `email`, `parent_email`, and"
                " optional `phone`."
            ),
            (
                "Supports merging by Roll No or replacing the active class"
                " roster."
            ),
        ],
    },
    {
        "id": "slot_3",
        "step": "07",
        "circle_label": "Defaulters",
        "tag": "DEFAULTER LIST",
        "title": "Defaulter List",
        "summary": (
            "View overall defaulters below the active class cutoff,"
            " download CSV, and send bulk alerts."
        ),
        "points": [
            (
                "Shows overall percentage, shortfall %, and estimated"
                " consecutive classes needed."
            ),
            "Download defaulters as CSV or trigger bulk alerts in one click.",
        ],
    },
]

PERSONAL_PRESETS = {
    "General Notice": {
        "student_subject": "Class Notice ({class_name}) — {date}",
        "student_body": (
            "Dear {name},\n\n"
            "This is a notice for {class_name} (Roll No: {roll_no}) dated"
            " {date}.\n\n"
            "Please check your class updates and complete any pending"
            " tasks.\n\n"
            "Regards,\nClass Teacher"
        ),
        "parent_subject": "Parent Notice for {name} ({class_name}) — {date}",
        "parent_body": (
            "Dear Parent of {name},\n\n"
            "This is a notice regarding your ward {name} (Roll No: {roll_no})"
            " in {class_name} dated {date}.\n\n"
            "Regards,\nClass Teacher"
        ),
    },
    "Assignment / Lab Reminder": {
        "student_subject": "Submission Reminder: {class_name} ({date})",
        "student_body": (
            "Dear {name},\n\n"
            "Reminder for {class_name} (Roll No: {roll_no}) as of {date}: please"
            " submit your pending assignment/lab record on time.\n\n"
            "Regards,\nClass Teacher"
        ),
        "parent_subject": (
            "Submission Update for {name} — {class_name} ({date})"
        ),
        "parent_body": (
            "Dear Parent of {name},\n\n"
            "Sharing a submission update for {name} (Roll No: {roll_no}) in"
            " {class_name} as of {date}.\n\n"
            "Regards,\nClass Teacher"
        ),
    },
    "Parent-Teacher Meeting": {
        "student_subject": "PTM Information — {class_name} ({date})",
        "student_body": (
            "Dear {name},\n\n"
            "Please inform your parents about the upcoming Parent-Teacher"
            " interaction for {class_name} (Roll No: {roll_no}).\n\n"
            "Regards,\nClass Teacher"
        ),
        "parent_subject": (
            "Parent-Teacher Interaction for {name} ({class_name})"
        ),
        "parent_body": (
            "Dear Parent of {name},\n\n"
            "You are invited to connect regarding {name} (Roll No: {roll_no}) in"
            " {class_name}.\n\n"
            "Regards,\nClass Teacher"
        ),
    },
}


def ist_now() -> datetime:
  return datetime.now(IST_TZ)


def ist_today() -> date:
  return ist_now().date()


def get_database_url() -> str:
  try:
    if "DATABASE_URL" in st.secrets and st.secrets["DATABASE_URL"]:
      return str(st.secrets["DATABASE_URL"]).strip()
  except Exception:
    pass
  return str(os.environ.get("DATABASE_URL") or "").strip()


def _get_cipher_secret() -> bytes:
  try:
    if "APP_SECRET_KEY" in st.secrets and st.secrets["APP_SECRET_KEY"]:
      return str(st.secrets["APP_SECRET_KEY"]).encode("utf-8")
  except Exception:
    pass
  env_sec = str(os.environ.get("APP_SECRET_KEY") or "").strip()
  if env_sec:
    return env_sec.encode("utf-8")
  db_u = get_database_url()
  if db_u:
    return hashlib.sha256(f"attendflow-key:{db_u}".encode("utf-8")).digest()
  return b"attendflow-local-default-secret-key-2026"


def normalize_app_password(raw_pw: str | None) -> str:
  if not raw_pw:
    return ""
  return re.sub(r"\s+", "", str(raw_pw)).strip()


def is_valid_16char_app_password(raw_pw: str | None) -> bool:
  cleaned = normalize_app_password(raw_pw)
  return len(cleaned) == 16 and cleaned.isalnum()


def mask_app_password(pw: str | None) -> str:
  cleaned = normalize_app_password(pw)
  if not cleaned:
    return "Not Set"
  if len(cleaned) <= 4:
    return "*" * len(cleaned)
  return f"{cleaned[:2]}{'*' * (len(cleaned) - 4)}{cleaned[-2:]}"


def _xor_stream(data: bytes, key_material: bytes, nonce: bytes) -> bytes:
  out = bytearray(len(data))
  counter = 0
  pos = 0
  while pos < len(data):
    block = hashlib.sha256(
        key_material + nonce + counter.to_bytes(4, "big")
    ).digest()
    take = min(len(block), len(data) - pos)
    for i in range(take):
      out[pos + i] = data[pos + i] ^ block[i]
    pos += take
    counter += 1
  return bytes(out)


def encrypt_app_password(plain_pw: str) -> str:
  cleaned = normalize_app_password(plain_pw)
  if not cleaned:
    return ""
  nonce = hashlib.sha256(
      f"{ist_now().timestamp()}:{len(cleaned)}:{cleaned[:3]}".encode("utf-8")
  ).digest()[:12]
  raw_bytes = cleaned.encode("utf-8")
  cipher_bytes = _xor_stream(raw_bytes, _get_cipher_secret(), nonce)
  tag = hmac.new(
      _get_cipher_secret(), nonce + cipher_bytes, hashlib.sha256
  ).digest()[:16]
  payload = base64.urlsafe_b64encode(nonce + tag + cipher_bytes).decode("ascii")
  return f"v1:{payload}"


def decrypt_app_password(enc_token: str | None) -> str:
  token = str(enc_token or "").strip()
  if not token:
    return ""
  if not token.startswith("v1:"):
    return normalize_app_password(token)
  try:
    raw = base64.urlsafe_b64decode(token[3:].encode("ascii"))
    if len(raw) < 29:
      return ""
    nonce = raw[:12]
    tag = raw[12:28]
    cipher_bytes = raw[28:]
    expected_tag = hmac.new(
        _get_cipher_secret(), nonce + cipher_bytes, hashlib.sha256
    ).digest()[:16]
    if not hmac.compare_digest(tag, expected_tag):
      return ""
    plain_bytes = _xor_stream(cipher_bytes, _get_cipher_secret(), nonce)
    return normalize_app_password(plain_bytes.decode("utf-8"))
  except Exception:
    return ""


def hash_password(password: str) -> str:
  salt = os.urandom(16).hex()
  dk = hashlib.pbkdf2_hmac(
      "sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000
  )
  return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str | None) -> bool:
  if not stored_hash or not isinstance(stored_hash, str):
    return False
  if stored_hash.startswith("pbkdf2_sha256$"):
    parts = stored_hash.split("$", 2)
    if len(parts) != 3:
      return False
    _, salt, hex_hash = parts
    dk = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000
    )
    return hmac.compare_digest(dk.hex(), hex_hash)
  return hmac.compare_digest(password, stored_hash)


def is_valid_email(val: str | None) -> bool:
  if not val:
    return False
  s = str(val).strip()
  return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", s))


def normalize_phone_e164(raw_phone: str | None) -> str:
  if not raw_phone:
    return ""
  s = re.sub(r"[^\d+]", "", str(raw_phone).strip())
  if not s:
    return ""
  if s.startswith("+"):
    digits = re.sub(r"\D", "", s)
    return f"+{digits}" if len(digits) >= 8 else ""
  digits = re.sub(r"\D", "", s)
  if len(digits) == 10:
    return f"+91{digits}"
  if len(digits) > 10:
    return f"+{digits}"
  return ""


def format_circle_badge_text(label: str) -> str:
  words = [w for w in str(label or "").strip().split() if w]
  if not words:
    return "SLOT"
  if len(words) == 1:
    w = words[0]
    return w[:8] if len(w) <= 8 else f"{w[:7]}."
  return " ".join(w[:6] for w in words[:2])


def normalize_subject_name(raw_name: str | None) -> str:
  cleaned = re.sub(r"\s+", " ", str(raw_name or "").strip())
  if not cleaned:
    return ""
  for def_col in DEFAULT_OVERALL_BREAKDOWN_COLS:
    if cleaned.lower() == def_col.lower():
      return def_col
  return cleaned


def sanitize_subject_map(raw_subjects: object) -> dict[str, dict]:
  out: dict[str, dict] = {}
  if not isinstance(raw_subjects, dict):
    return out
  for k, v in raw_subjects.items():
    subj_key = normalize_subject_name(k)
    if not subj_key or not isinstance(v, dict):
      continue
    has_d = bool(v.get("has_data", False))
    try:
      pres = float(v.get("present_units", 0.0) or 0.0)
    except Exception:
      pres = 0.0
    try:
      tot = float(v.get("total_units", 0.0) or 0.0)
    except Exception:
      tot = 0.0
    try:
      pct = float(v.get("attendance_pct", 0.0) or 0.0)
    except Exception:
      pct = 0.0
    if has_d and tot > 0 and pct == 0.0 and pres > 0:
      pct = round(max(0.0, min(100.0, (pres / tot) * 100.0)), 1)
    out[subj_key] = {
        "present_units": round(max(0.0, pres), 2),
        "total_units": round(max(0.0, tot), 2),
        "attendance_pct": (
            round(max(0.0, min(100.0, pct)), 1) if has_d else 0.0
        ),
        "has_data": has_d,
    }
  return out


def sanitize_student_record(raw: dict, fallback_roll: str) -> dict:
  roll = str(raw.get("roll_no") or fallback_roll).strip()
  name = str(raw.get("name") or f"Student {roll}").strip()
  email = str(raw.get("email") or "").strip()
  parent_email = str(raw.get("parent_email") or "").strip()
  phone_raw = str(raw.get("phone") or "").strip()
  phone = normalize_phone_e164(phone_raw) if phone_raw else ""

  has_att = bool(raw.get("has_attendance", False))
  try:
    pres = float(raw.get("present_units", 0.0) or 0.0)
  except Exception:
    pres = 0.0
  try:
    tot = float(raw.get("total_units", 0.0) or 0.0)
  except Exception:
    tot = 0.0
  try:
    pct = float(raw.get("attendance_pct", 0.0) or 0.0)
  except Exception:
    pct = 0.0

  if not has_att:
    pres = 0.0
    tot = 0.0
    pct = 0.0
  else:
    pct = round(max(0.0, min(100.0, pct)), 1)

  return {
      "roll_no": roll,
      "name": name,
      "email": email,
      "parent_email": parent_email,
      "phone": phone,
      "present_units": round(pres, 2),
      "total_units": round(tot, 2),
      "attendance_pct": pct,
      "has_attendance": has_att,
      "subjects": sanitize_subject_map(raw.get("subjects")),
  }


def make_default_class(
    class_id: str,
    name: str,
    threshold: int = 75,
    students: list[dict] | None = None,
    subjects: list[str] | None = None,
) -> dict:
  clean_students = []
  for idx, s in enumerate(students or []):
    if isinstance(s, dict):
      clean_students.append(sanitize_student_record(s, str(idx + 101)))

  subj_list: list[str] = []
  for def_c in DEFAULT_OVERALL_BREAKDOWN_COLS:
    ns = normalize_subject_name(def_c)
    if ns and ns.lower() not in {x.lower() for x in subj_list}:
      subj_list.append(ns)
  for s_item in subjects or []:
    ns = normalize_subject_name(s_item)
    if ns and ns.lower() not in {x.lower() for x in subj_list}:
      subj_list.append(ns)

  return {
      "id": class_id,
      "name": name,
      "threshold": int(threshold),
      "students": clean_students,
      "subjects": subj_list,
  }


def make_default_classes() -> dict[str, dict]:
  c1 = make_default_class(
      "class_1",
      "Division A",
      threshold=75,
      students=[
          {
              "roll_no": "101",
              "name": "Aadarsh Patil",
              "email": "aadarsh.student@example.com",
              "parent_email": "aadarsh.parent@example.com",
              "phone": "+919876543210",
              "present_units": 0.0,
              "total_units": 0.0,
              "attendance_pct": 0.0,
              "has_attendance": False,
              "subjects": {},
          },
          {
              "roll_no": "102",
              "name": "Deepika Kulkarni",
              "email": "deepika.student@example.com",
              "parent_email": "deepika.parent@example.com",
              "phone": "+919876543211",
              "present_units": 0.0,
              "total_units": 0.0,
              "attendance_pct": 0.0,
              "has_attendance": False,
              "subjects": {},
          },
      ],
      subjects=list(DEFAULT_OVERALL_BREAKDOWN_COLS)
      + ["Mathematics", "Science", "English"],
  )
  return {"class_1": c1}


# ==========================================
# DATABASE STORAGE (POSTGRESQL OR SQLITE)
# ==========================================
def _get_sqlite_conn() -> sqlite3.Connection:
  conn = sqlite3.connect(str(LOCAL_DB_PATH), check_same_thread=False)
  conn.execute(
      """
      CREATE TABLE IF NOT EXISTS teacher_workspaces (
          teacher_email TEXT PRIMARY KEY,
          payload_json TEXT NOT NULL,
          updated_at TEXT NOT NULL
      )
      """
  )
  conn.commit()
  return conn


def _get_pg_conn():
  db_url = get_database_url()
  if not db_url or psycopg2 is None:
    return None
  conn = psycopg2.connect(db_url, connect_timeout=8)
  with conn.cursor() as cur:
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS teacher_workspaces (
            teacher_email TEXT PRIMARY KEY,
            payload_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
  conn.commit()
  return conn


def _normalize_workspace_payload(email_key: str, raw: dict) -> dict:
  clean_email = str(email_key or "").strip().lower()
  raw_classes = raw.get("classes")
  classes_out: dict[str, dict] = {}
  if isinstance(raw_classes, dict) and raw_classes:
    for cid, cdata in raw_classes.items():
      if isinstance(cdata, dict):
        c_id_str = str(cdata.get("id") or cid)
        c_name = str(cdata.get("name") or "Class")
        try:
          c_thresh = int(cdata.get("threshold", 75))
        except Exception:
          c_thresh = 75
        classes_out[c_id_str] = make_default_class(
            c_id_str,
            c_name,
            threshold=c_thresh,
            students=cdata.get("students") or [],
            subjects=cdata.get("subjects") or [],
        )
  if not classes_out:
    classes_out = make_default_classes()

  active_cid = str(raw.get("active_class_id") or "")
  if active_cid not in classes_out:
    active_cid = next(iter(classes_out.keys()))

  enc_app_pw = str(raw.get("encrypted_app_password") or "").strip()
  if not enc_app_pw and raw.get("teacher_app_password"):
    enc_app_pw = encrypt_app_password(str(raw.get("teacher_app_password")))

  return {
      "teacher_email": clean_email,
      "password": str(raw.get("password") or ""),
      "encrypted_app_password": enc_app_pw,
      "twilio_account_sid": str(raw.get("twilio_account_sid") or "").strip(),
      "twilio_auth_token": str(raw.get("twilio_auth_token") or "").strip(),
      "twilio_sms_from": str(raw.get("twilio_sms_from") or "").strip(),
      "twilio_whatsapp_from": str(raw.get("twilio_whatsapp_from") or "").strip(),
      "enable_extra_sms": bool(raw.get("enable_extra_sms", False)),
      "enable_extra_whatsapp": bool(raw.get("enable_extra_whatsapp", False)),
      "classes": classes_out,
      "active_class_id": active_cid,
      "subject_template": str(
          raw.get("subject_template")
          or "Attendance Alert: {name} ({class_name}) — {attendance}% (Below {threshold}%)"
      ),
      "body_template": str(
          raw.get("body_template")
          or (
              "Dear Parent of {name},\n\n"
              "This is to inform you that {name} (Roll No: {roll_no}) in"
              " {class_name} currently has {attendance}% overall attendance as"
              " of {date}, which is below the required {threshold}% cutoff.\n\n"
              "Please ensure regular attendance.\n\n"
              "Regards,\nClass Teacher"
          )
      ),
      "student_subject_template": str(
          raw.get("student_subject_template")
          or "Attendance Warning: {name} ({class_name}) — {attendance}% (Cutoff {threshold}%)"
      ),
      "student_body_template": str(
          raw.get("student_body_template")
          or (
              "Dear {name},\n\n"
              "Your overall attendance in {class_name} (Roll No: {roll_no}) is"
              " currently {attendance}% as of {date}, which is below the"
              " required {threshold}% limit.\n\n"
              "Please attend classes regularly to recover your percentage.\n\n"
              "Regards,\nClass Teacher"
          )
      ),
      "subject_student_subject_template": str(
          raw.get("subject_student_subject_template")
          or "{subject_name} Attendance Alert: {name} ({class_name}) — {attendance}%"
      ),
      "subject_student_body_template": str(
          raw.get("subject_student_body_template")
          or (
              "Dear {name},\n\n"
              "Your attendance in {subject_name} for {class_name} (Roll No:"
              " {roll_no}) is {attendance}% as of {date}, below the"
              " {threshold}% requirement.\n\n"
              "Regards,\nClass Teacher"
          )
      ),
      "subject_parent_subject_template": str(
          raw.get("subject_parent_subject_template")
          or "{subject_name} Alert for {name} ({class_name}) — {attendance}%"
      ),
      "subject_parent_body_template": str(
          raw.get("subject_parent_body_template")
          or (
              "Dear Parent of {name},\n\n"
              "Your ward {name} (Roll No: {roll_no}) currently has"
              " {attendance}% attendance in {subject_name} ({class_name}) as"
              " of {date}, below the {threshold}% cutoff.\n\n"
              "Regards,\nClass Teacher"
          )
      ),
      "auto_send_on_upload": bool(raw.get("auto_send_on_upload", True)),
      "alert_include_student": bool(raw.get("alert_include_student", True)),
      "include_parent_in_personal": bool(
          raw.get("include_parent_in_personal", True)
      ),
      "slot7_include_parent_alert": bool(
          raw.get("slot7_include_parent_alert", True)
      ),
      "slot7_selected_subject": str(
          raw.get("slot7_selected_subject") or ""
      ).strip(),
      "dispatch_history": (
          list(raw.get("dispatch_history"))
          if isinstance(raw.get("dispatch_history"), list)
          else []
      ),
      "scheduled_reminders": (
          list(raw.get("scheduled_reminders"))
          if isinstance(raw.get("scheduled_reminders"), list)
          else []
      ),
  }


def load_teacher_workspace(email_key: str) -> dict | None:
  clean_email = str(email_key or "").strip().lower()
  if not clean_email:
    return None

  pg_conn = None
  try:
    pg_conn = _get_pg_conn()
    if pg_conn is not None:
      with pg_conn.cursor() as cur:
        cur.execute(
            "SELECT payload_json FROM teacher_workspaces WHERE teacher_email = %s",
            (clean_email,),
        )
        row = cur.fetchone()
      if row and row[0]:
        parsed = json.loads(row[0])
        if isinstance(parsed, dict):
          st.session_state.db_status_msg = ""
          return _normalize_workspace_payload(clean_email, parsed)
      st.session_state.db_status_msg = ""
      return None
  except Exception as exc:
    st.session_state.db_status_msg = (
        f"PostgreSQL read fallback to local store: {exc}"
    )
  finally:
    if pg_conn is not None:
      try:
        pg_conn.close()
      except Exception:
        pass

  try:
    sq_conn = _get_sqlite_conn()
    cur = sq_conn.cursor()
    cur.execute(
        "SELECT payload_json FROM teacher_workspaces WHERE teacher_email = ?",
        (clean_email,),
    )
    row = cur.fetchone()
    sq_conn.close()
    if row and row[0]:
      parsed = json.loads(row[0])
      if isinstance(parsed, dict):
        return _normalize_workspace_payload(clean_email, parsed)
  except Exception:
    pass
  return None


def save_teacher_workspace(email_key: str, payload: dict) -> bool:
  clean_email = str(email_key or "").strip().lower()
  if not clean_email:
    return False
  norm = _normalize_workspace_payload(clean_email, payload)
  serialized = json.dumps(norm, default=str)
  ts_now = ist_now().isoformat()

  pg_conn = None
  try:
    pg_conn = _get_pg_conn()
    if pg_conn is not None:
      with pg_conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO teacher_workspaces (teacher_email, payload_json, updated_at)
            VALUES (%s, %s, %s)
            ON CONFLICT (teacher_email)
            DO UPDATE SET payload_json = EXCLUDED.payload_json, updated_at = EXCLUDED.updated_at
            """,
            (clean_email, serialized, ts_now),
        )
      pg_conn.commit()
      st.session_state.db_status_msg = ""
      return True
  except Exception as exc:
    st.session_state.db_status_msg = (
        f"PostgreSQL write error (saved locally too): {exc}"
    )
  finally:
    if pg_conn is not None:
      try:
        pg_conn.close()
      except Exception:
        pass

  try:
    sq_conn = _get_sqlite_conn()
    sq_conn.execute(
        """
        INSERT INTO teacher_workspaces (teacher_email, payload_json, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(teacher_email)
        DO UPDATE SET payload_json = excluded.payload_json, updated_at = excluded.updated_at
        """,
        (clean_email, serialized, ts_now),
    )
    sq_conn.commit()
    sq_conn.close()
    return True
  except Exception as sq_exc:
    st.session_state.db_status_msg = f"Storage write failed: {sq_exc}"
    return False


def _list_all_stored_emails() -> list[str]:
  emails: set[str] = set()
  pg_conn = None
  try:
    pg_conn = _get_pg_conn()
    if pg_conn is not None:
      with pg_conn.cursor() as cur:
        cur.execute("SELECT teacher_email FROM teacher_workspaces")
        for r in cur.fetchall():
          if r and r[0]:
            emails.add(str(r[0]).strip().lower())
  except Exception:
    pass
  finally:
    if pg_conn is not None:
      try:
        pg_conn.close()
      except Exception:
        pass

  try:
    sq_conn = _get_sqlite_conn()
    cur = sq_conn.cursor()
    cur.execute("SELECT teacher_email FROM teacher_workspaces")
    for r in cur.fetchall():
      if r and r[0]:
        emails.add(str(r[0]).strip().lower())
    sq_conn.close()
  except Exception:
    pass
  return sorted(emails)


# ==========================================
# SESSION STATE & NAVIGATION STACK
# ==========================================
def init_state() -> None:
  defaults = {
      "logged_in": False,
      "auth_tab": "Sign In",
      "portal_active": False,
      "portal_role": "student",
      "portal_lookup_email": "",
      "current_view": "hub",
      "slot7_subpage_open": False,
      "nav_stack": [],
      "teacher_email": "",
      "teacher_app_password": "",
      "twilio_account_sid": "",
      "twilio_auth_token": "",
      "twilio_sms_from": "",
      "twilio_whatsapp_from": "",
      "enable_extra_sms": False,
      "enable_extra_whatsapp": False,
      "teacher_accounts": {},
      "classes": make_default_classes(),
      "active_class_id": "class_1",
      "subject_template": (
          "Attendance Alert: {name} ({class_name}) — {attendance}% (Below"
          " {threshold}%)"
      ),
      "body_template": (
          "Dear Parent of {name},\n\n"
          "This is to inform you that {name} (Roll No: {roll_no}) in"
          " {class_name} currently has {attendance}% overall attendance as of"
          " {date}, which is below the required {threshold}% cutoff.\n\n"
          "Please ensure regular attendance.\n\n"
          "Regards,\nClass Teacher"
      ),
      "student_subject_template": (
          "Attendance Warning: {name} ({class_name}) — {attendance}%"
          " (Cutoff {threshold}%)"
      ),
      "student_body_template": (
          "Dear {name},\n\n"
          "Your overall attendance in {class_name} (Roll No: {roll_no}) is"
          " currently {attendance}% as of {date}, which is below the"
          " required {threshold}% limit.\n\n"
          "Please attend classes regularly to recover your percentage.\n\n"
          "Regards,\nClass Teacher"
      ),
      "subject_student_subject_template": (
          "{subject_name} Attendance Alert: {name} ({class_name}) —"
          " {attendance}%"
      ),
      "subject_student_body_template": (
          "Dear {name},\n\n"
          "Your attendance in {subject_name} for {class_name} (Roll No:"
          " {roll_no}) is {attendance}% as of {date}, below the {threshold}%"
          " requirement.\n\n"
          "Regards,\nClass Teacher"
      ),
      "subject_parent_subject_template": (
          "{subject_name} Alert for {name} ({class_name}) — {attendance}%"
      ),
      "subject_parent_body_template": (
          "Dear Parent of {name},\n\n"
          "Your ward {name} (Roll No: {roll_no}) currently has {attendance}%"
          " attendance in {subject_name} ({class_name}) as of {date}, below"
          " the {threshold}% cutoff.\n\n"
          "Regards,\nClass Teacher"
      ),
      "auto_send_on_upload": True,
      "alert_include_student": True,
      "include_parent_in_personal": True,
      "slot7_include_parent_alert": True,
      "slot7_selected_subject": "",
      "dispatch_history": [],
      "scheduled_reminders": [],
      "last_banner_msg": "",
      "db_status_msg": "",
      "loaded_email_key": "",
  }
  for k, v in defaults.items():
    if k not in st.session_state:
      st.session_state[k] = v


def _handle_banner_query_actions() -> None:
  action = str(st.query_params.get("af_action") or "").strip()
  if not action:
    return
  try:
    del st.query_params["af_action"]
  except Exception:
    pass
  if action == "back":
    go_one_step_back()
    st.rerun()
  elif action == "logout":
    logout_teacher_session()
    st.rerun()



def push_nav_state() -> None:
  snap = {
      "current_view": st.session_state.get("current_view", "hub"),
      "slot7_subpage_open": bool(
          st.session_state.get("slot7_subpage_open", False)
      ),
      "slot7_selected_subject": str(
          st.session_state.get("slot7_selected_subject") or ""
      ),
  }
  stack = st.session_state.setdefault("nav_stack", [])
  if not stack or stack[-1] != snap:
    stack.append(snap)
    if len(stack) > 30:
      stack.pop(0)


def go_one_step_back() -> None:
  stack = st.session_state.get("nav_stack") or []
  if stack:
    prev = stack.pop()
    st.session_state.current_view = prev.get("current_view", "hub")
    st.session_state.slot7_subpage_open = bool(
        prev.get("slot7_subpage_open", False)
    )
    st.session_state.slot7_selected_subject = str(
        prev.get("slot7_selected_subject") or ""
    )
    return

  if st.session_state.get("current_view") == "slot_7" and st.session_state.get(
      "slot7_subpage_open"
  ):
    st.session_state.slot7_subpage_open = False
  else:
    st.session_state.current_view = "hub"
    st.session_state.slot7_subpage_open = False


def _apply_workspace_to_session(clean_email: str, ws: dict) -> None:
  st.session_state.teacher_email = clean_email
  st.session_state.classes = ws["classes"]
  st.session_state.active_class_id = ws["active_class_id"]
  st.session_state.subject_template = ws["subject_template"]
  st.session_state.body_template = ws["body_template"]
  st.session_state.student_subject_template = ws["student_subject_template"]
  st.session_state.student_body_template = ws["student_body_template"]
  st.session_state.subject_student_subject_template = ws[
      "subject_student_subject_template"
  ]
  st.session_state.subject_student_body_template = ws[
      "subject_student_body_template"
  ]
  st.session_state.subject_parent_subject_template = ws[
      "subject_parent_subject_template"
  ]
  st.session_state.subject_parent_body_template = ws[
      "subject_parent_body_template"
  ]
  st.session_state.auto_send_on_upload = ws["auto_send_on_upload"]
  st.session_state.alert_include_student = ws["alert_include_student"]
  st.session_state.include_parent_in_personal = ws[
      "include_parent_in_personal"
  ]
  st.session_state.slot7_include_parent_alert = ws[
      "slot7_include_parent_alert"
  ]
  st.session_state.slot7_selected_subject = ws["slot7_selected_subject"]
  st.session_state.dispatch_history = ws["dispatch_history"]
  st.session_state.scheduled_reminders = ws["scheduled_reminders"]
  st.session_state.twilio_account_sid = ws["twilio_account_sid"]
  st.session_state.twilio_auth_token = ws["twilio_auth_token"]
  st.session_state.twilio_sms_from = ws["twilio_sms_from"]
  st.session_state.twilio_whatsapp_from = ws["twilio_whatsapp_from"]
  st.session_state.enable_extra_sms = ws["enable_extra_sms"]
  st.session_state.enable_extra_whatsapp = ws["enable_extra_whatsapp"]

  decrypted_pw = decrypt_app_password(ws.get("encrypted_app_password", ""))
  if decrypted_pw:
    st.session_state.teacher_app_password = decrypted_pw
  elif st.session_state.get("loaded_email_key") != clean_email:
    st.session_state.teacher_app_password = ""

  acct = st.session_state.teacher_accounts.setdefault(clean_email, {})
  if ws.get("password"):
    acct["password"] = ws["password"]
  if ws.get("encrypted_app_password"):
    acct["encrypted_app_password"] = ws["encrypted_app_password"]
  st.session_state.loaded_email_key = clean_email


def ensure_email_loaded(email_key: str, force_reload: bool = False) -> dict:
  clean_email = str(email_key or "").strip().lower()
  if not clean_email:
    return {}
  if not force_reload and st.session_state.get("loaded_email_key") == clean_email:
    return st.session_state.teacher_accounts.get(clean_email, {})

  ws = load_teacher_workspace(clean_email)
  if ws:
    _apply_workspace_to_session(clean_email, ws)
    return st.session_state.teacher_accounts.get(clean_email, {})
  return st.session_state.teacher_accounts.get(clean_email, {})


def save_persistent_data(target_email: str | None = None) -> bool:
  clean_email = str(
      target_email or st.session_state.get("teacher_email") or ""
  ).strip().lower()
  if not clean_email:
    return False

  existing_ws = load_teacher_workspace(clean_email) or {}
  acct = st.session_state.teacher_accounts.setdefault(clean_email, {})
  if not acct.get("password") and existing_ws.get("password"):
    acct["password"] = existing_ws["password"]

  current_pw = normalize_app_password(
      st.session_state.get("teacher_app_password", "")
  )
  if current_pw:
    acct["encrypted_app_password"] = encrypt_app_password(current_pw)
  elif not acct.get("encrypted_app_password") and existing_ws.get(
      "encrypted_app_password"
  ):
    acct["encrypted_app_password"] = existing_ws["encrypted_app_password"]

  payload = {
      "teacher_email": clean_email,
      "password": str(acct.get("password") or existing_ws.get("password") or ""),
      "encrypted_app_password": str(
          acct.get("encrypted_app_password")
          or existing_ws.get("encrypted_app_password")
          or ""
      ),
      "twilio_account_sid": str(
          st.session_state.get("twilio_account_sid") or ""
      ).strip(),
      "twilio_auth_token": str(
          st.session_state.get("twilio_auth_token") or ""
      ).strip(),
      "twilio_sms_from": str(
          st.session_state.get("twilio_sms_from") or ""
      ).strip(),
      "twilio_whatsapp_from": str(
          st.session_state.get("twilio_whatsapp_from") or ""
      ).strip(),
      "enable_extra_sms": bool(st.session_state.get("enable_extra_sms", False)),
      "enable_extra_whatsapp": bool(
          st.session_state.get("enable_extra_whatsapp", False)
      ),
      "classes": st.session_state.classes,
      "active_class_id": st.session_state.active_class_id,
      "subject_template": st.session_state.subject_template,
      "body_template": st.session_state.body_template,
      "student_subject_template": st.session_state.student_subject_template,
      "student_body_template": st.session_state.student_body_template,
      "subject_student_subject_template": (
          st.session_state.subject_student_subject_template
      ),
      "subject_student_body_template": (
          st.session_state.subject_student_body_template
      ),
      "subject_parent_subject_template": (
          st.session_state.subject_parent_subject_template
      ),
      "subject_parent_body_template": (
          st.session_state.subject_parent_body_template
      ),
      "auto_send_on_upload": bool(st.session_state.auto_send_on_upload),
      "alert_include_student": bool(st.session_state.alert_include_student),
      "include_parent_in_personal": bool(
          st.session_state.include_parent_in_personal
      ),
      "slot7_include_parent_alert": bool(
          st.session_state.slot7_include_parent_alert
      ),
      "slot7_selected_subject": str(
          st.session_state.get("slot7_selected_subject") or ""
      ).strip(),
      "dispatch_history": st.session_state.dispatch_history,
      "scheduled_reminders": st.session_state.scheduled_reminders,
  }
  ok = save_teacher_workspace(clean_email, payload)
  if ok:
    st.session_state.loaded_email_key = clean_email
  return ok


def logout_teacher_session() -> None:
  if st.session_state.get("teacher_email"):
    save_persistent_data(st.session_state.teacher_email)
  st.session_state.logged_in = False
  st.session_state.portal_active = False
  st.session_state.current_view = "hub"
  st.session_state.slot7_subpage_open = False
  st.session_state.nav_stack = []
  st.session_state.teacher_app_password = ""
  st.session_state.loaded_email_key = ""
  st.session_state.last_banner_msg = ""


def get_active_class() -> dict:
  classes_map: dict[str, dict] = st.session_state.classes
  if not classes_map:
    st.session_state.classes = make_default_classes()
    classes_map = st.session_state.classes
  active_id = st.session_state.get("active_class_id")
  if active_id not in classes_map:
    active_id = next(iter(classes_map.keys()))
    st.session_state.active_class_id = active_id
  return classes_map[active_id]


def set_active_class_id(class_id: str, persist: bool = True) -> None:
  classes_map: dict[str, dict] = st.session_state.classes
  if class_id in classes_map:
    st.session_state.active_class_id = class_id
    st.session_state.slot7_subpage_open = False
    c_subjs = classes_map[class_id].get("subjects") or []
    st.session_state.slot7_selected_subject = c_subjs[0] if c_subjs else ""
    if persist:
      save_persistent_data()


def clear_active_class_percentages() -> None:
  active_cls = get_active_class()
  for s in active_cls.get("students", []):
    if isinstance(s, dict):
      s["present_units"] = 0.0
      s["total_units"] = 0.0
      s["attendance_pct"] = 0.0
      s["has_attendance"] = False
      for _, s_info in (s.get("subjects") or {}).items():
        if isinstance(s_info, dict):
          s_info["present_units"] = 0.0
          s_info["total_units"] = 0.0
          s_info["attendance_pct"] = 0.0
          s_info["has_data"] = False
  save_persistent_data()
  st.session_state.last_banner_msg = (
      f"Cleared calculated attendance % for {active_cls['name']}. Student"
      " info remains intact."
  )


def clear_subject_attendance(class_obj: dict, subject_name: str) -> None:
  clean_subj = normalize_subject_name(subject_name)
  if not clean_subj:
    return
  for s in class_obj.get("students", []):
    if not isinstance(s, dict):
      continue
    subj_map = s.get("subjects")
    if isinstance(subj_map, dict):
      for k in list(subj_map.keys()):
        if str(k).strip().lower() == clean_subj.lower():
          subj_map[k] = {
              "present_units": 0.0,
              "total_units": 0.0,
              "attendance_pct": 0.0,
              "has_data": False,
          }
  save_persistent_data()
  st.session_state.last_banner_msg = (
      f"Cleared {clean_subj} attendance for {class_obj.get('name', 'Class')}."
  )


def add_subject_to_class(
    class_obj: dict, raw_subject_name: str
) -> tuple[bool, str]:
  clean_name = normalize_subject_name(raw_subject_name)
  if not clean_name:
    return False, "Please enter a valid subject name."
  subj_list: list[str] = class_obj.setdefault("subjects", [])
  for existing in subj_list:
    if str(existing).strip().lower() == clean_name.lower():
      return False, f"Subject '{existing}' already exists in this class."
  subj_list.append(clean_name)
  return True, f"Added subject '{clean_name}'."


def delete_subject_from_class(
    class_obj: dict, subject_name: str
) -> tuple[bool, str]:
  clean_name = normalize_subject_name(subject_name)
  if not clean_name:
    return False, "Select a subject to delete."
  subj_list: list[str] = class_obj.setdefault("subjects", [])
  new_list = [
      x for x in subj_list if str(x).strip().lower() != clean_name.lower()
  ]
  if len(new_list) == len(subj_list):
    return False, f"Subject '{clean_name}' was not found."
  class_obj["subjects"] = new_list
  for s in class_obj.get("students", []):
    if isinstance(s, dict) and isinstance(s.get("subjects"), dict):
      for k in list(s["subjects"].keys()):
        if str(k).strip().lower() == clean_name.lower():
          del s["subjects"][k]
  return True, f"Deleted subject '{clean_name}'."


# ==========================================
# PORTAL RING CARD & STUDENT PROGRESS LOOKUP
# ==========================================
def render_portal_ring_card_html(
    title_top: str,
    pct: float,
    present_val: float,
    total_val: float,
    pill_label: str,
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
    <div class="portal-ring-card">
        <div class="portal-ring-top">{title_top}</div>
        <div class="portal-ring-body">
            <svg class="portal-ring-svg" viewBox="0 0 76 76">
                <circle cx="38" cy="38" r="{radius}" fill="none" stroke="#e2e8f0" stroke-width="6" />
                <circle class="portal-ring-progress" cx="38" cy="38" r="{radius}" fill="none"
                        stroke="{ring_color}" stroke-width="6" stroke-linecap="round"
                        stroke-dasharray="{circumference:.2f}"
                        stroke-dashoffset="{dash_offset:.2f}"
                        transform="rotate(-90 38 38)" />
            </svg>
            <div class="portal-ring-pct" style="color: {ring_color};">{clamped_pct:.1f}%</div>
            <div class="portal-ring-pill">{pill_label}</div>
        </div>
        <div class="portal-ring-frac">{frac_text}</div>
    </div>
    """


def estimate_recovery_classes(
    present_units: float, total_units: float, threshold: int
) -> int:
  cutoff = float(threshold)
  if cutoff >= 100.0:
    return 999
  if total_units <= 0:
    return 0
  current_pct = (present_units / total_units) * 100.0
  if current_pct >= cutoff:
    return 0
  needed = (cutoff * total_units - 100.0 * present_units) / (100.0 - cutoff)
  return max(1, int(math.ceil(needed - 1e-9)))


def find_student_progress_by_role_email(
    lookup_email: str, role: str
) -> list[dict]:
  target = str(lookup_email or "").strip().lower()
  clean_role = (
      "student" if str(role or "").strip().lower() == "student" else "parent"
  )
  if not target:
    return []

  candidate_emails = set(_list_all_stored_emails())
  for em in list(st.session_state.teacher_accounts.keys()):
    if em:
      candidate_emails.add(str(em).strip().lower())
  if st.session_state.get("teacher_email"):
    candidate_emails.add(str(st.session_state.teacher_email).strip().lower())

  results: list[dict] = []
  for t_email in sorted(candidate_emails):
    ws = load_teacher_workspace(t_email)
    if not ws:
      continue
    classes_map = ws.get("classes") or {}
    for _, c_obj in classes_map.items():
      if not isinstance(c_obj, dict):
        continue
      c_name = str(c_obj.get("name") or "Class")
      try:
        thresh = int(c_obj.get("threshold", 75))
      except Exception:
        thresh = 75
      c_subjects = c_obj.get("subjects") or []

      for idx, st_rec in enumerate(c_obj.get("students") or []):
        if not isinstance(st_rec, dict):
          continue
        s_clean = sanitize_student_record(st_rec, str(idx + 101))
        s_em = s_clean["email"].strip().lower()
        p_em = s_clean["parent_email"].strip().lower()

        matched = (s_em == target) if clean_role == "student" else (p_em == target)
        if not matched:
          continue

        has_att = bool(s_clean["has_attendance"])
        pct = float(s_clean["attendance_pct"]) if has_att else 0.0
        pres_u = float(s_clean["present_units"])
        tot_u = float(s_clean["total_units"])
        shortfall = round(max(0.0, float(thresh) - pct), 1) if has_att else 0.0
        is_def = has_att and (pct < float(thresh))
        rec_cls = (
            estimate_recovery_classes(pres_u, tot_u, thresh) if is_def else 0
        )

        if not has_att:
          ov_status = "Pending Upload"
        elif is_def:
          ov_status = "Defaulter"
        elif pct < float(thresh) + 5.0:
          ov_status = "Borderline"
        else:
          ov_status = "Safe"

        subj_map = s_clean.get("subjects") or {}
        ordered_subjs: list[str] = []
        for sb in c_subjects:
          ns = normalize_subject_name(sb)
          if ns and ns.lower() not in {x.lower() for x in ordered_subjs}:
            ordered_subjs.append(ns)
        for sb in subj_map.keys():
          ns = normalize_subject_name(sb)
          if ns and ns.lower() not in {x.lower() for x in ordered_subjs}:
            ordered_subjs.append(ns)

        subj_breakdown = []
        for sb_name in ordered_subjs:
          s_info = subj_map.get(sb_name)
          if not s_info:
            for k_m, v_m in subj_map.items():
              if str(k_m).strip().lower() == sb_name.lower():
                s_info = v_m
                break
          s_has = (
              bool(s_info.get("has_data", False))
              if isinstance(s_info, dict)
              else False
          )
          s_pres = (
              float(s_info.get("present_units", 0.0) or 0.0)
              if isinstance(s_info, dict)
              else 0.0
          )
          s_tot = (
              float(s_info.get("total_units", 0.0) or 0.0)
              if isinstance(s_info, dict)
              else 0.0
          )
          s_pct = (
              float(s_info.get("attendance_pct", 0.0) or 0.0)
              if (s_has and isinstance(s_info, dict))
              else 0.0
          )
          s_short = round(max(0.0, float(thresh) - s_pct), 1) if s_has else 0.0
          s_def = s_has and (s_pct < float(thresh))
          s_rec = (
              estimate_recovery_classes(s_pres, s_tot, thresh) if s_def else 0
          )

          if not s_has:
            s_status = "Pending"
          elif s_def:
            s_status = "Defaulter"
          elif s_pct < float(thresh) + 5.0:
            s_status = "Borderline"
          else:
            s_status = "Safe"

          subj_breakdown.append({
              "Subject": sb_name,
              "Present": round(s_pres, 1),
              "Total": round(s_tot, 1),
              "Attendance %": round(s_pct, 1),
              "Shortfall %": s_short,
              "Est. Classes Needed": s_rec,
              "Status": s_status,
              "Has Data": s_has,
          })

        results.append({
            "teacher_email": t_email,
            "class_name": c_name,
            "threshold": thresh,
            "roll_no": s_clean["roll_no"],
            "name": s_clean["name"],
            "email": s_clean["email"],
            "parent_email": s_clean["parent_email"],
            "has_attendance": has_att,
            "present_units": round(pres_u, 1),
            "total_units": round(tot_u, 1),
            "attendance_pct": round(pct, 1),
            "shortfall": shortfall,
            "recovery_classes": rec_cls,
            "status": ov_status,
            "subjects": subj_breakdown,
        })
  return results


# ==========================================
# GMAIL & OPTIONAL TWILIO MESSAGING
# ==========================================
def verify_gmail_login(sender_email: str, app_password: str) -> None:
  cleaned_pw = normalize_app_password(app_password)
  with smtplib.SMTP("smtp.gmail.com", 587, timeout=20) as smtp:
    smtp.starttls()
    smtp.login(sender_email.strip(), cleaned_pw)


def has_twilio_configured() -> bool:
  sid = str(st.session_state.get("twilio_account_sid") or "").strip()
  tok = str(st.session_state.get("twilio_auth_token") or "").strip()
  return bool(sid and tok)


def send_twilio_sms(to_phone_e164: str, body_text: str) -> tuple[bool, str]:
  if TwilioClient is None:
    return False, "twilio package is not installed"
  sid = str(st.session_state.get("twilio_account_sid") or "").strip()
  tok = str(st.session_state.get("twilio_auth_token") or "").strip()
  from_sms = str(st.session_state.get("twilio_sms_from") or "").strip()
  if not (sid and tok and from_sms):
    return False, "Twilio SMS credentials or From number missing"
  if not to_phone_e164:
    return False, "missing or invalid phone number"
  try:
    client = TwilioClient(sid, tok)
    client.messages.create(body=body_text, from_=from_sms, to=to_phone_e164)
    return True, "sent"
  except Exception as exc:
    return False, f"Twilio SMS failed: {exc}"


def send_twilio_whatsapp(
    to_phone_e164: str, body_text: str
) -> tuple[bool, str]:
  if TwilioClient is None:
    return False, "twilio package is not installed"
  sid = str(st.session_state.get("twilio_account_sid") or "").strip()
  tok = str(st.session_state.get("twilio_auth_token") or "").strip()
  from_wa = str(st.session_state.get("twilio_whatsapp_from") or "").strip()
  if not (sid and tok and from_wa):
    return False, "Twilio WhatsApp credentials or From number missing"
  if not to_phone_e164:
    return False, "missing or invalid phone number"
  from_addr = (
      from_wa
      if from_wa.lower().startswith("whatsapp:")
      else f"whatsapp:{from_wa}"
  )
  to_addr = (
      to_phone_e164
      if to_phone_e164.lower().startswith("whatsapp:")
      else f"whatsapp:{to_phone_e164}"
  )
  try:
    client = TwilioClient(sid, tok)
    client.messages.create(body=body_text, from_=from_addr, to=to_addr)
    return True, "sent"
  except Exception as exc:
    return False, f"Twilio WhatsApp failed: {exc}"


def render_message_text(
    template: str,
    name: str,
    attendance: float,
    threshold: int,
    class_name: str,
    roll_no: str = "",
    subject_name: str = "",
) -> str:
  text = str(template)
  replacements = {
      "{name}": str(name),
      "{attendance}": f"{float(attendance):.1f}",
      "{threshold}": str(threshold),
      "{class_name}": str(class_name),
      "{roll_no}": str(roll_no),
      "{subject_name}": str(subject_name),
      "{date}": str(ist_today()),
  }
  for k, v in replacements.items():
    text = text.replace(k, v)
  return text


# ==========================================
# SCHEDULED REMINDER ENGINE (EXACT IST DATE & TIME)
# ==========================================
def parse_reminder_datetime_ist(date_str: str, time_str: str) -> datetime | None:
  try:
    d_part = date.fromisoformat(str(date_str).strip())
    t_raw = str(time_str or "09:00").strip()
    t_parts = t_raw.split(":")
    hh = int(t_parts[0])
    mm = int(t_parts[1]) if len(t_parts) > 1 else 0
    return datetime(
        d_part.year, d_part.month, d_part.day, hh, mm, tzinfo=IST_TZ
    )
  except Exception:
    return None


def execute_reminder_dispatch(
    reminder_obj: dict, trigger_reason: str = "Scheduled IST Time Reached"
) -> tuple[int, int, bool, list[str]]:
  sender_email = str(st.session_state.get("teacher_email") or "").strip()
  app_password = normalize_app_password(
      st.session_state.get("teacher_app_password") or ""
  )
  classes_map: dict[str, dict] = st.session_state.classes or {}

  scope_mode = str(reminder_obj.get("scope_mode") or "Specific Class(es)")
  target_cids = list(reminder_obj.get("class_ids") or [])
  if scope_mode == "Total Classes (All Classes)":
    target_cids = list(classes_map.keys())

  target_classes = [
      classes_map[cid]
      for cid in target_cids
      if cid in classes_map and isinstance(classes_map[cid], dict)
  ]
  if not target_classes and classes_map:
    target_classes = [next(iter(classes_map.values()))]

  class_names_str = (
      ", ".join(str(c.get("name", "Class")) for c in target_classes)
      or "Class"
  )
  rem_title = str(reminder_obj.get("title") or "Class Reminder").strip()
  rem_date_str = str(reminder_obj.get("reminder_date") or ist_today()).strip()
  rem_time_str = str(reminder_obj.get("reminder_time") or "09:00").strip()
  stud_subj_tpl = str(
      reminder_obj.get("student_subject")
      or "Reminder: {title} ({reminder_date} {reminder_time} IST)"
  )
  stud_body_tpl = str(
      reminder_obj.get("student_body")
      or (
          "Dear {name},\n\nReminder for {class_name} (Roll No: {roll_no}):"
          " {title} on {reminder_date} at {reminder_time} IST.\n\nRegards,\nClass"
          " Teacher"
      )
  )
  teach_subj_tpl = str(
      reminder_obj.get("teacher_subject")
      or "Reminder Triggered: {title} ({reminder_date} {reminder_time} IST)"
  )
  teach_body_tpl = str(
      reminder_obj.get("teacher_body")
      or (
          "Hello Teacher,\n\nYour scheduled reminder '{title}' for"
          " {classes_summary} triggered at {reminder_date} {reminder_time}"
          " IST.\nStudent reminders sent: {student_count}.\n\nRegards,\nAttendFlow"
      )
  )

  student_pairs: list[tuple[dict, dict]] = []
  for c_obj in target_classes:
    for st_item in c_obj.get("students") or []:
      if isinstance(st_item, dict):
        student_pairs.append((c_obj, st_item))

  if not sender_email or not app_password:
    return (
        0,
        len(student_pairs),
        False,
        [
            "Missing Teacher Gmail or saved 16-character Gmail App Password"
            " for reminder dispatch."
        ],
    )

  sent_ok = 0
  sent_fail = 0
  teacher_notified = False
  errors: list[str] = []
  sent_names: list[str] = []

  def _fill_student(tpl: str, c_name: str, s_name: str, s_roll: str) -> str:
    rep = {
        "{name}": s_name,
        "{class_name}": c_name,
        "{roll_no}": s_roll,
        "{title}": rem_title,
        "{reminder_date}": rem_date_str,
        "{reminder_time}": rem_time_str,
        "{classes_summary}": class_names_str,
        "{date}": str(ist_today()),
    }
    out = tpl
    for k, v in rep.items():
      out = out.replace(k, v)
    return out

  def _fill_teacher(tpl: str, count_sent: int) -> str:
    rep = {
        "{title}": rem_title,
        "{reminder_date}": rem_date_str,
        "{reminder_time}": rem_time_str,
        "{classes_summary}": class_names_str,
        "{student_count}": str(count_sent),
        "{date}": str(ist_today()),
    }
    out = tpl
    for k, v in rep.items():
      out = out.replace(k, v)
    return out

  try:
    with smtplib.SMTP("smtp.gmail.com", 587, timeout=25) as smtp:
      smtp.starttls()
      smtp.login(sender_email, app_password)

      for idx, (c_obj, st_item) in enumerate(student_pairs):
        c_name = str(c_obj.get("name") or "Class").strip()
        s_name = str(st_item.get("name") or "Student").strip()
        s_roll = str(st_item.get("roll_no") or (idx + 101)).strip()
        s_email = str(st_item.get("email") or "").strip()

        if is_valid_email(s_email):
          try:
            msg_s = EmailMessage()
            msg_s["Subject"] = _fill_student(
                stud_subj_tpl, c_name, s_name, s_roll
            )
            msg_s["From"] = sender_email
            msg_s["To"] = s_email
            msg_s.set_content(
                _fill_student(stud_body_tpl, c_name, s_name, s_roll)
            )
            smtp.send_message(msg_s)
            sent_ok += 1
            sent_names.append(f"{s_name} [{s_email}]")
          except Exception as exc:
            sent_fail += 1
            errors.append(f"{s_name} [{s_email}]: {exc}")
        else:
          sent_fail += 1
          errors.append(f"{s_name} (Roll {s_roll}): missing/invalid Student Email")

      if is_valid_email(sender_email):
        try:
          msg_t = EmailMessage()
          msg_t["Subject"] = _fill_teacher(teach_subj_tpl, sent_ok)
          msg_t["From"] = sender_email
          msg_t["To"] = sender_email
          msg_t.set_content(_fill_teacher(teach_body_tpl, sent_ok))
          smtp.send_message(msg_t)
          teacher_notified = True
        except Exception as t_exc:
          errors.append(f"Teacher notification [{sender_email}]: {t_exc}")
  except Exception as smtp_exc:
    return 0, len(student_pairs), False, [f"Gmail SMTP error: {smtp_exc}"]

  st.session_state.dispatch_history.insert(
      0,
      {
          "timestamp": ist_now().strftime("%Y-%m-%d %H:%M IST"),
          "mail_type": "Scheduled Reminder",
          "class_name": class_names_str,
          "date": str(ist_today()),
          "trigger": (
              f"{trigger_reason}: {rem_title}"
              f" (TeacherNotified={'Yes' if teacher_notified else 'No'})"
          ),
          "cutoff": f"{rem_date_str} {rem_time_str} IST",
          "sent": int(sent_ok + (1 if teacher_notified else 0)),
          "failed": int(sent_fail),
          "recipients": (
              f"Teacher ({sender_email}), " + ", ".join(sent_names[:4])
              if sent_names
              else f"Teacher ({sender_email})"
          ),
      },
  )
  return sent_ok, sent_fail, teacher_notified, errors


def process_due_scheduled_reminders() -> list[str]:
  reminders = st.session_state.get("scheduled_reminders")
  if not isinstance(reminders, list) or not reminders:
    return []

  current_dt = ist_now()
  triggered_notes: list[str] = []
  changed = False

  for rem in reminders:
    if not isinstance(rem, dict):
      continue
    if str(rem.get("status") or "Scheduled") != "Scheduled":
      continue
    target_dt = parse_reminder_datetime_ist(
        str(rem.get("reminder_date") or ""),
        str(rem.get("reminder_time") or "09:00"),
    )
    if target_dt is not None and target_dt <= current_dt:
      ok, fail, t_ok, errs = execute_reminder_dispatch(
          rem,
          trigger_reason=(
              f"Scheduled IST ({rem.get('reminder_date')}"
              f" {rem.get('reminder_time')})"
          ),
      )
      rem["status"] = "Sent"
      rem["sent_at"] = current_dt.strftime("%Y-%m-%d %H:%M IST")
      rem["last_result"] = (
          f"Teacher Notified: {'Yes' if t_ok else 'No'} | Students Sent:"
          f" {ok}, Failed: {fail}"
      )
      changed = True
      err_suffix = f" ({errs[0]})" if errs else ""
      triggered_notes.append(
          f"Reminder '{rem.get('title', 'Reminder')}' triggered at"
          f" {rem['sent_at']} — Teacher Notified: {'Yes' if t_ok else 'No'},"
          f" Student Emails Sent: {ok}, Failed: {fail}{err_suffix}."
      )

  if changed:
    save_persistent_data()
  return triggered_notes


# ==========================================
# ATTENDANCE SHEET PARSING (ALL SUBJECTS + OVERALL TOTAL)
# ==========================================
def parse_attendance_cell_value(val: object) -> tuple[bool, float, float, float]:
  if val is None or (isinstance(val, float) and pd.isna(val)):
    return False, 0.0, 0.0, 0.0
  s = str(val).strip()
  if not s or s.lower() in {
      "-",
      "—",
      "–",
      "na",
      "n/a",
      "null",
      "none",
      "ab",
      "absent",
  }:
    return False, 0.0, 0.0, 0.0

  frac_with_pct = re.match(
      r"^\s*([+-]?\d+(?:\.\d+)?)\s*/\s*([+-]?\d+(?:\.\d+)?)\s*(?:\([^)]*\))?\s*%?\s*$",
      s,
  )
  if frac_with_pct:
    pres = float(frac_with_pct.group(1))
    tot = float(frac_with_pct.group(2))
    if tot > 0:
      pct = round(max(0.0, min(100.0, (pres / tot) * 100.0)), 1)
      return True, pres, tot, pct
    return False, 0.0, 0.0, 0.0

  pct_match = re.match(r"^\s*([+-]?\d+(?:\.\d+)?)\s*%?\s*$", s)
  if pct_match:
    num = float(pct_match.group(1))
    if 0.0 <= num <= 100.0:
      return True, num, 100.0, round(num, 1)
  return False, 0.0, 0.0, 0.0


def load_spreadsheet_dataframe(
    uploaded_file, sheet_name: str | None = None
) -> pd.DataFrame:
  fname = (getattr(uploaded_file, "name", "") or "").lower()
  if fname.endswith(".csv"):
    df = pd.read_csv(uploaded_file)
  else:
    target_sheet = sheet_name if sheet_name is not None else 0
    df = pd.read_excel(uploaded_file, sheet_name=target_sheet)
  df.columns = [str(c).strip() for c in df.columns]
  return df


def _find_attendance_header_row(raw_df: pd.DataFrame) -> int | None:
  max_scan = min(len(raw_df), 35)
  for r_idx in range(max_scan):
    row_vals = [
        re.sub(r"\s+", " ", str(raw_df.iloc[r_idx, c_idx]).strip().lower())
        for c_idx in range(len(raw_df.columns))
        if pd.notna(raw_df.iloc[r_idx, c_idx])
    ]
    has_roll = any(
        x in {
            "roll no",
            "roll_no",
            "roll",
            "rollno",
            "roll no.",
            "seat no",
            "seat no.",
            "prn",
            "id",
        }
        for x in row_vals
    )
    has_name = any(
        x in {
            "name",
            "student name",
            "student_name",
            "name of student",
            "student",
        }
        for x in row_vals
    )
    if has_roll and has_name:
      return r_idx
  return None


def _build_effective_headers(
    raw_df: pd.DataFrame, hdr_idx: int
) -> list[str]:
  n_cols = len(raw_df.columns)
  base_headers = [
      re.sub(r"\s+", " ", str(raw_df.iloc[hdr_idx, c]).strip())
      if pd.notna(raw_df.iloc[hdr_idx, c])
      else ""
      for c in range(n_cols)
  ]
  parent_headers = [""] * n_cols
  if hdr_idx > 0:
    active_parent = ""
    for c in range(n_cols):
      p_val = (
          re.sub(r"\s+", " ", str(raw_df.iloc[hdr_idx - 1, c]).strip())
          if pd.notna(raw_df.iloc[hdr_idx - 1, c])
          else ""
      )
      if p_val and p_val.lower() not in {"nan", "none"}:
        active_parent = p_val
      if active_parent:
        parent_headers[c] = active_parent

  effective: list[str] = []
  for c in range(n_cols):
    bh = base_headers[c]
    ph = parent_headers[c]
    if bh and bh.lower() not in {"nan", "none"}:
      if (
          ph
          and ph.lower() not in bh.lower()
          and bh.lower() in {"tut", "th", "pr", "att", "att.", "total", "%"}
      ):
        effective.append(f"{ph} {bh}".strip())
      else:
        effective.append(bh)
    elif ph and ph.lower() not in {"nan", "none"}:
      effective.append(ph)
    else:
      effective.append("")
  return effective


def _extract_rows_from_attendance_sheet(
    raw_df: pd.DataFrame,
) -> tuple[list[dict], list[str]]:
  hdr_idx = _find_attendance_header_row(raw_df)
  if hdr_idx is None:
    return [], []

  headers_raw = _build_effective_headers(raw_df, hdr_idx)
  non_empty_cols = [c for c, h in enumerate(headers_raw) if h != ""]
  if not non_empty_cols:
    return [], []

  roll_col = None
  name_col = None
  for c in non_empty_cols:
    hl = headers_raw[c].lower()
    if roll_col is None and hl in {
        "roll no",
        "roll_no",
        "roll",
        "rollno",
        "roll no.",
        "seat no",
        "seat no.",
        "prn",
        "id",
    }:
      roll_col = c
    if name_col is None and hl in {
        "name",
        "student name",
        "student_name",
        "name of student",
        "student",
    }:
      name_col = c

  if roll_col is None or name_col is None:
    return [], []

  last_col_idx = non_empty_cols[-1]
  last_col_header = headers_raw[last_col_idx]

  skip_headers = {
      "sr no",
      "sr. no",
      "sr_no",
      "s.no",
      "sno",
      "roll no",
      "roll_no",
      "roll",
      "rollno",
      "roll no.",
      "name",
      "student name",
      "student_name",
      "email",
      "student email",
      "parent email",
      "phone",
      "mobile",
      "overall att.",
      "overall att",
      "overall attendance",
      "overall total",
      "grand total",
  }

  subject_cols: list[tuple[int, str]] = []
  for c in non_empty_cols:
    if c in {roll_col, name_col}:
      continue
    h_norm = normalize_subject_name(headers_raw[c])
    if not h_norm or h_norm.lower() in skip_headers:
      continue
    subject_cols.append((c, h_norm))

  discovered_subjects = [s_name for _, s_name in subject_cols]
  parsed_rows: list[dict] = []

  for r_i in range(hdr_idx + 1, len(raw_df)):
    roll_val = raw_df.iloc[r_i, roll_col]
    name_val = raw_df.iloc[r_i, name_col]
    roll_str = "" if pd.isna(roll_val) else str(roll_val).strip()
    name_str = "" if pd.isna(name_val) else str(name_val).strip()
    if roll_str.endswith(".0"):
      roll_str = roll_str[:-2]

    if not roll_str and not name_str:
      continue
    if name_str.lower() in {
        "total",
        "average",
        "avg",
        "class average",
        "overall",
        "grand total",
    }:
      continue

    has_ov, ov_pres, ov_tot, ov_pct = parse_attendance_cell_value(
        raw_df.iloc[r_i, last_col_idx]
    )

    subj_entries: dict[str, dict] = {}
    for c_idx, s_name in subject_cols:
      s_has, s_pres, s_tot, s_pct = parse_attendance_cell_value(
          raw_df.iloc[r_i, c_idx]
      )
      subj_entries[s_name] = {
          "present_units": round(s_pres, 2) if s_has else 0.0,
          "total_units": round(s_tot, 2) if s_has else 0.0,
          "attendance_pct": round(s_pct, 1) if s_has else 0.0,
          "has_data": s_has,
      }

    if has_ov or any(v["has_data"] for v in subj_entries.values()):
      parsed_rows.append({
          "roll_no": roll_str,
          "name": name_str,
          "has_overall": has_ov,
          "overall_present": ov_pres,
          "overall_total": ov_tot,
          "overall_pct": ov_pct,
          "last_col_header": last_col_header,
          "subjects": subj_entries,
      })

  return parsed_rows, discovered_subjects


def process_uploaded_attendance_files(
    class_obj: dict, uploaded_files: list
) -> tuple[int, int, list[str]]:
  files_processed = 0
  students_updated = 0
  errors: list[str] = []

  students_list: list[dict] = class_obj.setdefault("students", [])
  by_roll = {
      str(s.get("roll_no", "")).strip().lower(): s
      for s in students_list
      if str(s.get("roll_no", "")).strip()
  }
  by_name = {
      str(s.get("name", "")).strip().lower(): s
      for s in students_list
      if str(s.get("name", "")).strip()
  }

  class_subj_list: list[str] = class_obj.setdefault("subjects", [])
  for def_col in DEFAULT_OVERALL_BREAKDOWN_COLS:
    ns = normalize_subject_name(def_col)
    if ns and ns.lower() not in {x.lower() for x in class_subj_list}:
      class_subj_list.insert(0, ns)

  for f in uploaded_files or []:
    fname = getattr(f, "name", "uploaded_file")
    try:
      sheet_names = (
          pd.ExcelFile(f).sheet_names
          if str(fname).lower().endswith(".xlsx")
          else [None]
      )
      file_had_rows = False
      for sh in sheet_names:
        raw_df = (
            pd.read_csv(f, header=None)
            if str(fname).lower().endswith(".csv")
            else pd.read_excel(f, sheet_name=sh, header=None)
        )
        rows_data, disc_subjs = _extract_rows_from_attendance_sheet(raw_df)
        if not rows_data:
          continue
        file_had_rows = True

        for d_s in disc_subjs:
          ns = normalize_subject_name(d_s)
          if ns and ns.lower() not in {x.lower() for x in class_subj_list}:
            class_subj_list.append(ns)

        for item in rows_data:
          r_key = str(item.get("roll_no") or "").strip().lower()
          n_key = str(item.get("name") or "").strip().lower()

          target_st = None
          if r_key and r_key in by_roll:
            target_st = by_roll[r_key]
          elif n_key and n_key in by_name:
            target_st = by_name[n_key]

          if target_st is None:
            new_roll = str(
                item.get("roll_no") or (len(students_list) + 101)
            ).strip()
            new_name = str(
                item.get("name") or f"Student {new_roll}"
            ).strip()
            target_st = sanitize_student_record(
                {
                    "roll_no": new_roll,
                    "name": new_name,
                    "email": "",
                    "parent_email": "",
                    "phone": "",
                    "present_units": 0.0,
                    "total_units": 0.0,
                    "attendance_pct": 0.0,
                    "has_attendance": False,
                    "subjects": {},
                },
                new_roll,
            )
            students_list.append(target_st)
            if target_st["roll_no"].strip():
              by_roll[target_st["roll_no"].strip().lower()] = target_st
            if target_st["name"].strip():
              by_name[target_st["name"].strip().lower()] = target_st

          if item.get("has_overall"):
            target_st["present_units"] = round(
                float(item.get("overall_present", 0.0)), 2
            )
            target_st["total_units"] = round(
                float(item.get("overall_total", 0.0)), 2
            )
            target_st["attendance_pct"] = round(
                float(item.get("overall_pct", 0.0)), 1
            )
            target_st["has_attendance"] = True

          st_subj_map = target_st.setdefault("subjects", {})
          for s_name, s_val in (item.get("subjects") or {}).items():
            ns_key = normalize_subject_name(s_name)
            if ns_key and isinstance(s_val, dict):
              st_subj_map[ns_key] = {
                  "present_units": float(s_val.get("present_units", 0.0)),
                  "total_units": float(s_val.get("total_units", 0.0)),
                  "attendance_pct": float(s_val.get("attendance_pct", 0.0)),
                  "has_data": bool(s_val.get("has_data", False)),
              }

          students_updated += 1

      if file_had_rows:
        files_processed += 1
      else:
        errors.append(
            f"Could not detect 'Roll No' and 'Name' header row in '{fname}'."
        )
    except Exception as exc:
      errors.append(f"Error reading '{fname}': {exc}")

  return files_processed, students_updated, errors


def process_subject_attendance_upload(
    class_obj: dict,
    subject_name: str,
    uploaded_files: list,
    source_column_mode: str = "Auto-detect / Last Column",
) -> tuple[int, int, list[str]]:
  clean_subj = normalize_subject_name(subject_name)
  if not clean_subj:
    return 0, 0, ["Please select a valid subject."]

  files_processed = 0
  students_updated = 0
  errors: list[str] = []

  students_list: list[dict] = class_obj.setdefault("students", [])
  by_roll = {
      str(s.get("roll_no", "")).strip().lower(): s
      for s in students_list
      if str(s.get("roll_no", "")).strip()
  }
  by_name = {
      str(s.get("name", "")).strip().lower(): s
      for s in students_list
      if str(s.get("name", "")).strip()
  }

  class_subj_list: list[str] = class_obj.setdefault("subjects", [])
  if clean_subj.lower() not in {x.lower() for x in class_subj_list}:
    class_subj_list.append(clean_subj)

  for f in uploaded_files or []:
    fname = getattr(f, "name", "uploaded_file")
    try:
      sheet_names = (
          pd.ExcelFile(f).sheet_names
          if str(fname).lower().endswith(".xlsx")
          else [None]
      )
      file_had_rows = False
      for sh in sheet_names:
        raw_df = (
            pd.read_csv(f, header=None)
            if str(fname).lower().endswith(".csv")
            else pd.read_excel(f, sheet_name=sh, header=None)
        )
        hdr_idx = _find_attendance_header_row(raw_df)
        if hdr_idx is None:
          continue

        headers_raw = _build_effective_headers(raw_df, hdr_idx)
        non_empty_cols = [c for c, h in enumerate(headers_raw) if h != ""]
        if not non_empty_cols:
          continue

        roll_col = None
        name_col = None
        for c in non_empty_cols:
          hl = headers_raw[c].lower()
          if roll_col is None and hl in {
              "roll no",
              "roll_no",
              "roll",
              "rollno",
              "roll no.",
              "seat no",
              "seat no.",
              "prn",
              "id",
          }:
            roll_col = c
          if name_col is None and hl in {
              "name",
              "student name",
              "student_name",
              "name of student",
              "student",
          }:
            name_col = c
        if roll_col is None or name_col is None:
          continue

        chosen_col = None
        if (
            source_column_mode != "Auto-detect / Last Column"
            and source_column_mode in headers_raw
        ):
          chosen_col = headers_raw.index(source_column_mode)
        else:
          for c in non_empty_cols:
            if c in {roll_col, name_col}:
              continue
            h_norm = normalize_subject_name(headers_raw[c])
            if h_norm and h_norm.lower() == clean_subj.lower():
              chosen_col = c
              break
          if chosen_col is None:
            chosen_col = non_empty_cols[-1]

        sheet_rows_count = 0
        for r_i in range(hdr_idx + 1, len(raw_df)):
          roll_val = raw_df.iloc[r_i, roll_col]
          name_val = raw_df.iloc[r_i, name_col]
          roll_str = "" if pd.isna(roll_val) else str(roll_val).strip()
          name_str = "" if pd.isna(name_val) else str(name_val).strip()
          if roll_str.endswith(".0"):
            roll_str = roll_str[:-2]
          if not roll_str and not name_str:
            continue
          if name_str.lower() in {
              "total",
              "average",
              "avg",
              "class average",
              "overall",
              "grand total",
          }:
            continue

          has_d, pres_u, tot_u, pct = parse_attendance_cell_value(
              raw_df.iloc[r_i, chosen_col]
          )
          if not has_d:
            continue

          file_had_rows = True
          sheet_rows_count += 1

          r_key = roll_str.lower()
          n_key = name_str.lower()
          target_st = None
          if r_key and r_key in by_roll:
            target_st = by_roll[r_key]
          elif n_key and n_key in by_name:
            target_st = by_name[n_key]

          if target_st is None:
            new_roll = roll_str or str(len(students_list) + 101)
            new_name = name_str or f"Student {new_roll}"
            target_st = sanitize_student_record(
                {
                    "roll_no": new_roll,
                    "name": new_name,
                    "email": "",
                    "parent_email": "",
                    "phone": "",
                    "present_units": 0.0,
                    "total_units": 0.0,
                    "attendance_pct": 0.0,
                    "has_attendance": False,
                    "subjects": {},
                },
                new_roll,
            )
            students_list.append(target_st)
            if target_st["roll_no"].strip():
              by_roll[target_st["roll_no"].strip().lower()] = target_st
            if target_st["name"].strip():
              by_name[target_st["name"].strip().lower()] = target_st

          st_subj_map = target_st.setdefault("subjects", {})
          st_subj_map[clean_subj] = {
              "present_units": round(pres_u, 2),
              "total_units": round(tot_u, 2),
              "attendance_pct": round(pct, 1),
              "has_data": True,
          }
          students_updated += 1

        if sheet_rows_count == 0 and chosen_col is not None:
          errors.append(
              f"No valid attendance values found in column"
              f" '{headers_raw[chosen_col]}' of '{fname}'."
          )

      if file_had_rows:
        files_processed += 1
      elif not errors:
        errors.append(
            f"Could not detect 'Roll No' and 'Name' header row in '{fname}'."
        )
    except Exception as exc:
      errors.append(f"Error reading '{fname}': {exc}")

  return files_processed, students_updated, errors


def compute_subject_summary(
    students: list[dict], subject_name: str, threshold: int = 75
) -> pd.DataFrame:
  clean_subj = normalize_subject_name(subject_name)
  cutoff = float(threshold)
  rows = []

  for idx, s in enumerate(students or []):
    if not isinstance(s, dict):
      continue
    roll = str(s.get("roll_no") or (idx + 101)).strip()
    name = str(s.get("name") or f"Student {roll}").strip()
    email = str(s.get("email") or "").strip()
    parent_email = str(s.get("parent_email") or "").strip()

    subj_map = s.get("subjects") or {}
    s_info = subj_map.get(clean_subj)
    if not isinstance(s_info, dict):
      for k_m, v_m in subj_map.items():
        if (
            str(k_m).strip().lower() == clean_subj.lower()
            and isinstance(v_m, dict)
        ):
          s_info = v_m
          break

    has_d = (
        bool(s_info.get("has_data", False))
        if isinstance(s_info, dict)
        else False
    )
    pres_u = (
        float(s_info.get("present_units", 0.0) or 0.0)
        if isinstance(s_info, dict)
        else 0.0
    )
    tot_u = (
        float(s_info.get("total_units", 0.0) or 0.0)
        if isinstance(s_info, dict)
        else 0.0
    )
    pct = (
        round(
            max(
                0.0,
                min(100.0, float(s_info.get("attendance_pct", 0.0) or 0.0)),
            ),
            1,
        )
        if (has_d and isinstance(s_info, dict))
        else 0.0
    )

    shortfall = round(max(0.0, cutoff - pct), 1) if has_d else 0.0
    is_def = has_d and (pct < cutoff)
    rec_cls = (
        estimate_recovery_classes(pres_u, tot_u, threshold) if is_def else 0
    )

    if not has_d:
      status = "Pending Upload"
    elif is_def:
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
        "present_units": round(pres_u, 1),
        "total_units": round(tot_u, 1),
        "attendance": pct,
        "shortfall": shortfall,
        "recovery_classes": rec_cls,
        "has_attendance": has_d,
        "status": status,
    })

  return pd.DataFrame(rows)


def compute_student_summary(
    students: list[dict], threshold: int = 75
) -> pd.DataFrame:
  cutoff = float(threshold)
  rows = []

  for idx, s in enumerate(students or []):
    if not isinstance(s, dict):
      continue
    roll = str(s.get("roll_no") or (idx + 101)).strip()
    name = str(s.get("name") or f"Student {roll}").strip()
    email = str(s.get("email") or "").strip()
    parent_email = str(s.get("parent_email") or "").strip()
    phone = str(s.get("phone") or "").strip()

    has_pct = bool(s.get("has_attendance", False))
    pres_u = float(s.get("present_units", 0.0) or 0.0) if has_pct else 0.0
    tot_u = float(s.get("total_units", 0.0) or 0.0) if has_pct else 0.0
    pct = (
        round(
            max(
                0.0,
                min(100.0, float(s.get("attendance_pct", 0.0) or 0.0)),
            ),
            1,
        )
        if has_pct
        else 0.0
    )

    shortfall = round(max(0.0, cutoff - pct), 1) if has_pct else 0.0
    is_defaulter = has_pct and (pct < cutoff)
    recovery_cls = (
        estimate_recovery_classes(pres_u, tot_u, threshold)
        if is_defaulter
        else 0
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
        "← Back to Login",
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
    st.subheader(f"Overall & Subject Ring Performance — {rec['name']}")
    st.caption(
        "Circular progress rings show overall attendance and subject-wise"
        " performance."
    )

    ov_left, ov_right = st.columns([1.25, 2.75], gap="medium")
    with ov_left:
      st.markdown(
          render_portal_ring_card_html(
              title_top=f"Overall ({rec['class_name']})",
              pct=(
                  float(rec["attendance_pct"])
                  if rec["has_attendance"]
                  else 0.0
              ),
              present_val=float(rec["present_units"]),
              total_val=float(rec["total_units"]),
              pill_label=rec["status"],
              threshold=int(rec["threshold"]),
          ),
          unsafe_allow_html=True,
      )
    with ov_right:
      st.markdown(
          f"**Required Cutoff:** `{rec['threshold']}%` • **Current Status:**"
          f" `{rec['status']}`"
      )
      if rec["has_attendance"] and rec["status"] == "Defaulter":
        st.warning(
            f"**{rec['name']}** is **{rec['shortfall']:.1f}%** below the"
            f" **{rec['threshold']}%** overall cutoff. Estimated consecutive"
            f" present classes needed: **{rec['recovery_classes']}**."
        )
      elif rec["has_attendance"]:
        st.success(
            f"**{rec['name']}** is currently at or above the"
            f" **{rec['threshold']}%** cutoff."
        )
      else:
        st.info("Overall attendance has not been uploaded yet.")

    subj_rows = rec.get("subjects") or []
    marked_subjs = [r for r in subj_rows if r.get("Has Data")]
    if marked_subjs:
      st.markdown("#### Subject-Wise Attendance Rings")
      cols_cnt = min(4, len(marked_subjs))
      for start_i in range(0, len(marked_subjs), cols_cnt):
        chunk = marked_subjs[start_i : start_i + cols_cnt]
        sc_cols = st.columns(cols_cnt, gap="medium")
        for i, s_item in enumerate(chunk):
          sc_cols[i].markdown(
              render_portal_ring_card_html(
                  title_top=s_item["Subject"],
                  pct=float(s_item["Attendance %"]),
                  present_val=float(s_item["Present"]),
                  total_val=float(s_item["Total"]),
                  pill_label=s_item["Status"],
                  threshold=int(rec["threshold"]),
              ),
              unsafe_allow_html=True,
          )

  with st.container(border=True):
    st.subheader(f"Subject-Wise Table — {rec['name']}")
    subj_rows = rec.get("subjects") or []
    if not subj_rows:
      st.info("No subjects configured or uploaded for this class yet.")
    else:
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

    @keyframes portalRingReveal {
        0% {
            opacity: 0;
            transform: translateY(12px) scale(0.97);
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
    .studio-banner-actions {
        display: flex;
        align-items: center;
        flex-wrap: wrap;
        gap: 0.55rem;
    }
    .studio-banner-btn {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        padding: 0.42rem 0.9rem;
        border-radius: 999px;
        font-size: 0.82rem;
        font-weight: 700;
        text-decoration: none !important;
        color: #ffffff !important;
        background: rgba(255, 255, 255, 0.14);
        border: 1px solid rgba(255, 255, 255, 0.28);
        transition: all 0.16s ease;
        cursor: pointer;
    }
    .studio-banner-btn:hover {
        background: rgba(255, 255, 255, 0.24);
        border-color: rgba(255, 255, 255, 0.45);
        transform: translateY(-1px);
    }
    .studio-banner-btn.logout-btn {
        background: rgba(254, 242, 242, 0.16);
        border-color: rgba(254, 202, 202, 0.45);
        color: #fef2f2 !important;
    }
    .studio-banner-btn.logout-btn:hover {
        background: rgba(220, 38, 38, 0.35);
        border-color: #fca5a5;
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

    .portal-ring-card {
        background: linear-gradient(180deg, #ffffff 0%, #f8fafc 100%);
        border: 1px solid #e2e8f0;
        border-radius: 14px;
        padding: 0.85rem 0.95rem;
        margin-bottom: 0.5rem;
        position: relative;
        animation: portalRingReveal 0.38s cubic-bezier(0.22, 1, 0.36, 1) both;
        transition: transform 0.22s ease, box-shadow 0.22s ease, border-color 0.22s ease;
    }
    .portal-ring-card:hover {
        transform: translateY(-4px);
        box-shadow: 0 14px 24px -12px rgba(15, 23, 42, 0.22);
        border-color: #2563eb;
    }
    .portal-ring-top {
        font-size: 0.78rem;
        font-weight: 700;
        color: #1e293b;
        margin-bottom: 0.42rem;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
    }
    .portal-ring-body {
        position: relative;
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 0.45rem;
    }
    .portal-ring-svg {
        width: 76px;
        height: 76px;
        min-width: 76px;
    }
    .portal-ring-progress {
        transition: stroke-dashoffset 0.72s cubic-bezier(0.22, 1, 0.36, 1);
    }
    .portal-ring-pct {
        position: absolute;
        left: 14px;
        top: 28px;
        width: 48px;
        text-align: center;
        font-size: 0.76rem;
        font-weight: 800;
    }
    .portal-ring-pill {
        background: #e2e8f0;
        color: #1e293b;
        font-size: 0.72rem;
        font-weight: 600;
        padding: 0.24rem 0.65rem;
        border-radius: 999px;
        text-align: center;
    }
    .portal-ring-frac {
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
_handle_banner_query_actions()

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
      "PostgreSQL Cloud Synced"
      if db_connected
      else f"Local SQLite ({LOCAL_DB_PATH.name})"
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
                Storage: {storage_badge} • Timezone: IST (Asia/Kolkata)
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
              st.session_state.slot7_subpage_open = False
              st.session_state.nav_stack = []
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
              st.session_state.slot7_subpage_open = False
              st.session_state.nav_stack = []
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
            st.session_state.slot7_subpage_open = False
            st.session_state.nav_stack = []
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
              <div class="studio-banner-actions">
                  <a class="studio-banner-btn" href="?af_action=back" target="_self">← Back</a>
                  <span class="studio-badge">Alert Limit: &lt; {class_threshold}%</span>
                  <a class="studio-banner-btn logout-btn" href="?af_action=logout" target="_self">Logout</a>
              </div>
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
          push_nav_state()
          st.session_state.current_view = slot["id"]
          if slot["id"] == "slot_7":
            st.session_state.slot7_subpage_open = False
          st.rerun()

  st.stop()

# ==========================================
# PAGE 3: SUB-PAGES FOR EACH SLOT
# ==========================================
active_slot_meta = next(
    (s for s in SLOTS_CONFIG if s["id"] == st.session_state.current_view),
    SLOTS_CONFIG[0],
)

subpage_title_extra = ""
if (
    st.session_state.current_view == "slot_7"
    and st.session_state.get("slot7_subpage_open")
    and st.session_state.get("slot7_selected_subject")
):
  subpage_title_extra = f" • {st.session_state.slot7_selected_subject} Subpage"

st.markdown(
    f"""
    <div class="studio-banner">
        <div class="studio-banner-row">
            <div>
                <div class="studio-brand">{active_cls['name']} • SLOT {active_slot_meta['step']} • {active_slot_meta['circle_label']}{subpage_title_extra}</div>
                <h1 class="studio-title">{active_slot_meta['title']}</h1>
            </div>
            <div class="studio-banner-actions">
                <a class="studio-banner-btn" href="?af_action=back" target="_self">← Back</a>
                <span class="studio-badge">{active_cls['name']} • Limit &lt; {class_threshold}%</span>
                <a class="studio-banner-btn logout-btn" href="?af_action=logout" target="_self">Logout</a>
            </div>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

nav_cols = st.columns(
    [0.85, 0.95, 0.62, 0.62, 0.62, 0.62, 0.62, 0.62, 0.62, 0.72, 0.72],
    gap="small",
)
with nav_cols[0]:
  if st.button("← Back", key="sp_nav_back", use_container_width=True):
    go_one_step_back()
    st.rerun()

with nav_cols[1]:
  if st.button("All Slots", key="sp_nav_hub", use_container_width=True):
    push_nav_state()
    st.session_state.current_view = "hub"
    st.session_state.slot7_subpage_open = False
    st.rerun()

for idx, slot_item in enumerate(SLOTS_CONFIG):
  with nav_cols[idx + 2]:
    is_here = st.session_state.current_view == slot_item["id"]
    if st.button(
        f"S{slot_item['step']}",
        help=f"Slot {slot_item['step']}: {slot_item['title']}",
        key=f"sp_nav_{slot_item['id']}",
        type="primary" if is_here else "secondary",
        use_container_width=True,
    ):
      if not is_here:
        push_nav_state()
      st.session_state.current_view = slot_item["id"]
      if slot_item["id"] == "slot_7":
        st.session_state.slot7_subpage_open = False
      st.rerun()

with nav_cols[9]:
  if st.button("Clear %", key="sp_clear_pct_btn", use_container_width=True):
    if (
        st.session_state.current_view == "slot_7"
        and st.session_state.get("slot7_subpage_open")
        and st.session_state.get("slot7_selected_subject")
    ):
      clear_subject_attendance(
          active_cls, st.session_state.slot7_selected_subject
      )
    else:
      clear_active_class_percentages()
    st.rerun()

with nav_cols[10]:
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
        " TH Att.`, `Overall PR Att.`) and all subject columns are routed to"
        " the **Subject slot (Slot 04)**."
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
            key="slot2_select_active_btn",
            on_click=_select_active_class_slot2,
            use_container_width=True,
        )

      chosen_ids = list(st.session_state.get(notice_sel_key) or [])
      for cid in chosen_ids:
        c_obj = classes_map.get(cid)
        if not isinstance(c_obj, dict):
          continue
        for s_item in c_obj.get("students") or []:
          if isinstance(s_item, dict):
            target_pairs.append((c_obj, s_item))
      scope_label = (
          f"Class Notice ({len(chosen_ids)} class(es), {len(target_pairs)}"
          " student(s))"
      )

    inc_parent_chk = st.checkbox(
        "Also send separate Parent Message ('Dear Parent of {name}') to"
        " selected recipient(s)",
        value=bool(st.session_state.include_parent_in_personal),
        key="slot2_include_parent_chk",
    )
    if inc_parent_chk != st.session_state.include_parent_in_personal:
      st.session_state.include_parent_in_personal = inc_parent_chk
      st.rerun()

    preset_choice = st.selectbox(
        "Message Preset",
        options=list(PERSONAL_PRESETS.keys()),
        key="slot2_preset_select",
    )
    preset_obj = PERSONAL_PRESETS[preset_choice]

    st.caption(
        "Edit the **Student Message** and **Parent Message** independently"
        " below. Available placeholders: `{name}`, `{class_name}`, `{roll_no}`,"
        " `{date}`."
    )

    msg_col_s, msg_col_p = st.columns(2, gap="large")
    with msg_col_s:
      st.markdown("#### Student Message (`Dear {name}`)")
      stud_p_subj = st.text_input(
          "Student Email Subject",
          value=preset_obj["student_subject"],
          key=f"slot2_stud_subj_{preset_choice}",
      )
      stud_p_body = st.text_area(
          "Student Email Body",
          value=preset_obj["student_body"],
          height=175,
          key=f"slot2_stud_body_{preset_choice}",
      )

    with msg_col_p:
      st.markdown("#### Parent Message (`Dear Parent of {name}`)")
      par_p_subj = st.text_input(
          "Parent Email Subject",
          value=preset_obj["parent_subject"],
          key=f"slot2_par_subj_{preset_choice}",
          disabled=not st.session_state.include_parent_in_personal,
      )
      par_p_body = st.text_area(
          "Parent Email Body",
          value=preset_obj["parent_body"],
          height=175,
          key=f"slot2_par_body_{preset_choice}",
          disabled=not st.session_state.include_parent_in_personal,
      )

    if target_pairs:
      prev_cls, prev_st = target_pairs[0]
      prev_rep = {
          "name": str(prev_st.get("name", "Student")).strip(),
          "class_name": str(prev_cls.get("name", "Class")).strip(),
          "roll_no": str(prev_st.get("roll_no", "101")).strip(),
          "date": today_ist_str,
      }
      with st.expander(
          f"Preview Message for {prev_rep['name']} ({prev_rep['class_name']})",
          expanded=False,
      ):
        pv1, pv2 = st.columns(2, gap="large")
        with pv1:
          st.markdown("**Student Message Preview:**")
          r_ss = stud_p_subj
          r_sb = stud_p_body
          for k, v in prev_rep.items():
            r_ss = r_ss.replace(f"{{{k}}}", v)
            r_sb = r_sb.replace(f"{{{k}}}", v)
          st.markdown(f"*Subject:* {r_ss}")
          st.text(r_sb)
        with pv2:
          st.markdown("**Parent Message Preview:**")
          if st.session_state.include_parent_in_personal:
            r_ps = par_p_subj
            r_pb = par_p_body
            for k, v in prev_rep.items():
              r_ps = r_ps.replace(f"{{{k}}}", v)
              r_pb = r_pb.replace(f"{{{k}}}", v)
            st.markdown(f"*Subject:* {r_ps}")
            st.text(r_pb)
          else:
            st.caption(
                "Parent message toggle is off. Enable it above to send a"
                " separate parent message."
            )

    if st.button(
        "Send Personal / Class Email",
        type="primary",
        key="slot2_send_btn",
        disabled=(len(target_pairs) == 0 or not stud_p_body.strip()),
        use_container_width=True,
    ):
      with st.spinner("Sending separate Student & Parent emails..."):
        ok, fail, send_errs = send_personal_notification_emails(
            student_subject=stud_p_subj,
            student_body=stud_p_body,
            parent_subject=par_p_subj,
            parent_body=par_p_body,
            target_pairs=target_pairs,
            include_parent=bool(st.session_state.include_parent_in_personal),
            trigger_label=scope_label,
        )
      st.session_state.last_banner_msg = (
          f"{scope_label}: Sent {ok} email(s), {fail} failed."
      )
      st.success(f"Sent {ok} email(s), {fail} failed.")
      for err in send_errs[:5]:
        st.error(err)

# ------------------------------------------
# SLOT 03: SCHEDULED REMINDERS (IST DATE & TIME)
# ------------------------------------------
elif st.session_state.current_view == "slot_6":
  classes_map: dict[str, dict] = st.session_state.classes
  all_class_ids = list(classes_map.keys())
  now_ist = ist_now()
  today_ist = now_ist.date()

  with st.container(border=True):
    st.subheader("Schedule New Reminder (IST Date & Exact Time)")
    st.caption(
        "Choose **Specific Class(es)** or **Total Classes (All Classes)** and"
        " set both the **Reminder Date** and **Reminder Time (IST)**."
        " Reminder emails go to the **Teacher** and **Students** only when"
        " that IST date and time arrives."
    )

    rem_title = st.text_input(
        "Reminder Title",
        placeholder="e.g., Lab Manual Submission & Attendance Check",
        key="rem_new_title",
    )

    scope_choice = st.radio(
        "Target Classes",
        options=["Specific Class(es)", "Total Classes (All Classes)"],
        horizontal=True,
        key="rem_new_scope",
    )

    selected_rem_cids: list[str] = []
    if scope_choice == "Specific Class(es)":
      selected_rem_cids = st.multiselect(
          "Select Class(es)",
          options=all_class_ids,
          default=[active_cls["id"]] if active_cls["id"] in all_class_ids else [],
          format_func=lambda cid: (
              f"{classes_map[cid]['name']}"
              f" ({len(classes_map[cid].get('students') or [])} students)"
          ),
          key="rem_new_class_ids",
      )
    else:
      st.info(
          f"Will target **Total Classes ({len(all_class_ids)} class(es))**:"
          f" {', '.join(classes_map[c]['name'] for c in all_class_ids)}."
      )

    dt_col1, dt_col2 = st.columns(2)
    with dt_col1:
      rem_date_val = st.date_input(
          "Reminder Date (IST)",
          value=today_ist,
          min_value=date(2020, 1, 1),
          key="rem_new_date",
      )
    with dt_col2:
      default_hh = min(23, (now_ist.hour + 1) % 24)
      rem_time_val = st.time_input(
          "Reminder Time (IST — HH:MM)",
          value=time(default_hh, 0),
          key="rem_new_time",
      )

    rem_stud_subj = st.text_input(
        "Student Reminder Email Subject",
        value="Reminder: {title} ({reminder_date} {reminder_time} IST)",
        key="rem_new_stud_subj",
    )
    rem_stud_body = st.text_area(
        "Student Reminder Email Body",
        value=(
            "Dear {name},\n\nThis is a reminder for {class_name} (Roll No:"
            " {roll_no}) regarding {title} scheduled on {reminder_date} at"
            " {reminder_time} IST.\n\nRegards,\nClass Teacher"
        ),
        height=130,
        key="rem_new_stud_body",
    )
    rem_teach_subj = st.text_input(
        "Teacher Notification Email Subject",
        value="Teacher Reminder Due: {title} ({reminder_date} {reminder_time} IST)",
        key="rem_new_teach_subj",
    )
    rem_teach_body = st.text_area(
        "Teacher Notification Email Body",
        value=(
            "Hello Teacher,\n\nYour scheduled reminder '{title}' for"
            " {classes_summary} is now due ({reminder_date} {reminder_time}"
            " IST).\nReminder emails were sent to {student_count}"
            " student(s).\n\nRegards,\nAttendFlow Studio"
        ),
        height=120,
        key="rem_new_teach_body",
    )

    if st.button(
        "Save Scheduled Reminder",
        type="primary",
        key="rem_save_btn",
        use_container_width=True,
    ):
      clean_title = rem_title.strip()
      if not clean_title:
        st.warning("Please enter a Reminder Title.")
      elif scope_choice == "Specific Class(es)" and not selected_rem_cids:
        st.warning("Please select at least one class or choose Total Classes.")
      else:
        date_str = rem_date_val.strftime("%Y-%m-%d")
        time_str = rem_time_val.strftime("%H:%M")
        target_dt = parse_reminder_datetime_ist(date_str, time_str)
        is_already_due = target_dt is not None and target_dt <= ist_now()

        new_rem = {
            "id": f"rem_{int(ist_now().timestamp() * 1000)}",
            "title": clean_title,
            "scope_mode": scope_choice,
            "class_ids": (
                list(all_class_ids)
                if scope_choice == "Total Classes (All Classes)"
                else list(selected_rem_cids)
            ),
            "reminder_date": date_str,
            "reminder_time": time_str,
            "student_subject": rem_stud_subj,
            "student_body": rem_stud_body,
            "teacher_subject": rem_teach_subj,
            "teacher_body": rem_teach_body,
            "status": "Scheduled",
            "created_at": ist_now().strftime("%Y-%m-%d %H:%M IST"),
            "sent_at": "",
            "last_result": "",
        }
        st.session_state.scheduled_reminders.insert(0, new_rem)
        save_persistent_data()

        if is_already_due:
          st.info(
              f"Saved reminder '{clean_title}' for {date_str} {time_str} IST"
              " (this timestamp has already arrived). Checking & dispatching"
              " now..."
          )
          due_now = process_due_scheduled_reminders()
          for d_msg in due_now:
            st.success(d_msg)
        else:
          st.success(
              f"Scheduled '{clean_title}' for {date_str} at {time_str} IST."
              " Emails to the teacher and students will go out once that IST"
              " date and time arrives."
          )
        st.rerun()

  with st.container(border=True):
    st.subheader("Scheduled & Dispatched Reminders")
    reminders_list = st.session_state.get("scheduled_reminders", [])
    if not reminders_list:
      st.info("No reminders scheduled yet.")
    else:
      for idx_r, r_item in enumerate(list(reminders_list)):
        if not isinstance(r_item, dict):
          continue
        r_scope = str(r_item.get("scope_mode", "Specific Class(es)"))
        r_cids = r_item.get("class_ids") or []
        r_cnames = [
            classes_map[c]["name"] for c in r_cids if c in classes_map
        ]
        scope_desc = (
            "Total Classes (" + ", ".join(r_cnames) + ")"
            if r_scope == "Total Classes (All Classes)"
            else (", ".join(r_cnames) if r_cnames else "Selected Class(es)")
        )
        r_status = str(r_item.get("status", "Scheduled"))
        r_dt_str = (
            f"{r_item.get('reminder_date', '')}"
            f" {r_item.get('reminder_time', '')} IST"
        )

        with st.container(border=True):
          rc1, rc2, rc3 = st.columns(
              [2.6, 1.0, 0.8], vertical_alignment="center"
          )
          with rc1:
            st.markdown(
                f"**{r_item.get('title', 'Reminder')}** • `{r_status}`"
            )
            st.caption(
                f"When: **{r_dt_str}** • Scope: **{scope_desc}**"
                + (
                    f" • Sent: {r_item.get('sent_at')}"
                    if r_item.get("sent_at")
                    else ""
                )
            )
            if r_item.get("last_result"):
              st.caption(f"Result: {r_item.get('last_result')}")
          with rc2:
            if st.button(
                "Send Now",
                key=f"rem_send_now_{r_item.get('id', idx_r)}",
                use_container_width=True,
            ):
              ok, fail, t_ok, errs = execute_reminder_dispatch(
                  r_item, trigger_reason="Manual Send Now"
              )
              r_item["status"] = "Sent"
              r_item["sent_at"] = ist_now().strftime("%Y-%m-%d %H:%M IST")
              r_item["last_result"] = (
                  f"Teacher Notified: {'Yes' if t_ok else 'No'} | Students"
                  f" Sent: {ok}, Failed: {fail}"
              )
              save_persistent_data()
              st.success(
                  f"Dispatched '{r_item.get('title')}': Teacher Notified="
                  f"{t_ok}, Student Emails Sent={ok}, Failed={fail}."
              )
              for e in errs[:5]:
                st.error(e)
              st.rerun()
          with rc3:
            if st.button(
                "Delete",
                key=f"rem_del_{r_item.get('id', idx_r)}",
                use_container_width=True,
            ):
              st.session_state.scheduled_reminders.pop(idx_r)
              save_persistent_data()
              st.rerun()

# ------------------------------------------
# SLOT 04: SUBJECT ICONS & DEDICATED SUBJECT SUBPAGES
# ------------------------------------------
elif st.session_state.current_view == "slot_7":
  render_quick_class_switcher(active_cls, key_prefix="slot7")

  raw_subjects = active_cls.get("subjects") or []
  subject_options: list[str] = []
  for def_c in DEFAULT_OVERALL_BREAKDOWN_COLS:
    ns = normalize_subject_name(def_c)
    if ns and ns.lower() not in {x.lower() for x in subject_options}:
      subject_options.append(ns)
  for s_raw in raw_subjects:
    ns = normalize_subject_name(s_raw)
    if ns and ns.lower() not in {x.lower() for x in subject_options}:
      subject_options.append(ns)
  for s_rec in class_students:
    if isinstance(s_rec, dict) and isinstance(s_rec.get("subjects"), dict):
      for sk in s_rec["subjects"].keys():
        ns = normalize_subject_name(sk)
        if ns and ns.lower() not in {x.lower() for x in subject_options}:
          subject_options.append(ns)
  active_cls["subjects"] = list(subject_options)

  cur_sel_subj = normalize_subject_name(
      st.session_state.get("slot7_selected_subject", "")
  )
  if not cur_sel_subj or cur_sel_subj.lower() not in {
      x.lower() for x in subject_options
  }:
    cur_sel_subj = subject_options[0] if subject_options else "Overall TUT Att."
    st.session_state.slot7_selected_subject = cur_sel_subj
  else:
    cur_sel_subj = next(
        x for x in subject_options if x.lower() == cur_sel_subj.lower()
    )
    st.session_state.slot7_selected_subject = cur_sel_subj

  subpage_open = bool(st.session_state.get("slot7_subpage_open", False))

  if not subpage_open:
    with st.container(border=True):
      st.subheader(
          f"Upload Total Subjects Attendance Sheet — {active_cls['name']}"
      )
      st.caption(
          "Upload one `.csv` or `.xlsx` file containing **all subjects** (plus"
          " `Overall TUT Att.`, `Overall TH Att.`, `Overall PR Att.`). Every"
          " detected subject column will be stored and its icon below updated"
          " immediately."
      )
      all_subj_files = st.file_uploader(
          "Upload Total Subjects Sheet(s) (.csv / .xlsx)",
          type=["csv", "xlsx"],
          accept_multiple_files=True,
          key=f"slot7_total_subjects_uploader_{active_cls['id']}",
      )
      if st.button(
          f"Process Total Subjects Sheet ({len(all_subj_files or [])} File(s))",
          type="primary",
          key=f"slot7_process_total_subjects_btn_{active_cls['id']}",
          disabled=(not all_subj_files),
          use_container_width=True,
      ):
        f_ok, st_ok, up_errs = process_uploaded_attendance_files(
            active_cls, list(all_subj_files or [])
        )
        for err_m in up_errs:
          st.warning(err_m)
        if st_ok > 0:
          save_persistent_data()
          st.session_state.last_banner_msg = (
              f"[{active_cls['name']}] Processed {f_ok} total-subjects file(s)"
              f" and updated {st_ok} student record(s) across all detected"
              " subjects."
          )
          st.rerun()
        elif not up_errs:
          st.warning(
              "No valid attendance rows found in the uploaded total-subjects"
              " file(s)."
          )

    with st.container(border=True):
      st.subheader(f"Subject Icons — {active_cls['name']}")
      st.caption(
          "Press any **Subject Icon / Button** below to open that subject's"
          " **Defaulters & Sheet Upload Subpage**."
      )

      if subject_options:
        per_row = min(4, len(subject_options))
        for start_idx in range(0, len(subject_options), per_row):
          row_subjs = subject_options[start_idx : start_idx + per_row]
          icon_cols = st.columns(per_row, gap="small")
          for c_i, subj_lbl in enumerate(row_subjs):
            s_df_tmp = compute_subject_summary(
                class_students, subj_lbl, threshold=class_threshold
            )
            s_def_cnt = (
                int((s_df_tmp["status"] == "Defaulter").sum())
                if not s_df_tmp.empty
                else 0
            )
            with icon_cols[c_i]:
              st.markdown(
                  f"""
                  <div style="display:flex;align-items:center;gap:0.55rem;margin-bottom:0.35rem;">
                      <div class="slot-guide-circle" style="width:44px;height:44px;min-width:44px;font-size:0.58rem;">
                          {format_circle_badge_text(subj_lbl)}
                      </div>
                      <div style="font-size:0.78rem;font-weight:700;color:#0f172a;">
                          Defaulters: {s_def_cnt}
                      </div>
                  </div>
                  """,
                  unsafe_allow_html=True,
              )
              if st.button(
                  f"{subj_lbl} ({s_def_cnt})",
                  key=f"slot7_open_subpage_btn_{active_cls['id']}_{start_idx}_{c_i}",
                  type="primary",
                  use_container_width=True,
              ):
                push_nav_state()
                st.session_state.slot7_selected_subject = subj_lbl
                st.session_state.slot7_subpage_open = True
                save_persistent_data()
                st.rerun()

      st.divider()
      add_c1, add_c2, add_c3 = st.columns(
          [1.8, 1.0, 1.2], vertical_alignment="bottom"
      )
      with add_c1:
        new_subj_in = st.text_input(
            "Add Subject Column",
            placeholder="e.g., Data Structures, Lab 2",
            key=f"slot7_new_subj_input_{active_cls['id']}",
        )
      with add_c2:
        if st.button(
            "Add Subject",
            type="primary",
            key=f"slot7_add_subj_btn_{active_cls['id']}",
            use_container_width=True,
        ):
          ok_a, msg_a = add_subject_to_class(active_cls, new_subj_in)
          if ok_a:
            st.session_state.slot7_selected_subject = normalize_subject_name(
                new_subj_in
            )
            save_persistent_data()
            st.success(msg_a)
            st.rerun()
          else:
            st.warning(msg_a)
      with add_c3:
        del_target = st.selectbox(
            "Delete Subject",
            options=[""] + subject_options,
            key=f"slot7_del_subj_select_{active_cls['id']}",
        )
        if del_target and st.button(
            f"Delete '{del_target}'",
            key=f"slot7_del_subj_btn_{active_cls['id']}",
            use_container_width=True,
        ):
          ok_d, msg_d = delete_subject_from_class(active_cls, del_target)
          if ok_d:
            if (
                st.session_state.slot7_selected_subject.lower()
                == del_target.lower()
            ):
              st.session_state.slot7_selected_subject = (
                  active_cls["subjects"][0]
                  if active_cls.get("subjects")
                  else "Overall TUT Att."
              )
            save_persistent_data()
            st.success(msg_d)
            st.rerun()
          else:
            st.warning(msg_d)

  else:
    with st.container(border=True):
      back_c1, back_c2 = st.columns([1.2, 2.8], vertical_alignment="center")
      with back_c1:
        if st.button(
            "← Back",
            type="primary",
            key=f"slot7_back_icons_btn_{active_cls['id']}",
            use_container_width=True,
        ):
          go_one_step_back()
          st.rerun()
      with back_c2:
        st.markdown(
            f"### {cur_sel_subj} Subpage — {active_cls['name']}"
        )

    subj_summary_df = compute_subject_summary(
        class_students, cur_sel_subj, threshold=class_threshold
    )
    subj_defaulters_df = (
        subj_summary_df[subj_summary_df["status"] == "Defaulter"].copy()
        if not subj_summary_df.empty
        else pd.DataFrame()
    )

    with st.container(border=True):
      st.subheader(
          f"Defaulters for {cur_sel_subj} (< {class_threshold}%) —"
          f" {active_cls['name']}"
      )

      if subj_defaulters_df.empty:
        st.success(
            f"No defaulters below {class_threshold}% in **{cur_sel_subj}**"
            f" for {active_cls['name']}."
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
                    f"{cur_sel_subj} %", format="%.1f%%"
                ),
                "shortfall": st.column_config.NumberColumn(
                    "Shortfall %", format="%.1f%%"
                ),
                "recovery_classes": st.column_config.NumberColumn(
                    "Est. Classes Needed", format="%d"
                ),
            },
        )

        inc_par_s7 = st.checkbox(
            "Also send Parent Alert ('Dear Parent of {name}') alongside Student"
            " Alert ('Dear {name}')",
            value=bool(
                st.session_state.get("slot7_include_parent_alert", True)
            ),
            key=f"slot7_inc_parent_chk_{active_cls['id']}",
        )
        if inc_par_s7 != st.session_state.slot7_include_parent_alert:
          st.session_state.slot7_include_parent_alert = inc_par_s7
          save_persistent_data()

        s7_ss = st.text_input(
            "Subject Student Alert Subject",
            value=st.session_state.subject_student_subject_template,
            key=f"slot7_ss_{active_cls['id']}",
        )
        s7_sb = st.text_area(
            "Subject Student Alert Body",
            value=st.session_state.subject_student_body_template,
            height=115,
            key=f"slot7_sb_{active_cls['id']}",
        )
        s7_ps = st.text_input(
            "Subject Parent Alert Subject",
            value=st.session_state.subject_parent_subject_template,
            key=f"slot7_ps_{active_cls['id']}",
            disabled=not inc_par_s7,
        )
        s7_pb = st.text_area(
            "Subject Parent Alert Body",
            value=st.session_state.subject_parent_body_template,
            height=115,
            key=f"slot7_pb_{active_cls['id']}",
            disabled=not inc_par_s7,
        )

        sa1, sa2 = st.columns(2)
        with sa1:
          if st.button(
              "Save Subject Alert Templates",
              key=f"slot7_save_tpl_{active_cls['id']}",
              use_container_width=True,
          ):
            st.session_state.subject_student_subject_template = s7_ss
            st.session_state.subject_student_body_template = s7_sb
            st.session_state.subject_parent_subject_template = s7_ps
            st.session_state.subject_parent_body_template = s7_pb
            save_persistent_data()
            st.success("Subject alert templates saved!")
        with sa2:
          if st.button(
              f"Send {cur_sel_subj} Alerts to {len(subj_defaulters_df)}"
              " Defaulter(s)",
              type="primary",
              key=f"slot7_send_alerts_{active_cls['id']}",
              use_container_width=True,
          ):
            st.session_state.subject_student_subject_template = s7_ss
            st.session_state.subject_student_body_template = s7_sb
            st.session_state.subject_parent_subject_template = s7_ps
            st.session_state.subject_parent_body_template = s7_pb
            with st.spinner(
                f"Sending {cur_sel_subj} low-attendance alerts..."
            ):
              ok, fail, send_errs = dispatch_subject_defaulter_emails(
                  defaulters_df=subj_defaulters_df,
                  subject_name=cur_sel_subj,
                  class_obj=active_cls,
                  include_parent=bool(inc_par_s7),
                  student_subj_tpl=s7_ss,
                  student_body_tpl=s7_sb,
                  parent_subj_tpl=s7_ps,
                  parent_body_tpl=s7_pb,
              )
            st.success(f"Sent {ok} subject alert email(s), {fail} failed.")
            for e in send_errs[:5]:
              st.error(e)

    with st.container(border=True):
      st.subheader(
          f"Upload Attendance Sheet for {cur_sel_subj} — {active_cls['name']}"
      )
      st.caption(
          f"Upload a `.csv` or `.xlsx` sheet for **{cur_sel_subj}**. It"
          f" matches the `{cur_sel_subj}` column if present, or uses the"
          " chosen/last column."
      )
      subj_upload_files = st.file_uploader(
          f"Subject Sheet Upload ({cur_sel_subj})",
          type=["csv", "xlsx"],
          accept_multiple_files=True,
          key=f"slot7_subj_file_uploader_{active_cls['id']}_{cur_sel_subj}",
      )
      col_pick_options = ["Auto-detect / Last Column"]
      if subj_upload_files:
        try:
          first_f = subj_upload_files[0]
          preview_df = load_spreadsheet_dataframe(first_f)
          for c_name in preview_df.columns:
            if c_name and c_name not in col_pick_options:
              col_pick_options.append(c_name)
        except Exception:
          pass

      chosen_subj_col = st.selectbox(
          "Attendance Value Column in Uploaded Sheet",
          options=col_pick_options,
          key=f"slot7_subj_col_select_{active_cls['id']}_{cur_sel_subj}",
      )

      if st.button(
          f"Upload & Refresh {cur_sel_subj} Defaulters"
          f" ({len(subj_upload_files or [])} File(s))",
          type="primary",
          key=f"slot7_upload_subj_btn_{active_cls['id']}_{cur_sel_subj}",
          disabled=(not subj_upload_files),
          use_container_width=True,
      ):
        f_ok, st_ok, up_errs = process_subject_attendance_upload(
            class_obj=active_cls,
            subject_name=cur_sel_subj,
            uploaded_files=list(subj_upload_files or []),
            source_column_mode=chosen_subj_col,
        )
        for err_m in up_errs:
          st.warning(err_m)
        if st_ok > 0:
          save_persistent_data()
          st.session_state.last_banner_msg = (
              f"[{active_cls['name']}] Updated {cur_sel_subj} attendance for"
              f" {st_ok} student record(s) across {f_ok} file(s)."
          )
          st.rerun()
        elif not up_errs:
          st.warning(
              "No valid student attendance rows found in uploaded file(s)."
          )

    with st.container(border=True):
      st.subheader(
          f"All Students in {cur_sel_subj} — {active_cls['name']}"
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
                    "recovery_classes",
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
                    f"{cur_sel_subj} %", format="%.1f%%"
                ),
                "shortfall": st.column_config.NumberColumn(
                    "Shortfall %", format="%.1f%%"
                ),
                "recovery_classes": st.column_config.NumberColumn(
                    "Est. Classes Needed", format="%d"
                ),
                "status": "Status",
            },
        )
      else:
        st.info("No students in this class yet.")

# ------------------------------------------
# SLOT 05: TRACE EMAILS
# ------------------------------------------
elif st.session_state.current_view == "slot_4":
  render_quick_class_switcher(active_cls, key_prefix="slot4")
  with st.container(border=True):
    st.subheader("Email Dispatch Trace Log")
    history = st.session_state.dispatch_history
    if not history:
      st.info(
          "No emails have been dispatched yet. Attendance alerts, personal"
          " notifications, and scheduled reminders will appear here."
      )
    else:
      hist_df = pd.DataFrame(history)
      all_classes_in_log = (
          ["All Classes"]
          + sorted(
              hist_df["class_name"].dropna().unique().tolist()
              if "class_name" in hist_df.columns
              else []
          )
      )
      all_types_in_log = (
          ["All Types"]
          + sorted(
              hist_df["mail_type"].dropna().unique().tolist()
              if "mail_type" in hist_df.columns
              else []
          )
      )

      f_c1, f_c2 = st.columns(2)
      with f_c1:
        default_cls_idx = (
            all_classes_in_log.index(active_cls["name"])
            if active_cls["name"] in all_classes_in_log
            else 0
        )
        cls_filter = st.selectbox(
            "Filter by Class",
            options=all_classes_in_log,
            index=default_cls_idx,
            key="trace_class_filter",
        )
      with f_c2:
        type_filter = st.selectbox(
            "Filter by Email Type",
            options=all_types_in_log,
            key="trace_type_filter",
        )

      view_df = hist_df.copy()
      if cls_filter != "All Classes" and "class_name" in view_df.columns:
        view_df = view_df[view_df["class_name"] == cls_filter]
      if type_filter != "All Types" and "mail_type" in view_df.columns:
        view_df = view_df[view_df["mail_type"] == type_filter]

      st.dataframe(view_df, use_container_width=True, hide_index=True)

      c_exp, c_clr = st.columns(2)
      with c_exp:
        st.download_button(
            "Download Trace Log CSV",
            data=view_df.to_csv(index=False).encode("utf-8"),
            file_name=f"email_trace_log_{ist_today()}.csv",
            mime="text/csv",
            use_container_width=True,
        )
      with c_clr:
        if st.button(
            "Clear Trace History",
            key="clear_trace_btn",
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
  with st.container(border=True):
    st.subheader(f"Add Student Info to {active_cls['name']}")
    with st.form(
        f"add_student_form_{active_cls['id']}", clear_on_submit=True
    ):
      f1, f2 = st.columns(2)
      with f1:
        s_roll = st.text_input("Roll No", placeholder="e.g., 103")
        s_name = st.text_input("Student Name", placeholder="e.g., Rohan Verma")
        s_phone = st.text_input(
            "Student / Parent Phone (Optional for SMS/WhatsApp)",
            placeholder="+919876543210",
        )
      with f2:
        s_email = st.text_input(
            "Student Email", placeholder="rohan.student@example.com"
        )
        s_parent_email = st.text_input(
            "Parent Email", placeholder="rohan.parent@example.com"
        )

      if st.form_submit_button("Add Student Info", type="primary"):
        if not s_name.strip():
          st.warning("Please enter a student name.")
        else:
          clean_roll = (
              s_roll.strip() or str(len(class_students) + 101)
          )
          clean_phone = normalize_phone_e164(s_phone) if s_phone.strip() else ""
          class_students.append(
              sanitize_student_record(
                  {
                      "roll_no": clean_roll,
                      "name": s_name.strip(),
                      "email": s_email.strip(),
                      "parent_email": s_parent_email.strip(),
                      "phone": clean_phone,
                      "present_units": 0.0,
                      "total_units": 0.0,
                      "attendance_pct": 0.0,
                      "has_attendance": False,
                      "subjects": {},
                  },
                  clean_roll,
              )
          )
          active_cls["students"] = class_students
          save_persistent_data()
          st.session_state.last_banner_msg = (
              f"Added {s_name.strip()} (Roll {clean_roll}) to"
              f" {active_cls['name']}."
          )
          st.rerun()

  with st.container(border=True):
    st.subheader(
        f"Bulk Import Student Info (.csv / .xlsx) — {active_cls['name']}"
    )
    st.caption(
        "Expected columns: `roll_no`, `name`, `email`, `parent_email`, and"
        " optional `phone`."
    )
    roster_file = st.file_uploader(
        "Upload Student Info File",
        type=["csv", "xlsx"],
        key=f"roster_upload_{active_cls['id']}",
    )
    roster_mode = st.radio(
        "Import Mode",
        options=[
            "Merge by Roll No (Update existing & add new)",
            "Replace class student list",
        ],
        horizontal=True,
        key=f"roster_import_mode_{active_cls['id']}",
    )
    if roster_file is not None:
      try:
        xl_sheets = (
            pd.ExcelFile(roster_file).sheet_names
            if roster_file.name.lower().endswith(".xlsx")
            else [None]
        )
        chosen_sheet = (
            st.selectbox(
                "Select Worksheet",
                options=xl_sheets,
                key=f"roster_sheet_{active_cls['id']}",
            )
            if xl_sheets != [None]
            else None
        )
        rdf = load_spreadsheet_dataframe(roster_file, sheet_name=chosen_sheet)
        st.dataframe(rdf.head(10), use_container_width=True, hide_index=True)

        if st.button(
            "Import Student Info",
            type="primary",
            key=f"import_roster_btn_{active_cls['id']}",
            use_container_width=True,
        ):
          imported_list = []
          for idx, row in rdf.iterrows():
            r_name = str(
                row.get("name")
                or row.get("student_name")
                or row.get("student name")
                or ""
            ).strip()
            r_roll = str(
                row.get("roll_no")
                or row.get("roll no")
                or row.get("roll")
                or (idx + 101)
            ).strip()
            r_email = str(
                row.get("email") or row.get("student_email") or ""
            ).strip()
            r_parent = str(
                row.get("parent_email") or row.get("parent email") or ""
            ).strip()
            r_phone = str(
                row.get("phone") or row.get("mobile") or row.get("contact") or ""
            ).strip()
            if r_name or r_email or r_parent:
              imported_list.append(
                  sanitize_student_record(
                      {
                          "roll_no": r_roll,
                          "name": r_name or f"Student {r_roll}",
                          "email": r_email,
                          "parent_email": r_parent,
                          "phone": r_phone,
                          "present_units": 0.0,
                          "total_units": 0.0,
                          "attendance_pct": 0.0,
                          "has_attendance": False,
                          "subjects": {},
                      },
                      r_roll,
                  )
              )

          if not imported_list:
            st.warning("No valid student rows found in the uploaded file.")
          else:
            if roster_mode.startswith("Replace"):
              active_cls["students"] = imported_list
            else:
              existing_map = {
                  str(s.get("roll_no", "")).strip().lower(): s
                  for s in class_students
              }
              for item in imported_list:
                key_r = item["roll_no"].strip().lower()
                if key_r in existing_map:
                  existing_map[key_r]["name"] = (
                      item["name"] or existing_map[key_r]["name"]
                  )
                  existing_map[key_r]["email"] = (
                      item["email"] or existing_map[key_r]["email"]
                  )
                  existing_map[key_r]["parent_email"] = (
                      item["parent_email"]
                      or existing_map[key_r]["parent_email"]
                  )
                  existing_map[key_r]["phone"] = (
                      item["phone"] or existing_map[key_r].get("phone", "")
                  )
                else:
                  class_students.append(item)
              active_cls["students"] = class_students

            save_persistent_data()
            st.session_state.last_banner_msg = (
                f"Imported {len(imported_list)} student record(s) into"
                f" {active_cls['name']}."
            )
            st.rerun()
      except Exception as exc:
        st.error(f"Could not read file: {exc}")

  with st.container(border=True):
    st.subheader(
        f"Edit Student Contact Info — {active_cls['name']}"
    )
    st.caption(
        "Update names, emails, or phone numbers here. Calculated overall"
        " attendance % is protected and shown as read-only."
    )
    if class_students:
      edit_df = pd.DataFrame([
          {
              "roll_no": str(s.get("roll_no", "")),
              "name": str(s.get("name", "")),
              "email": str(s.get("email", "")),
              "parent_email": str(s.get("parent_email", "")),
              "phone": str(s.get("phone", "") or ""),
              "attendance_pct": (
                  float(s.get("attendance_pct", 0.0))
                  if s.get("has_attendance")
                  else 0.0
              ),
          }
          for s in class_students
      ])
      edited_df = st.data_editor(
          edit_df,
          use_container_width=True,
          hide_index=True,
          num_rows="dynamic",
          disabled=["attendance_pct"],
          column_config={
              "roll_no": "Roll No",
              "name": "Student Name",
              "email": "Student Email",
              "parent_email": "Parent Email",
              "phone": "Phone (+CC)",
              "attendance_pct": st.column_config.NumberColumn(
                  "Overall % (Locked)", format="%.1f%%"
              ),
          },
          key=f"student_roster_editor_{active_cls['id']}",
      )
      if st.button(
          "Save Student Info Changes",
          type="primary",
          key=f"save_roster_edits_btn_{active_cls['id']}",
          use_container_width=True,
      ):
        old_by_roll = {
            str(s.get("roll_no", "")).strip().lower(): s
            for s in class_students
        }
        updated_students = []
        for idx, r in edited_df.iterrows():
          r_roll = str(r.get("roll_no", "")).strip() or str(idx + 101)
          r_name = str(r.get("name", "")).strip()
          if not r_name and not r_roll:
            continue
          prev_s = old_by_roll.get(r_roll.lower(), {})
          updated_students.append(
              sanitize_student_record(
                  {
                      "roll_no": r_roll,
                      "name": r_name or f"Student {r_roll}",
                      "email": str(r.get("email", "")).strip(),
                      "parent_email": str(r.get("parent_email", "")).strip(),
                      "phone": str(r.get("phone", "") or "").strip(),
                      "present_units": prev_s.get("present_units", 0.0),
                      "total_units": prev_s.get("total_units", 0.0),
                      "attendance_pct": prev_s.get("attendance_pct", 0.0),
                      "has_attendance": prev_s.get("has_attendance", False),
                      "subjects": prev_s.get("subjects", {}),
                  },
                  r_roll,
              )
          )
        active_cls["students"] = updated_students
        save_persistent_data()
        st.session_state.last_banner_msg = (
            f"Saved {len(updated_students)} student record(s) for"
            f" {active_cls['name']}."
        )
        st.rerun()
    else:
      st.info("No student records yet.")

# ------------------------------------------
# SLOT 07: DEFAULTER LIST
# ------------------------------------------
elif st.session_state.current_view == "slot_3":
  render_quick_class_switcher(active_cls, key_prefix="slot3")
  with st.container(border=True):
    st.subheader(
        f"Defaulters (< {class_threshold}%) — {active_cls['name']}"
    )
    if defaulters_df.empty:
      st.success(
          f"No defaulters below {class_threshold}% in {active_cls['name']}."
      )
    else:
      st.dataframe(
          defaulters_df[
              [
                  "roll_no",
                  "name",
                  "email",
                  "parent_email",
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

      d_c1, d_c2 = st.columns(2)
      with d_c1:
        st.download_button(
            "Download Defaulters CSV",
            data=defaulters_df.to_csv(index=False).encode("utf-8"),
            file_name=(
                f"defaulters_{active_cls['id']}_below_{class_threshold}pct_{ist_today()}.csv"
            ),
            mime="text/csv",
            use_container_width=True,
        )
      with d_c2:
        if st.button(
            f"Send Alert to All {len(defaulters_df)} Defaulter(s)",
            type="primary",
            key=f"slot3_send_all_btn_{active_cls['id']}",
            use_container_width=True,
        ):
          with st.spinner("Sending separate Student & Parent alert emails..."):
            ok, fail, send_errs = dispatch_defaulter_emails(
                defaulters_df,
                trigger_label="Defaulter List Bulk Alert",
                class_obj=active_cls,
            )
          st.success(f"Sent {ok} alert email(s), {fail} failed.")
          for s_err in send_errs[:5]:
            st.error(s_err)
