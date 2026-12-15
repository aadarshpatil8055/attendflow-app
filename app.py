from datetime import date, datetime
from email.message import EmailMessage
import base64
import hashlib
import json
import os
from pathlib import Path
import secrets
import smtplib
from cryptography.fernet import Fernet, InvalidToken
import pandas as pd
import streamlit as st

try:
  import psycopg
except Exception:
  psycopg = None

STATE_FILE = Path("teacher_portal_data.json")
LOCAL_KEY_FILE = Path(".attendflow_fernet.key")

DEFAULT_STUDENTS_CLASS_1 = [
    {
        "roll_no": "101",
        "name": "aadarsh patil",
        "email": "aadarshpatil7620@gmail.com",
        "present_units": 0.0,
        "total_units": 0.0,
        "attendance_pct": 0.0,
        "has_attendance": False,
    },
    {
        "roll_no": "102",
        "name": "Priya Patel",
        "email": "priya.parent@example.com",
        "present_units": 0.0,
        "total_units": 0.0,
        "attendance_pct": 0.0,
        "has_attendance": False,
    },
]

DEFAULT_STUDENTS_CLASS_2 = [
    {
        "roll_no": "201",
        "name": "Aarav Kulkarni",
        "email": "aarav.kulkarni201@example.com",
        "present_units": 0.0,
        "total_units": 0.0,
        "attendance_pct": 0.0,
        "has_attendance": False,
    },
    {
        "roll_no": "202",
        "name": "Meera Joshi",
        "email": "meera.joshi202@example.com",
        "present_units": 0.0,
        "total_units": 0.0,
        "attendance_pct": 0.0,
        "has_attendance": False,
    },
]

SLOTS_CONFIG = [
    {
        "id": "slot_1",
        "step": "01",
        "tag": "SHORTFALL ANALYTICS",
        "title": "Low Attendance List & Alerts",
        "summary": (
            "View students in the selected class below the attendance limit and"
            " send low-attendance alert emails."
        ),
        "points": [
            (
                "Lists students strictly below the active class's minimum"
                " attendance % limit."
            ),
            (
                "Shows calculated overall attendance %, required limit %, and"
                " shortfall %."
            ),
            (
                "Download the low-attendance list as CSV or send alert emails"
                " with one click."
            ),
        ],
    },
    {
        "id": "slot_2",
        "step": "02",
        "tag": "ROSTER & MARKED ATTENDANCE BOXES",
        "title": "Student Info & Marked Attendance Upload Boxes",
        "summary": (
            "Add students, upload student info, and drop marked attendance"
            " files in boxes to auto-calculate overall % and send alerts."
        ),
        "points": [
            (
                "Add individual students (Roll No, Name, Email ID) or upload a"
                " Student Info sheet."
            ),
            (
                "Add one or multiple marked attendance files (.csv / .xlsx)"
                " in the Marked Attendance Upload Boxes."
            ),
            (
                "Automatically calculates overall attendance % across all"
                " uploaded files and sends low-attendance emails."
            ),
        ],
    },
    {
        "id": "slot_3",
        "step": "03",
        "tag": "AUTOMATION & LOGS",
        "title": "Auto-Email Rules & Dispatch History",
        "summary": (
            "Configure automatic low-attendance emails after overall %"
            " calculation, edit templates, and check logs."
        ),
        "points": [
            (
                "Toggle automatic low-attendance emails when marked attendance"
                " files are calculated."
            ),
            (
                "Customize subject and message templates with placeholders like"
                " {name}, {class_name}, {attendance}, and {threshold}."
            ),
            (
                "Audit sent emails with timestamps, class names, triggers, and"
                " delivery counts."
            ),
        ],
    },
    {
        "id": "slot_4",
        "step": "04",
        "tag": "SEPARATE & CLASS MAILS",
        "title": "Separate Class & All-Class Notice Mailer",
        "summary": (
            "Send separate emails to one selected class or mail all classes at"
            " once with an editable message."
        ),
        "points": [
            (
                "Choose a single class for separate class notices or select all"
                " classes at once."
            ),
            (
                "Edit the notice subject and body freely before every send."
            ),
            (
                "Supports {name}, {class_name}, {roll_no}, and {date}"
                " placeholders and logs every dispatch."
            ),
        ],
    },
]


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


def sanitize_student_record(student: dict, fallback_roll: str) -> dict:
  roll = str(student.get("roll_no", fallback_roll)).strip() or fallback_roll
  name = str(student.get("name", "Student")).strip()
  email = str(student.get("email", "")).strip()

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
      "present_units": pres_u,
      "total_units": tot_u,
      "attendance_pct": pct,
      "has_attendance": has_pct,
  }


def make_default_class(
    class_id: str,
    class_name: str,
    threshold: int = 75,
    students: list[dict] | None = None,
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
  return {
      "id": class_id,
      "name": class_name,
      "threshold": int(threshold),
      "students": roster,
  }


def make_default_classes() -> dict[str, dict]:
  return {
      "class_1": make_default_class(
          "class_1",
          "Class A - General",
          threshold=75,
          students=DEFAULT_STUDENTS_CLASS_1,
      ),
      "class_2": make_default_class(
          "class_2",
          "Class B - Honours",
          threshold=80,
          students=DEFAULT_STUDENTS_CLASS_2,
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
      classes_map[clean_cid] = {
          "id": clean_cid,
          "name": cname,
          "threshold": cthresh,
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

  return {
      "password": acct_entry.get("password"),
      "encrypted_app_password": stored_enc_pw,
      "classes": st.session_state.get("classes", {}),
      "active_class_id": st.session_state.get(
          "active_class_id", active_cls["id"]
      ),
      "auto_send_on_upload": bool(
          st.session_state.get("auto_send_on_upload", True)
      ),
      "subject_template": str(
          st.session_state.get(
              "subject_template",
              "Low Attendance Alert ({class_name}): {name}",
          )
      ),
      "body_template": str(
          st.session_state.get(
              "body_template",
              (
                  "Dear Parent,\n\n"
                  "This is to inform you that {name} ({class_name}) currently"
                  " has {attendance}% overall attendance, which is below the"
                  " required {threshold}% attendance limit.\n"
                  "Please ensure regular attendance.\n\n"
                  "Regards,\nClass Teacher"
              ),
          )
      ),
      "dispatch_history": st.session_state.get("dispatch_history", []),
  }


def apply_workspace_to_session(email_key: str, data: dict) -> None:
  clean_email = str(email_key or "").strip().lower()
  if not isinstance(data, dict):
    data = {}

  saved_enc_pw = str(data.get("encrypted_app_password", "") or "").strip()
  decrypted_pw = decrypt_app_password(saved_enc_pw)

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
  }
  st.session_state.teacher_app_password = decrypted_pw

  classes_map, first_id = normalize_classes(data.get("classes"))
  st.session_state.classes = classes_map
  saved_active = str(data.get("active_class_id", first_id)).strip()
  st.session_state.active_class_id = (
      saved_active if saved_active in classes_map else first_id
  )

  st.session_state.auto_send_on_upload = bool(
      data.get("auto_send_on_upload", True)
  )
  st.session_state.subject_template = str(
      data.get(
          "subject_template",
          "Low Attendance Alert ({class_name}): {name}",
      )
  )
  st.session_state.body_template = str(
      data.get(
          "body_template",
          (
              "Dear Parent,\n\n"
              "This is to inform you that {name} ({class_name}) currently"
              " has {attendance}% overall attendance, which is below the"
              " required {threshold}% attendance limit.\n"
              "Please ensure regular attendance.\n\n"
              "Regards,\nClass Teacher"
          ),
      )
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


def clear_active_class_percentages() -> None:
  """Keeps class name, class limit, and student contact info intact; clears calculated attendance."""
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
      f"Cleared calculated attendance for [{preserved_name}] at"
      f" {datetime.now().strftime('%I:%M:%S %p')} — student info and class"
      " settings kept."
  )


def verify_gmail_login(sender_email: str, app_password: str) -> None:
  cleaned_pw = normalize_app_password(app_password)
  with smtplib.SMTP("smtp.gmail.com", 587, timeout=15) as smtp:
    smtp.starttls()
    smtp.login(sender_email.strip(), cleaned_pw)


def send_email_alert(
    student_name: str,
    attendance: float,
    parent_email: str,
    subject_line: str,
    custom_message: str,
    sender_email: str,
    app_password: str,
    threshold: int,
    class_name: str,
) -> None:
  att_str = f"{attendance:.1f}"
  today_str = str(date.today())
  values = {
      "name": str(student_name),
      "attendance": att_str,
      "threshold": str(threshold),
      "date": today_str,
      "class_name": str(class_name),
  }
  subj = str(subject_line)
  body = str(custom_message)
  for k, v in values.items():
    subj = subj.replace(f"{{{k}}}", v)
    body = body.replace(f"{{{k}}}", v)

  msg = EmailMessage()
  msg["Subject"] = subj
  msg["From"] = sender_email.strip()
  msg["To"] = parent_email.strip()
  msg.set_content(body)

  cleaned_pw = normalize_app_password(app_password)
  with smtplib.SMTP("smtp.gmail.com", 587, timeout=20) as smtp:
    smtp.starttls()
    smtp.login(sender_email.strip(), cleaned_pw)
    smtp.send_message(msg)


def load_spreadsheet_dataframe(file_obj, sheet_name=None) -> pd.DataFrame:
  filename = (getattr(file_obj, "name", "") or "").lower()
  if filename.endswith(".xlsx"):
    df = pd.read_excel(file_obj, sheet_name=sheet_name)
  else:
    df = pd.read_csv(file_obj)
  df.columns = [str(col).strip().lower() for col in df.columns]
  return df


def parse_marked_attendance_rows(df: pd.DataFrame) -> list[dict]:
  """Extracts roll_no, name, email, and (present_units, total_units) from a marked attendance sheet."""
  df = df.copy()
  df.columns = [str(col).strip().lower() for col in df.columns]

  meta_cols = {
      "roll_no",
      "roll",
      "roll no",
      "name",
      "student_name",
      "email",
      "parent_email",
      "attendance",
      "attendance_pct",
      "percentage",
      "present_days",
      "days_present",
      "total_days",
      "total_classes",
  }
  marked_cols = [c for c in df.columns if c not in meta_cols]

  parsed: list[dict] = []
  for idx, row in df.iterrows():
    roll = ""
    for rk in ("roll_no", "roll", "roll no"):
      if rk in df.columns and not pd.isna(row.get(rk)):
        roll = str(row[rk]).strip()
        break

    name = ""
    for nk in ("name", "student_name"):
      if nk in df.columns and not pd.isna(row.get(nk)):
        name = str(row[nk]).strip()
        break

    email = ""
    for ek in ("email", "parent_email"):
      if ek in df.columns and not pd.isna(row.get(ek)):
        email = str(row[ek]).strip()
        break

    present_u = 0.0
    total_u = 0.0

    p_col = next(
        (c for c in ("present_days", "days_present") if c in df.columns), None
    )
    t_col = next(
        (c for c in ("total_days", "total_classes") if c in df.columns), None
    )
    if (
        p_col
        and t_col
        and not pd.isna(row.get(p_col))
        and not pd.isna(row.get(t_col))
    ):
      try:
        pv = float(row[p_col])
        tv = float(row[t_col])
        if tv > 0:
          present_u = max(0.0, pv)
          total_u = tv
      except (ValueError, TypeError):
        pass

    if total_u == 0 and marked_cols:
      for mc in marked_cols:
        val = row.get(mc)
        if pd.isna(val):
          continue
        s_val = str(val).strip().lower()
        if s_val in {"p", "present", "1", "1.0", "yes", "y", "true"}:
          present_u += 1.0
          total_u += 1.0
        elif s_val in {"a", "absent", "0", "0.0", "no", "n", "false"}:
          total_u += 1.0

    if total_u == 0:
      for pc in ("attendance", "attendance_pct", "percentage"):
        if pc in df.columns and not pd.isna(row.get(pc)):
          try:
            pct_v = round(max(0.0, min(100.0, float(row[pc]))), 1)
            present_u = pct_v
            total_u = 100.0
          except (ValueError, TypeError):
            pass
          break

    if total_u > 0 and (roll or name or email):
      parsed.append({
          "roll_no": roll or str(idx + 101),
          "name": name,
          "email": email,
          "present_units": present_u,
          "total_units": total_u,
      })

  return parsed


def calculate_overall_from_files(
    active_cls: dict, file_objects: list
) -> tuple[int, int, list[str]]:
  """Aggregates all marked attendance files in the upload box(es) and updates overall %."""
  cur_students = active_cls.setdefault("students", [])
  by_roll = {
      str(s.get("roll_no", "")).strip().lower(): s for s in cur_students
  }
  by_email = {
      str(s.get("email", "")).strip().lower(): s
      for s in cur_students
      if str(s.get("email", "")).strip()
  }
  by_name = {
      str(s.get("name", "")).strip().lower(): s
      for s in cur_students
      if str(s.get("name", "")).strip()
  }

  totals_map: dict[int, dict] = {}
  errors: list[str] = []
  files_processed = 0

  for f_obj in file_objects:
    if f_obj is None:
      continue
    try:
      fname = (getattr(f_obj, "name", "") or "").lower()
      if fname.endswith(".xlsx"):
        xl = pd.ExcelFile(f_obj)
        dfs = [pd.read_excel(f_obj, sheet_name=sh) for sh in xl.sheet_names]
      else:
        dfs = [pd.read_csv(f_obj)]

      file_had_rows = False
      for df in dfs:
        rows = parse_marked_attendance_rows(df)
        for r in rows:
          file_had_rows = True
          r_key = str(r.get("roll_no", "")).strip().lower()
          e_key = str(r.get("email", "")).strip().lower()
          n_key = str(r.get("name", "")).strip().lower()

          target = (
              by_roll.get(r_key) or by_email.get(e_key) or by_name.get(n_key)
          )
          if target is None:
            new_r = str(r.get("roll_no") or (len(cur_students) + 101)).strip()
            target = {
                "roll_no": new_r,
                "name": str(r.get("name") or f"Student {new_r}").strip(),
                "email": str(r.get("email") or "").strip(),
                "present_units": 0.0,
                "total_units": 0.0,
                "attendance_pct": 0.0,
                "has_attendance": False,
            }
            cur_students.append(target)
            by_roll[new_r.lower()] = target
            if target["email"]:
              by_email[target["email"].lower()] = target
            if target["name"]:
              by_name[target["name"].lower()] = target

          obj_id = id(target)
          if obj_id not in totals_map:
            totals_map[obj_id] = {
                "student": target,
                "present": 0.0,
                "total": 0.0,
            }
          totals_map[obj_id]["present"] += float(r["present_units"])
          totals_map[obj_id]["total"] += float(r["total_units"])

      if file_had_rows:
        files_processed += 1
      else:
        errors.append(
            f"Could not find attendance columns (P/A, Present/Absent,"
            f" present_days/total_days, or attendance) in '{getattr(f_obj, 'name', 'file')}'."
        )
    except Exception as exc:
      errors.append(f"Error reading '{getattr(f_obj, 'name', 'file')}': {exc}")

  updated_students = 0
  for entry in totals_map.values():
    st_obj = entry["student"]
    pres = entry["present"]
    tot = entry["total"]
    if tot > 0:
      overall_pct = round(max(0.0, min(100.0, (pres / tot) * 100.0)), 1)
      st_obj["present_units"] = round(pres, 1)
      st_obj["total_units"] = round(tot, 1)
      st_obj["attendance_pct"] = overall_pct
      st_obj["has_attendance"] = True
      updated_students += 1

  return files_processed, updated_students, errors


def init_state() -> None:
  if "logged_in" not in st.session_state:
    st.session_state.logged_in = False
  if "auth_tab" not in st.session_state:
    st.session_state.auth_tab = "Sign In"
  if "current_view" not in st.session_state:
    st.session_state.current_view = "hub"
  if "teacher_accounts" not in st.session_state:
    st.session_state.teacher_accounts = {}
  if "teacher_email" not in st.session_state:
    st.session_state.teacher_email = ""
  if "teacher_app_password" not in st.session_state:
    st.session_state.teacher_app_password = ""
  if "loaded_email_key" not in st.session_state:
    st.session_state.loaded_email_key = ""
  if "classes" not in st.session_state:
    st.session_state.classes = make_default_classes()
  if "active_class_id" not in st.session_state:
    st.session_state.active_class_id = "class_1"
  if "auto_send_on_upload" not in st.session_state:
    st.session_state.auto_send_on_upload = True
  if "subject_template" not in st.session_state:
    st.session_state.subject_template = (
        "Low Attendance Alert ({class_name}): {name}"
    )
  if "body_template" not in st.session_state:
    st.session_state.body_template = (
        "Dear Parent,\n\n"
        "This is to inform you that {name} ({class_name}) currently"
        " has {attendance}% overall attendance, which is below the"
        " required {threshold}% attendance limit.\n"
        "Please ensure regular attendance.\n\n"
        "Regards,\nClass Teacher"
    )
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
    st.session_state.dispatch_history = []
  st.session_state.loaded_email_key = clean_email
  return rec if isinstance(rec, dict) else {}


def logout_teacher_session() -> None:
  st.session_state.logged_in = False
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
    has_pct = bool(s.get("has_attendance", False))
    pct = (
        round(float(s.get("attendance_pct", 0.0) or 0.0), 1)
        if has_pct
        else 0.0
    )
    shortfall = round(max(0.0, float(cutoff) - pct), 1) if has_pct else 0.0
    is_defaulter = has_pct and (pct < cutoff)

    rows.append({
        "roll_no": roll,
        "name": name,
        "email": email,
        "attendance": pct,
        "shortfall": shortfall,
        "has_attendance": has_pct,
        "status": (
            "Defaulter"
            if is_defaulter
            else ("Regular" if has_pct else "Pending Upload")
        ),
    })

  return pd.DataFrame(rows)


def dispatch_defaulter_emails(
    defaulters_df: pd.DataFrame, trigger_label: str, class_obj: dict
) -> tuple[int, int]:
  sent_ok = 0
  sent_fail = 0
  sent_names = []
  threshold = int(class_obj.get("threshold", 75))
  class_name = str(class_obj.get("name", "Class"))
  today_str = str(date.today())

  for _, student in defaulters_df.iterrows():
    s_name = str(student.get("name", "Student"))
    s_email = str(student.get("email") or "").strip()
    s_att = float(student.get("attendance", 0.0))

    if not s_email:
      sent_fail += 1
      continue

    try:
      send_email_alert(
          s_name,
          s_att,
          s_email,
          st.session_state.subject_template,
          st.session_state.body_template,
          st.session_state.teacher_email,
          st.session_state.teacher_app_password,
          threshold=threshold,
          class_name=class_name,
      )
      sent_ok += 1
      sent_names.append(f"{s_name} ({s_att}%)")
    except Exception:
      sent_fail += 1

  st.session_state.dispatch_history.insert(
      0,
      {
          "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M"),
          "class_name": class_name,
          "date": today_str,
          "trigger": str(trigger_label),
          "cutoff": f"{threshold}%",
          "sent": int(sent_ok),
          "failed": int(sent_fail),
          "recipients": ", ".join(sent_names) if sent_names else "None",
      },
  )
  save_persistent_data()
  return sent_ok, sent_fail


def send_class_notice_emails(
    notice_subject: str,
    notice_body: str,
    target_classes: list[dict],
) -> tuple[int, int, list[str]]:
  sent_ok = 0
  sent_fail = 0
  errors: list[str] = []

  sender_email = str(st.session_state.get("teacher_email", "")).strip()
  app_password = normalize_app_password(
      st.session_state.get("teacher_app_password", "")
  )

  if not sender_email or not app_password:
    total_students = sum(
        len(c.get("students") or [])
        for c in target_classes
        if isinstance(c, dict)
    )
    return (
        0,
        total_students,
        [
            "Missing Teacher Gmail or saved 16-character Gmail App Password."
            " Set or update your 16-character Gmail App Password first."
        ],
    )

  today_str = str(date.today())

  try:
    with smtplib.SMTP("smtp.gmail.com", 587, timeout=25) as smtp:
      smtp.starttls()
      smtp.login(sender_email, app_password)

      for class_obj in target_classes:
        if not isinstance(class_obj, dict):
          continue
        class_name = str(class_obj.get("name", "Class")).strip()
        class_ok = 0
        class_fail = 0
        students_list = [
            s
            for s in (class_obj.get("students") or [])
            if isinstance(s, dict)
        ]

        for idx, student in enumerate(students_list):
          s_name = str(student.get("name", "Student")).strip()
          s_roll = str(student.get("roll_no", idx + 101)).strip()
          s_email = str(student.get("email") or "").strip()

          if not s_email or "@" not in s_email:
            sent_fail += 1
            class_fail += 1
            errors.append(
                f"[{class_name}] {s_name} (Roll {s_roll}): missing or invalid"
                " email"
            )
            continue

          replacements = {
              "name": s_name,
              "class_name": class_name,
              "roll_no": s_roll,
              "date": today_str,
          }
          personalized_subj = str(notice_subject)
          personalized_body = str(notice_body)
          for k, v in replacements.items():
            personalized_subj = personalized_subj.replace(f"{{{k}}}", v)
            personalized_body = personalized_body.replace(f"{{{k}}}", v)

          try:
            msg = EmailMessage()
            msg["Subject"] = personalized_subj
            msg["From"] = sender_email
            msg["To"] = s_email
            msg.set_content(personalized_body)
            smtp.send_message(msg)
            sent_ok += 1
            class_ok += 1
          except Exception as exc:
            sent_fail += 1
            class_fail += 1
            errors.append(f"[{class_name}] {s_name} ({s_email}): {exc}")

        st.session_state.dispatch_history.insert(
            0,
            {
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "class_name": class_name,
                "date": today_str,
                "trigger": f"Class Notice: {str(notice_subject).strip()[:40]}",
                "cutoff": f"{class_obj.get('threshold', 75)}%",
                "sent": int(class_ok),
                "failed": int(class_fail),
                "recipients": f"Class Notice to {class_name}",
            },
        )
  except Exception as smtp_exc:
    total_students = sum(
        len(c.get("students") or [])
        for c in target_classes
        if isinstance(c, dict)
    )
    return 0, total_students, [f"Gmail SMTP connection failed: {smtp_exc}"]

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
      f"🔐 Gmail 16-Character App Password Manager ({masked_label} • {status_pill})",
      expanded=not is_valid_16char_app_password(current_pw),
  ):
    st.caption(
        "Saved automatically after your first sign-in so future logins only"
        " need your **Gmail** and **Portal Password**. Update it anytime"
        " below if you generate a new 16-character Google App Password."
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
          "💾 Update 16-Character App Password", type="primary"
      )

      if submitted:
        cleaned_new_pw = normalize_app_password(new_pw_raw)
        if not is_valid_16char_app_password(cleaned_new_pw):
          st.error(
              "Please enter a valid **16-character** alphanumeric Gmail App"
              " Password (spaces/hyphens are ignored automatically)."
          )
        else:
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
          else:
            st.success(
                "16-character Gmail App Password updated and saved securely!"
            )
            st.rerun()


def render_class_bar(active_cls: dict, key_prefix: str) -> None:
  classes_map: dict[str, dict] = st.session_state.classes
  class_ids = list(classes_map.keys())
  current_id = active_cls["id"]

  with st.container(border=True):
    st.markdown("#### 🏫 Active Class Setup (Separate Roster & Alert Limit)")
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
        st.session_state.active_class_id = selected_id
        save_persistent_data()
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
      with st.popover("➕ New / Delete Class", use_container_width=True):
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
          new_id = f"class_{int(datetime.now().timestamp() * 1000)}"
          classes_map[new_id] = make_default_class(
              new_id, clean_n, threshold=int(new_cls_limit), students=[]
          )
          st.session_state.active_class_id = new_id
          save_persistent_data()
          st.rerun()

        if len(classes_map) > 1:
          st.divider()
          if st.button(
              f"🗑️ Delete '{active_cls['name']}'",
              key=f"{key_prefix}_del_cls_btn",
              use_container_width=True,
          ):
            del classes_map[current_id]
            st.session_state.active_class_id = next(iter(classes_map.keys()))
            save_persistent_data()
            st.rerun()

    st.write("")
    sc1, sc2, sc3 = st.columns([1.3, 1.15, 2.25], vertical_alignment="center")
    with sc1:
      if st.button(
          "💾 Save Class Details",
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
          "🔄 Clear %",
          key=f"{key_prefix}_clear_pct_btn_{current_id}",
          use_container_width=True,
      ):
        clear_active_class_percentages()
        st.rerun()
    with sc3:
      st.caption(
          "Save class name/limit or clear calculated attendance while keeping"
          " student info."
      )


# ==========================================
# PAGE CONFIG & PROFESSIONAL STUDIO STYLING
# ==========================================
st.set_page_config(
    page_title="AttendFlow • Class Teacher Mail & Alert Studio",
    page_icon="🌿",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');

    html, body, [class*="css"] {
        font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif;
    }

    [data-testid="collapsedControl"] { display: none; }
    section[data-testid="stSidebar"] { display: none; }

    .stApp {
        background: radial-gradient(circle at top right, #f0fdfa 0%, #f8fafc 45%, #f1f5f9 100%);
    }

    .block-container {
        padding-top: 1.45rem;
        padding-bottom: 2.75rem;
        max-width: 1180px;
    }

    [data-testid="stVerticalBlockBorderWrapper"] {
        background: rgba(255, 255, 255, 0.94);
        border-radius: 16px !important;
        border: 1px solid #e2e8f0 !important;
        box-shadow: 0 8px 24px -12px rgba(15, 23, 42, 0.08);
    }

    .stButton > button[kind="primary"],
    .stFormSubmitButton > button[kind="primary"] {
        background: linear-gradient(135deg, #047857 0%, #0d9488 100%) !important;
        border: none !important;
        color: #ffffff !important;
        font-weight: 600 !important;
        border-radius: 10px !important;
        box-shadow: 0 6px 16px -6px rgba(13, 148, 136, 0.55);
        transition: transform 0.15s ease, box-shadow 0.15s ease;
    }
    .stButton > button[kind="primary"]:hover,
    .stFormSubmitButton > button[kind="primary"]:hover {
        transform: translateY(-1px);
        box-shadow: 0 10px 20px -6px rgba(13, 148, 136, 0.65);
    }

    .stButton > button[kind="secondary"] {
        border-radius: 10px !important;
        border: 1px solid #cbd5e1 !important;
        font-weight: 600 !important;
    }

    .login-hero {
        background: linear-gradient(145deg, #042f2e 0%, #065f46 52%, #0f766e 100%);
        border: 1px solid rgba(255, 255, 255, 0.18);
        border-radius: 22px;
        padding: 2.25rem 2.05rem;
        color: #ffffff;
        box-shadow: 0 24px 44px -18px rgba(4, 47, 46, 0.65);
        height: 100%;
    }
    .login-pill {
        display: inline-block;
        background: rgba(167, 243, 208, 0.16);
        border: 1px solid rgba(167, 243, 208, 0.38);
        color: #a7f3d0;
        font-size: 0.74rem;
        font-weight: 700;
        letter-spacing: 0.1em;
        text-transform: uppercase;
        padding: 0.35rem 0.88rem;
        border-radius: 999px;
        margin-bottom: 1rem;
    }
    .login-hero-title {
        font-size: 2.05rem;
        font-weight: 800;
        line-height: 1.16;
        letter-spacing: -0.03em;
        margin: 0 0 0.75rem 0;
        color: #ffffff;
    }
    .login-hero-sub {
        font-size: 0.96rem;
        line-height: 1.58;
        color: #d1fae5;
        margin: 0 0 1.35rem 0;
    }
    .login-feature-list {
        display: flex;
        flex-direction: column;
        gap: 0.78rem;
        margin-top: 0.45rem;
    }
    .login-feature-item {
        background: rgba(255, 255, 255, 0.08);
        border: 1px solid rgba(255, 255, 255, 0.15);
        border-radius: 14px;
        padding: 0.82rem 1rem;
        font-size: 0.88rem;
        color: #ecfdf5;
    }
    .login-feature-item strong {
        color: #ffffff;
        display: block;
        margin-bottom: 0.15rem;
        font-size: 0.92rem;
    }

    .studio-banner {
        background: linear-gradient(125deg, #042f2e 0%, #065f46 52%, #0f766e 100%);
        border: 1px solid rgba(255, 255, 255, 0.16);
        border-radius: 18px;
        padding: 1.45rem 1.8rem;
        color: #ffffff;
        margin-bottom: 1.25rem;
        box-shadow: 0 14px 30px -12px rgba(6, 78, 59, 0.45);
    }
    .studio-banner-row {
        display: flex;
        justify-content: space-between;
        align-items: center;
        flex-wrap: wrap;
        gap: 0.85rem;
    }
    .studio-brand {
        font-size: 0.76rem;
        text-transform: uppercase;
        letter-spacing: 0.12em;
        color: #a7f3d0;
        font-weight: 700;
        margin-bottom: 0.28rem;
    }
    .studio-title {
        margin: 0;
        font-size: 1.68rem;
        font-weight: 800;
        letter-spacing: -0.025em;
    }
    .studio-sub {
        margin: 0.32rem 0 0 0;
        color: #d1fae5;
        font-size: 0.92rem;
    }
    .studio-badge {
        background: rgba(255, 255, 255, 0.14);
        border: 1px solid rgba(255, 255, 255, 0.25);
        padding: 0.4rem 0.92rem;
        border-radius: 999px;
        font-size: 0.82rem;
        font-weight: 600;
        color: #ffffff;
    }

    .module-row {
        display: flex;
        align-items: flex-start;
        gap: 1.15rem;
    }
    .module-step-box {
        min-width: 54px;
        height: 54px;
        border-radius: 14px;
        background: linear-gradient(135deg, #ecfdf5 0%, #ccfbf1 100%);
        border: 1px solid #99f6e4;
        color: #065f46;
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 1.15rem;
        font-weight: 800;
        margin-top: 0.12rem;
    }
    .module-tag {
        font-size: 0.73rem;
        font-weight: 700;
        letter-spacing: 0.08em;
        color: #0d9488;
        text-transform: uppercase;
    }
    .module-title {
        margin: 0.12rem 0 0.22rem 0;
        font-size: 1.18rem;
        font-weight: 700;
        color: #0f172a;
    }
    .module-summary {
        margin: 0 0 0.55rem 0;
        font-size: 0.91rem;
        color: #475569;
    }
    .module-points {
        margin: 0;
        padding-left: 1.15rem;
        color: #334155;
        font-size: 0.89rem;
        line-height: 1.58;
    }

    @media (max-width: 768px) {
        .block-container {
            padding-left: 0.75rem;
            padding-right: 0.75rem;
            padding-top: 0.85rem;
        }
        .login-hero {
            padding: 1.4rem 1.25rem;
            border-radius: 16px;
        }
        .login-hero-title {
            font-size: 1.48rem;
        }
        .studio-banner {
            padding: 1.15rem 1.2rem;
            border-radius: 14px;
        }
        .studio-title {
            font-size: 1.32rem;
        }
        .module-row {
            flex-direction: column;
            gap: 0.65rem;
        }
    }
    </style>
    """,
    unsafe_allow_html=True,
)

init_state()

# ==========================================
# PAGE 1: TEACHER PORTAL LOGIN & FIRST-TIME SETUP
# ==========================================
if not st.session_state.logged_in:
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
            <div class="login-pill">🌿 AttendFlow • Class Teacher Workload Studio</div>
            <h1 class="login-hero-title">Low Attendance Alerts &amp; Separate Class Mails</h1>
            <p class="login-hero-sub">
                Built to reduce class teacher workload: drop marked attendance
                files in boxes, automatically calculate overall attendance %,
                send low-attendance notifications, and send separate class
                mails.
            </p>
            <div class="login-feature-list">
                <div class="login-feature-item">
                    <strong>🔑 Save Once, Sign In Fast</strong>
                    Save your 16-character Gmail App Password on first setup; sign in next time using only your Gmail and portal password.
                </div>
                <div class="login-feature-item">
                    <strong>📊 Marked Attendance Boxes → Auto % &amp; Alerts</strong>
                    Add marked attendance files in boxes to automatically calculate overall attendance % and email low-attendance students.
                </div>
                <div class="login-feature-item">
                    <strong>📧 Separate &amp; All-Class Mails</strong>
                    Send separate notices to one class or email all classes at once in one click.
                </div>
            </div>
            <div style="margin-top: 1.35rem; font-size: 0.8rem; color: #a7f3d0;">
                Status: {storage_badge}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

  with right_auth:
    with st.container(border=True):
      st.markdown("### 👋 Welcome to AttendFlow")
      st.caption(
          "Returning teachers sign in with **Gmail + Portal Password**. New"
          " teachers save their **16-character Gmail App Password** on first"
          " setup."
      )

      mode_choice = st.radio(
          "Account Action",
          options=["Sign In", "First-Time Setup", "Reset Password"],
          index=["Sign In", "First-Time Setup", "Reset Password"].index(
              st.session_state.auth_tab
              if st.session_state.auth_tab
              in ["Sign In", "First-Time Setup", "Reset Password"]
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
        st.caption(
            "Your saved 16-character Gmail App Password is loaded"
            " automatically after sign-in—no need to re-type it here."
        )

        clean_si_email = si_email.strip().lower()

        if st.button(
            "🚀 Sign In with Gmail & Password",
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
                  " **First-Time Setup** to register and save your 16-character"
                  " Gmail App Password."
              )
            elif not verify_password(si_pwd, pw_record):
              st.error(
                  "Incorrect portal password. Try again or switch to **Reset"
                  " Password**."
              )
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
              loaded_app_pw = decrypt_app_password(saved_enc_pw)
              st.session_state.teacher_email = clean_si_email
              st.session_state.teacher_app_password = loaded_app_pw
              st.session_state.logged_in = True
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
            placeholder="Minimum 4 characters (used for future logins)",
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
        st.caption(
            f"App Password length: **{len(cleaned_ca_app)} / 16** characters"
            " (saved securely for future logins)"
        )

        clean_ca_email = ca_email.strip().lower()

        if st.button(
            "✨ Save App Password & Create Workspace",
            type="primary",
            key="ca_submit_btn",
            use_container_width=True,
        ):
          if not clean_ca_email or "@" not in clean_ca_email:
            st.warning("Please enter a valid Gmail address.")
          elif len(ca_pwd) < 4:
            st.warning(
                "Please choose a portal password with at least 4 characters."
            )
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
                  " **Sign In** (using Gmail + Portal Password) or **Reset"
                  " Password**."
              )
            else:
              enc_pw = encrypt_app_password(cleaned_ca_app)
              st.session_state.teacher_accounts[clean_ca_email] = {
                  "password": hash_password(ca_pwd),
                  "encrypted_app_password": enc_pw,
              }
              st.session_state.teacher_email = clean_ca_email
              st.session_state.teacher_app_password = cleaned_ca_app
              st.session_state.classes = make_default_classes()
              st.session_state.active_class_id = "class_1"
              st.session_state.dispatch_history = []
              st.session_state.loaded_email_key = clean_ca_email
              saved_ok = save_persistent_data(clean_ca_email)
              if db_connected and not saved_ok:
                st.error(
                    st.session_state.db_status_msg
                    or "Failed to save new account to Supabase."
                )
              else:
                st.session_state.logged_in = True
                st.session_state.current_view = "hub"
                st.rerun()

      else:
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
            "New 16-Character Gmail App Password (optional — leave blank to keep saved one)",
            type="password",
            placeholder="xxxx xxxx xxxx xxxx (leave blank to keep existing)",
            max_chars=24,
            key="rp_app_pass_input",
        )

        clean_rp_email = rp_email.strip().lower()
        cleaned_rp_app = normalize_app_password(rp_app_pass)

        if st.button(
            "🔑 Save New Password & Sign In",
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
            st.error(
                "If entering a new Gmail App Password, it must be **16"
                " characters**."
            )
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
                  or "Failed to save updated password to Supabase."
              )
            else:
              st.session_state.logged_in = True
              st.session_state.current_view = "hub"
              st.rerun()

      with st.expander("ℹ️ How Login & 16-Character App Password Work"):
        st.markdown(
            "- **First-Time Setup:** Enter your Gmail, create a portal"
            " password, and enter your **16-character Gmail App Password**."
            " It is saved encrypted to your workspace.\n"
            "- **Next Logins:** Switch to **Sign In** and enter only your"
            " **Gmail** and **Portal Password**.\n"
            "- **Change Anytime:** Once signed in, open **Gmail 16-Character"
            " App Password Manager** inside the web app to update it anytime."
        )
  st.stop()

ensure_email_loaded(st.session_state.teacher_email)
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
# PAGE 2: SLOTS HUB
# ==========================================
if st.session_state.current_view == "hub":
  st.markdown(
      f"""
      <div class="studio-banner">
          <div class="studio-banner-row">
              <div>
                  <div class="studio-brand">AttendFlow • Class Teacher Mail &amp; Alert Hub • {active_cls['name']}</div>
                  <h1 class="studio-title">Class Management Slots</h1>
                  <p class="studio-sub">Signed in as <strong>{st.session_state.teacher_email}</strong> • Active Class: <strong>{active_cls['name']}</strong> ({len(st.session_state.classes)} total classes)</p>
              </div>
              <span class="studio-badge">Alert Limit: &lt; {class_threshold}%</span>
          </div>
      </div>
      """,
      unsafe_allow_html=True,
  )

  if st.session_state.db_status_msg:
    st.warning(st.session_state.db_status_msg)

  render_app_password_manager(key_prefix="hub")
  render_class_bar(active_cls, key_prefix="hub")

  with st.container(border=True):
    tc1, tc2, tc3 = st.columns([2.4, 0.95, 0.95], vertical_alignment="center")
    with tc1:
      st.caption(
          "Drop marked attendance files in **Slot 02** to auto-calculate"
          " overall %, review/email low-attendance students in **Slot 01**, or"
          " send separate class notices in **Slot 04**."
      )
    with tc2:
      if st.button(
          "🔄 Clear %",
          key="hub_clear_pct_btn",
          use_container_width=True,
      ):
        clear_active_class_percentages()
        st.rerun()
    with tc3:
      if st.button(
          "🚪 Logout",
          key="hub_logout_btn",
          use_container_width=True,
      ):
        logout_teacher_session()
        st.rerun()

  if st.session_state.last_banner_msg:
    st.success(str(st.session_state.last_banner_msg))

  st.write("")
  m1, m2, m3, m4 = st.columns(4)
  m1.metric("Active Class", active_cls["name"])
  m2.metric("Class Students", len(summary_df))
  m3.metric(f"Low Attendance (< {class_threshold}%)", len(defaulters_df))
  m4.metric(
      "Calculated % Count",
      int(summary_df["has_attendance"].sum()) if not summary_df.empty else 0,
  )

  st.divider()
  st.subheader(f"Workspace Slots for {active_cls['name']}")
  st.caption(
      "Open any slot below to manage low-attendance alerts, marked attendance"
      " upload boxes, automation, or separate class mails."
  )

  for slot in SLOTS_CONFIG:
    with st.container(border=True):
      c_left, c_right = st.columns([3.5, 1.0], vertical_alignment="center")
      with c_left:
        points_html = "".join(f"<li>{pt}</li>" for pt in slot["points"])
        st.markdown(
            f"""
            <div class="module-row">
                <div class="module-step-box">{slot['step']}</div>
                <div>
                    <div class="module-tag">{slot['tag']}</div>
                    <h3 class="module-title">{slot['title']}</h3>
                    <p class="module-summary">{slot['summary']}</p>
                    <ul class="module-points">{points_html}</ul>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
      with c_right:
        if st.button(
            f"Open Slot {slot['step']} →",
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
                <div class="studio-brand">{active_cls['name']} • SLOT {active_slot_meta['step']}</div>
                <h1 class="studio-title">{active_slot_meta['title']}</h1>
                <p class="studio-sub">{active_slot_meta['summary']}</p>
            </div>
            <span class="studio-badge">{active_cls['name']} • Limit &lt; {class_threshold}%</span>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

nav_cols = st.columns([1.25, 0.85, 0.85, 0.85, 0.85, 0.95, 0.85], gap="small")
with nav_cols[0]:
  if st.button(
      "⬅️ All Slots",
      key="sp_nav_hub",
      use_container_width=True,
  ):
    st.session_state.current_view = "hub"
    st.rerun()

for idx, slot_item in enumerate(SLOTS_CONFIG):
  with nav_cols[idx + 1]:
    is_here = st.session_state.current_view == slot_item["id"]
    if st.button(
        f"Slot {slot_item['step']}",
        key=f"sp_nav_{slot_item['id']}",
        type="primary" if is_here else "secondary",
        use_container_width=True,
    ):
      st.session_state.current_view = slot_item["id"]
      st.rerun()

with nav_cols[5]:
  if st.button(
      "🔄 Clear %",
      key="sp_clear_pct_btn",
      use_container_width=True,
  ):
    clear_active_class_percentages()
    st.rerun()

with nav_cols[6]:
  if st.button(
      "🚪 Logout",
      key="sp_logout_btn",
      use_container_width=True,
  ):
    logout_teacher_session()
    st.rerun()

render_app_password_manager(
    key_prefix=f"sp_{active_cls['id']}_{st.session_state.current_view}"
)
render_class_bar(
    active_cls,
    key_prefix=f"sp_{active_cls['id']}_{st.session_state.current_view}",
)

if st.session_state.last_banner_msg:
  st.success(str(st.session_state.last_banner_msg))

st.write("")

class_students = active_cls.get("students", [])

# ------------------------------------------
# SLOT 01: LOW ATTENDANCE LIST & ALERTS
# ------------------------------------------
if st.session_state.current_view == "slot_1":
  with st.container(border=True):
    st.subheader(f"Low Attendance List — {active_cls['name']}")
    st.caption(
        f"Students in {active_cls['name']} below {class_threshold}%"
        " attendance limit (based on overall attendance calculated from marked"
        " attendance files)."
    )

    calc_count = (
        int(summary_df["has_attendance"].sum()) if not summary_df.empty else 0
    )
    if summary_df.empty or calc_count == 0:
      st.info(
          f"No marked attendance calculated for **{active_cls['name']}**"
          " yet. Add marked attendance files in **Slot 02** to automatically"
          " calculate overall attendance %."
      )
    elif defaulters_df.empty:
      st.success(
          f"Zero low-attendance students in {active_cls['name']}! All"
          f" students meet or exceed {class_threshold}% overall attendance."
      )
    else:
      st.dataframe(
          defaulters_df[
              [
                  "roll_no",
                  "name",
                  "email",
                  "attendance",
                  "shortfall",
              ]
          ],
          use_container_width=True,
          hide_index=True,
          column_config={
              "roll_no": "Roll No",
              "name": "Student Name",
              "email": "Email ID",
              "attendance": st.column_config.NumberColumn(
                  "Overall Attendance %", format="%.1f%%"
              ),
              "shortfall": st.column_config.NumberColumn(
                  "Shortfall %", format="%.1f%%"
              ),
          },
      )

      d_col1, d_col2 = st.columns(2)
      with d_col1:
        st.download_button(
            "⬇️ Download Low Attendance List (CSV)",
            data=defaulters_df[
                ["roll_no", "name", "email", "attendance", "shortfall", "status"]
            ]
            .to_csv(index=False)
            .encode("utf-8"),
            file_name=(
                f"low_attendance_{active_cls['id']}_{date.today()}.csv"
            ),
            mime="text/csv",
            key=f"download_defaulters_csv_btn_{active_cls['id']}",
            use_container_width=True,
        )
      with d_col2:
        if st.button(
            f"📧 Send Alert Emails to All {len(defaulters_df)} Low-Attendance Student(s)",
            type="primary",
            key=f"send_defaulters_slot1_btn_{active_cls['id']}",
            use_container_width=True,
        ):
          with st.spinner("Sending low-attendance alert emails..."):
            ok, fail = dispatch_defaulter_emails(
                defaulters_df,
                trigger_label="Manual Low Attendance Alert",
                class_obj=active_cls,
            )
          st.success(f"Sent {ok} email(s), {fail} failed.")

# ------------------------------------------
# SLOT 02: STUDENT INFO & MARKED ATTENDANCE UPLOAD BOXES
# ------------------------------------------
elif st.session_state.current_view == "slot_2":
  left_s, right_s = st.columns([1.18, 1.27], gap="large")
  with left_s:
    with st.container(border=True):
      st.subheader(f"Add Student to {active_cls['name']}")
      with st.form(
          f"add_student_form_{active_cls['id']}", clear_on_submit=True
      ):
        f_roll = st.text_input("Roll Number", placeholder="103")
        f_name = st.text_input("Student Name *", placeholder="Rohan Deshmukh")
        f_email = st.text_input(
            "Email ID *", placeholder="rohan.parent@example.com"
        )
        if st.form_submit_button("➕ Add Student", type="primary"):
          if not f_name.strip() or not f_email.strip():
            st.warning("Student Name and Email ID are required.")
          else:
            new_roll = f_roll.strip() or str(len(class_students) + 101)
            active_cls.setdefault("students", []).append({
                "roll_no": new_roll,
                "name": f_name.strip(),
                "email": f_email.strip(),
                "present_units": 0.0,
                "total_units": 0.0,
                "attendance_pct": 0.0,
                "has_attendance": False,
            })
            save_persistent_data()
            st.success(f"Added {f_name.strip()} to {active_cls['name']}.")
            st.rerun()

    # BOX 1: STUDENT INFO UPLOADER
    with st.container(border=True):
      st.subheader("📦 Box 1: Student Info Uploader")
      st.caption(
          f"Upload a .csv or .xlsx file for **{active_cls['name']}** with"
          " columns: name, email, optional roll_no."
      )
      info_file = st.file_uploader(
          "Drop Student Info File (.csv or .xlsx)",
          type=["csv", "xlsx"],
          key=f"student_info_uploader_{active_cls['id']}",
      )
      info_mode = st.radio(
          "Student Info Import Mode",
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
            "📥 Import Student Info",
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
                  "Student Info file must include 'name' and 'email' columns."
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
                roll_v = (
                    str(idx + 101)
                    if "roll_no" not in df_info.columns
                    or pd.isna(r.get("roll_no"))
                    else str(r["roll_no"]).strip()
                )
                if name_v or email_v:
                  prev = existing_by_roll.get(roll_v, {})
                  parsed_students.append({
                      "roll_no": roll_v,
                      "name": name_v,
                      "email": email_v,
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

    # BOX 2: MARKED ATTENDANCE UPLOAD BOXES (MULTI-FILE + SECONDARY BOX)
    with st.container(border=True):
      st.subheader("📦 Box 2: Marked Attendance Upload Boxes")
      st.caption(
          f"Drop one or more marked attendance files (.csv / .xlsx) for"
          f" **{active_cls['name']}**. Supports lecture/day columns"
          " (`P`/`A`, `Present`/`Absent`, `1`/`0`), `present_days`/`total_days`,"
          " or `attendance` %."
      )

      marked_batch_files = st.file_uploader(
          "Marked Attendance Box A (Add One or More Files)",
          type=["csv", "xlsx"],
          accept_multiple_files=True,
          key=f"marked_att_box_a_{active_cls['id']}",
      )
      marked_extra_files = st.file_uploader(
          "Marked Attendance Box B (Optional Extra Batch / Subject Files)",
          type=["csv", "xlsx"],
          accept_multiple_files=True,
          key=f"marked_att_box_b_{active_cls['id']}",
      )

      send_on_calc_chk = st.checkbox(
          "Automatically calculate overall % and send low-attendance alert"
          " emails",
          value=bool(st.session_state.auto_send_on_upload),
          key=f"send_on_calc_checkbox_{active_cls['id']}",
      )
      if send_on_calc_chk != st.session_state.auto_send_on_upload:
        st.session_state.auto_send_on_upload = send_on_calc_chk
        save_persistent_data()

      combined_marked_files = list(marked_batch_files or []) + list(
          marked_extra_files or []
      )

      if st.button(
          f"📊 Calculate Overall % & Send Alerts ({len(combined_marked_files)}"
          " File(s))",
          type="primary",
          key=f"calc_marked_att_btn_{active_cls['id']}",
          disabled=(len(combined_marked_files) == 0),
          use_container_width=True,
      ):
        files_ok, studs_ok, parse_errs = calculate_overall_from_files(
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

          if (
              st.session_state.auto_send_on_upload
              and not new_defaulters.empty
          ):
            with st.spinner(
                "Overall % calculated — sending low-attendance emails..."
            ):
              ok, fail = dispatch_defaulter_emails(
                  new_defaulters,
                  trigger_label="Auto After Marked Attendance Calculation",
                  class_obj=active_cls,
              )
            st.session_state.last_banner_msg = (
                f"[{active_cls['name']}] Calculated overall attendance from"
                f" {files_ok} file(s) for {studs_ok} student(s) • Sent {ok}"
                f" low-attendance email(s) ({fail} failed)."
            )
          else:
            st.session_state.last_banner_msg = (
                f"[{active_cls['name']}] Calculated overall attendance from"
                f" {files_ok} file(s) for {studs_ok} student(s)."
            )
          save_persistent_data()
          st.rerun()
        elif not parse_errs:
          st.warning("No valid attendance rows found in the uploaded files.")

  with right_s:
    with st.container(border=True):
      st.subheader(f"Student Directory — {active_cls['name']}")
      st.caption(
          "Edit Roll No, Name, or Email ID as needed. Overall Attendance % is"
          " read-only and calculated automatically from uploaded marked"
          " attendance files."
      )
      if not summary_df.empty:
        edit_df = summary_df[
            ["roll_no", "name", "email", "attendance", "status"]
        ]
        edited = st.data_editor(
            edit_df,
            use_container_width=True,
            hide_index=True,
            num_rows="dynamic",
            column_config={
                "roll_no": "Roll No",
                "name": "Student Name",
                "email": "Email ID",
                "attendance": st.column_config.NumberColumn(
                    "Overall %", disabled=True, format="%.1f%%"
                ),
                "status": st.column_config.TextColumn("Status", disabled=True),
            },
            key=f"dir_editor_{active_cls['id']}",
        )
        if st.button(
            "💾 Save Student Details",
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
            rv = (
                str(idx + 101)
                if pd.isna(r.get("roll_no"))
                else str(r["roll_no"]).strip()
            )
            old = by_roll.get(rv, {})
            if nv or ev:
              new_list.append({
                  "roll_no": rv,
                  "name": nv,
                  "email": ev,
                  "present_units": float(
                      old.get("present_units", 0.0) or 0.0
                  ),
                  "total_units": float(old.get("total_units", 0.0) or 0.0),
                  "attendance_pct": float(
                      old.get("attendance_pct", 0.0) or 0.0
                  ),
                  "has_attendance": bool(old.get("has_attendance", False)),
              })
          active_cls["students"] = new_list
          save_persistent_data()
          st.success(f"Student details saved for {active_cls['name']}!")
          st.rerun()
      else:
        st.info(f"No students added to {active_cls['name']} yet.")

# ------------------------------------------
# SLOT 03: AUTO-EMAIL & TEMPLATE SETTINGS
# ------------------------------------------
elif st.session_state.current_view == "slot_3":
  with st.container(border=True):
    st.subheader("Automation Rules & Low-Attendance Email Template")
    auto_up = st.toggle(
        "Automatically send low-attendance alert emails when marked"
        " attendance files are calculated",
        value=bool(st.session_state.auto_send_on_upload),
        key="auto_upload_toggle",
    )
    if auto_up != st.session_state.auto_send_on_upload:
      st.session_state.auto_send_on_upload = auto_up
      save_persistent_data()

    subj_in = st.text_input(
        "Low-Attendance Email Subject",
        value=st.session_state.subject_template,
        key="tpl_subject_input",
    )
    body_in = st.text_area(
        "Low-Attendance Email Body (placeholders: {name}, {class_name},"
        " {attendance}, {threshold}, {date})",
        value=st.session_state.body_template,
        height=135,
        key="tpl_body_input",
    )

    c_t1, c_t2 = st.columns(2)
    with c_t1:
      if st.button(
          "💾 Save Template Settings",
          type="primary",
          key="save_tpl_btn",
          use_container_width=True,
      ):
        st.session_state.subject_template = subj_in
        st.session_state.body_template = body_in
        save_persistent_data()
        st.success("Template saved!")
    with c_t2:
      if st.button(
          f"📧 Send Low-Attendance Emails to {len(defaulters_df)} Student(s) in"
          f" {active_cls['name']} Now",
          key=f"manual_send_slot3_btn_{active_cls['id']}",
          disabled=defaulters_df.empty,
          use_container_width=True,
      ):
        st.session_state.subject_template = subj_in
        st.session_state.body_template = body_in
        with st.spinner("Sending low-attendance emails..."):
          ok, fail = dispatch_defaulter_emails(
              defaulters_df,
              trigger_label="Manual Low Attendance Send",
              class_obj=active_cls,
          )
        st.success(f"Sent {ok} email(s), {fail} failed.")

    if st.session_state.dispatch_history:
      st.divider()
      st.subheader("Email Dispatch History")
      st.dataframe(
          pd.DataFrame(st.session_state.dispatch_history),
          use_container_width=True,
          hide_index=True,
      )

# ------------------------------------------
# SLOT 04: SEPARATE CLASS & ALL-CLASS NOTICE MAILER
# ------------------------------------------
elif st.session_state.current_view == "slot_4":
  classes_map: dict[str, dict] = st.session_state.classes
  all_class_ids = list(classes_map.keys())
  notice_sel_key = "slot4_selected_class_ids"

  if notice_sel_key not in st.session_state:
    st.session_state[notice_sel_key] = [active_cls["id"]]
  else:
    filtered_ids = [
        cid for cid in st.session_state[notice_sel_key] if cid in classes_map
    ]
    if filtered_ids != st.session_state[notice_sel_key]:
      st.session_state[notice_sel_key] = filtered_ids
    if not st.session_state[notice_sel_key] and all_class_ids:
      st.session_state[notice_sel_key] = [active_cls["id"]]

  def _select_all_notice_classes() -> None:
    st.session_state[notice_sel_key] = list(st.session_state.classes.keys())

  def _select_active_notice_class() -> None:
    st.session_state[notice_sel_key] = [st.session_state.active_class_id]

  with st.container(border=True):
    st.subheader("Separate Class or All-Class Notice Mailer")
    st.caption(
        "Send a separate notice to one selected class or click **Select All"
        " Classes** to email all classes at once. Placeholders:"
        " `{name}`, `{class_name}`, `{roll_no}`, `{date}`."
    )

    sel_col1, sel_col2, sel_col3 = st.columns(
        [2.4, 1.0, 1.0], vertical_alignment="bottom"
    )
    with sel_col1:
      chosen_class_ids = st.multiselect(
          "Target Class(es)",
          options=all_class_ids,
          format_func=lambda cid: (
              f"{classes_map[cid]['name']}"
              f" ({len(classes_map[cid].get('students') or [])} students)"
          ),
          key=notice_sel_key,
      )
    with sel_col2:
      st.button(
          "☑️ Select All Classes",
          key="slot4_select_all_btn",
          on_click=_select_all_notice_classes,
          use_container_width=True,
      )
    with sel_col3:
      st.button(
          "🎯 Active Class Only",
          key="slot4_active_only_btn",
          on_click=_select_active_notice_class,
          use_container_width=True,
      )

    selected_class_objs = [
        classes_map[cid] for cid in chosen_class_ids if cid in classes_map
    ]
    total_target_students = sum(
        len(c.get("students") or []) for c in selected_class_objs
    )
    valid_recipients = [
        (c, s)
        for c in selected_class_objs
        for s in (c.get("students") or [])
        if isinstance(s, dict) and "@" in str(s.get("email") or "").strip()
    ]

    target_summary_label = (
        "All Classes"
        if len(selected_class_objs) == len(all_class_ids)
        and len(all_class_ids) > 1
        else (
            ", ".join(c["name"] for c in selected_class_objs)
            if selected_class_objs
            else "None"
        )
    )

    st.info(
        f"Targets: **{target_summary_label}** • Class(es):"
        f" **{len(selected_class_objs)}** • Total Students:"
        f" **{total_target_students}** • Valid Email Recipients:"
        f" **{len(valid_recipients)}**"
    )

    with st.expander(
        "Preview Recipients Across Selected Class(es)", expanded=False
    ):
      if valid_recipients or total_target_students > 0:
        preview_rows = []
        for c in selected_class_objs:
          for i, s in enumerate(c.get("students") or []):
            if not isinstance(s, dict):
              continue
            preview_rows.append({
                "Class": c["name"],
                "Roll No": str(s.get("roll_no", i + 101)).strip(),
                "Name": str(s.get("name", "Student")).strip(),
                "Email": str(s.get("email") or "").strip(),
            })
        st.dataframe(
            pd.DataFrame(preview_rows),
            use_container_width=True,
            hide_index=True,
        )
      else:
        st.warning(
            "No students found in the selected class(es). Add students in Slot"
            " 02 first."
        )

    default_subj = (
        f"Notice for All Classes ({date.today()})"
        if len(selected_class_objs) > 1
        else f"Notice for {active_cls['name']} ({date.today()})"
    )
    default_body = (
        "Dear Parent / Student,\n\n"
        "Here is an important notice for {class_name}:\n\n"
        "[Write your notice here]\n\n"
        "Regards,\nClass Teacher"
    )

    notice_subject = st.text_input(
        "Notice Subject (Editable)",
        value=default_subj,
        key="notice_subject_input_multi",
    )
    notice_body = st.text_area(
        "Notice Message (Editable)",
        value=default_body,
        height=180,
        key="notice_body_input_multi",
    )

    if st.button(
        f"📢 Send Notice to {len(selected_class_objs)} Class(es)"
        f" ({len(valid_recipients)} recipient(s))",
        type="primary",
        key="send_class_notice_btn_multi",
        disabled=(len(selected_class_objs) == 0 or len(valid_recipients) == 0),
        use_container_width=True,
    ):
      if not notice_subject.strip() or not notice_body.strip():
        st.warning("Please enter both a notice subject and notice message.")
      else:
        with st.spinner(
            f"Sending notice to {len(selected_class_objs)} class(es)..."
        ):
          ok, fail, errs = send_class_notice_emails(
              notice_subject=notice_subject.strip(),
              notice_body=notice_body.strip(),
              target_classes=selected_class_objs,
          )
        if ok > 0:
          st.success(
              f"Sent notice to {ok} recipient(s) across"
              f" {len(selected_class_objs)} class(es) ({fail} skipped/failed)."
          )
        else:
          st.error(
              f"Could not send notice ({fail} failed). Check your Gmail App"
              " Password and student emails."
          )
        for err_msg in errs[:8]:
          st.warning(err_msg)
