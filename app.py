import os
import smtplib
import sqlite3
from email.message import EmailMessage
from flask import Flask, render_template_string, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash
from cryptography.fernet import Fernet

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or os.urandom(24)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
KEY_FILE = os.path.join(BASE_DIR, "secret.key")
DB_NAME = os.path.join(BASE_DIR, "users.db")

LOGIN_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Workspace Portal | Sign In</title>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
    <style>
        :root {
            --primary: #2563eb;
            --primary-hover: #1d4ed8;
            --bg-gradient: linear-gradient(135deg, #0f172a 0%, #1e293b 100%);
            --surface: #ffffff;
            --text-main: #0f172a;
            --text-muted: #64748b;
            --border: #e2e8f0;
        }

        * { box-sizing: border-box; margin: 0; padding: 0; font-family: 'Inter', sans-serif; }

        body {
            background: var(--bg-gradient);
            min-height: 100vh;
            display: flex;
            align-items: center;
            justify-content: center;
            padding: 20px;
        }

        .auth-card {
            background: var(--surface);
            width: 100%;
            max-width: 440px;
            border-radius: 16px;
            box-shadow: 0 25px 50px -12px rgba(0, 0, 0, 0.4);
            padding: 40px;
            animation: fadeIn 0.4s ease-out;
        }

        @keyframes fadeIn {
            from { opacity: 0; transform: translateY(10px); }
            to { opacity: 1; transform: translateY(0); }
        }

        .brand-header { text-align: center; margin-bottom: 28px; }
        .brand-logo {
            width: 48px; height: 48px; background: #eff6ff; color: var(--primary);
            border-radius: 12px; display: inline-flex; align-items: center;
            justify-content: center; font-weight: 700; font-size: 20px; margin-bottom: 12px;
        }
        .brand-header h1 { font-size: 22px; color: var(--text-main); font-weight: 700; }
        .brand-header p { font-size: 14px; color: var(--text-muted); margin-top: 4px; }

        .tabs {
            display: grid; grid-template-columns: 1fr 1fr;
            background: #f1f5f9; padding: 4px; border-radius: 10px; margin-bottom: 24px;
        }
        .tab-btn {
            border: none; background: transparent; padding: 10px;
            font-size: 13px; font-weight: 600; color: var(--text-muted);
            border-radius: 8px; cursor: pointer; transition: all 0.2s;
        }
        .tab-btn.active {
            background: var(--surface); color: var(--text-main);
            box-shadow: 0 1px 3px rgba(0,0,0,0.1);
        }

        .form-group { margin-bottom: 18px; }
        label { display: block; font-size: 13px; font-weight: 600; color: var(--text-main); margin-bottom: 6px; }
        input {
            width: 100%; padding: 12px 14px; border: 1px solid var(--border);
            border-radius: 8px; font-size: 14px; transition: border-color 0.2s, box-shadow 0.2s;
        }
        input:focus {
            outline: none; border-color: var(--primary);
            box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.15);
        }

        .app-pw-field { display: none; }
        .app-pw-field.visible { display: block; animation: fadeIn 0.3s ease; }

        .hint { font-size: 12px; color: var(--text-muted); margin-top: 6px; display: flex; justify-content: space-between; }
        .char-count { font-weight: 600; color: var(--primary); }

        .submit-btn {
            width: 100%; padding: 13px; background: var(--primary); color: white;
            border: none; border-radius: 8px; font-size: 15px; font-weight: 600;
            cursor: pointer; transition: background 0.2s; margin-top: 8px;
        }
        .submit-btn:hover { background: var(--primary-hover); }

        .alert {
            padding: 12px; border-radius: 8px; font-size: 13px; margin-bottom: 20px; font-weight: 500;
        }
        .alert.error { background: #fef2f2; color: #b91c1c; border: 1px solid #fecaca; }
        .alert.success { background: #f0fdf4; color: #15803d; border: 1px solid #bbf7d0; }
    </style>
</head>
<body>

<div class="auth-card">
    <div class="brand-header">
        <div class="brand-logo">M</div>
        <h1>MailSync Pro</h1>
        <p id="subtitle">Sign in with your saved credentials</p>
    </div>

    {% with messages = get_flashed_messages(with_categories=true) %}
        {% if messages %}
            {% for category, message in messages %}
                <div class="alert {{ category }}">{{ message }}</div>
            {% endfor %}
        {% endif %}
    {% endwith %}

    <div class="tabs">
        <button type="button" class="tab-btn active" id="tab-returning" onclick="switchMode('returning')">Returning Login</button>
        <button type="button" class="tab-btn" id="tab-first" onclick="switchMode('first_time')">First-Time Setup</button>
    </div>

    <form method="POST" action="/">
        <input type="hidden" name="action" id="form-action" value="returning">

        <div class="form-group">
            <label for="email">Gmail Address</label>
            <input type="email" id="email" name="email" placeholder="you@gmail.com" required>
        </div>

        <div class="form-group">
            <label for="password">Account Password</label>
            <input type="password" id="password" name="password" placeholder="••••••••••••" required>
        </div>

        <div class="form-group app-pw-field" id="app-pw-container">
            <label for="app_password">16-Character Gmail App Password</label>
            <input type="text" id="app_password" name="app_password" placeholder="xxxx xxxx xxxx xxxx" maxlength="20" oninput="updateCount(this)">
            <div class="hint">
                <span>Saved securely for future logins</span>
                <span class="char-count" id="char-counter">0 / 16</span>
            </div>
        </div>

        <button type="submit" class="submit-btn" id="submit-btn">Sign In</button>
    </form>
</div>

<script>
    function switchMode(mode) {
        const isFirst = mode === 'first_time';
        document.getElementById('form-action').value = mode;
        document.getElementById('tab-returning').classList.toggle('active', !isFirst);
        document.getElementById('tab-first').classList.toggle('active', isFirst);

        const appPwContainer = document.getElementById('app-pw-container');
        const appPwInput = document.getElementById('app_password');

        if (isFirst) {
            appPwContainer.classList.add('visible');
            appPwInput.required = true;
            document.getElementById('subtitle').innerText = 'Save your App Password once for fast access';
            document.getElementById('submit-btn').innerText = 'Save & Continue';
        } else {
            appPwContainer.classList.remove('visible');
            appPwInput.required = false;
            document.getElementById('subtitle').innerText = 'Sign in with your saved credentials';
            document.getElementById('submit-btn').innerText = 'Sign In';
        }
    }

    function updateCount(input) {
        const clean = input.value.replace(/[\\s-]+/g, '');
        document.getElementById('char-counter').innerText = `${clean.length} / 16`;
    }
</script>

</body>
</html>
"""

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Dashboard | MailSync Pro</title>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
    <style>
        :root {
            --primary: #2563eb;
            --primary-hover: #1d4ed8;
            --bg: #f8fafc;
            --surface: #ffffff;
            --text-main: #0f172a;
            --text-muted: #64748b;
            --border: #e2e8f0;
        }

        * { box-sizing: border-box; margin: 0; padding: 0; font-family: 'Inter', sans-serif; }
        body { background: var(--bg); color: var(--text-main); }

        .navbar {
            background: var(--surface); border-bottom: 1px solid var(--border);
            padding: 16px 32px; display: flex; justify-content: space-between; align-items: center;
        }
        .nav-brand { font-weight: 700; font-size: 18px; display: flex; align-items: center; gap: 10px; }
        .nav-brand span {
            background: var(--primary); color: white; width: 32px; height: 32px;
            border-radius: 8px; display: inline-flex; align-items: center; justify-content: center;
        }
        .nav-user { display: flex; align-items: center; gap: 16px; font-size: 14px; color: var(--text-muted); }
        .logout-btn {
            text-decoration: none; color: #ef4444; font-weight: 600;
            padding: 8px 14px; border-radius: 6px; border: 1px solid #fecaca; background: #fef2f2;
        }

        .container { max-width: 820px; margin: 40px auto; padding: 0 20px; }

        .card {
            background: var(--surface); border: 1px solid var(--border);
            border-radius: 14px; padding: 32px; box-shadow: 0 4px 6px -1px rgba(0,0,0,0.03);
            margin-bottom: 24px;
        }

        .card-header { margin-bottom: 24px; border-bottom: 1px solid var(--border); padding-bottom: 16px; }
        .card-header h2 { font-size: 18px; font-weight: 700; }
        .card-header p { font-size: 14px; color: var(--text-muted); margin-top: 4px; }

        .status-box {
            background: #f1f5f9; padding: 16px 20px; border-radius: 10px;
            display: flex; justify-content: space-between; align-items: center; margin-bottom: 24px;
        }
        .status-label { font-size: 12px; text-transform: uppercase; letter-spacing: 0.05em; color: var(--text-muted); font-weight: 600; }
        .status-value { font-family: monospace; font-size: 16px; font-weight: 600; margin-top: 4px; color: var(--text-main); }
        .badge {
            background: #dcfce7; color: #166534; font-size: 12px; font-weight: 600;
            padding: 4px 10px; border-radius: 20px;
        }

        .form-row { display: flex; gap: 12px; align-items: flex-start; }
        .form-group { margin-bottom: 16px; }
        .input-wrapper { flex: 1; }
        label { display: block; font-size: 13px; font-weight: 600; margin-bottom: 6px; }
        input, textarea {
            width: 100%; padding: 12px 14px; border: 1px solid var(--border);
            border-radius: 8px; font-size: 14px; font-family: 'Inter', sans-serif;
        }
        input:focus, textarea:focus { outline: none; border-color: var(--primary); box-shadow: 0 0 0 3px rgba(37,99,235,0.15); }

        .btn-primary {
            background: var(--primary); color: white; border: none; padding: 12px 24px;
            border-radius: 8px; font-size: 14px; font-weight: 600; cursor: pointer; white-space: nowrap;
        }
        .btn-primary:hover { background: var(--primary-hover); }

        .hint { font-size: 12px; color: var(--text-muted); margin-top: 6px; }

        .alert { padding: 12px 16px; border-radius: 8px; font-size: 14px; margin-bottom: 20px; font-weight: 500; }
        .alert.error { background: #fef2f2; color: #b91c1c; border: 1px solid #fecaca; }
        .alert.success { background: #f0fdf4; color: #15803d; border: 1px solid #bbf7d0; }
    </style>
</head>
<body>

<nav class="navbar">
    <div class="nav-brand"><span>M</span> MailSync Pro</div>
    <div class="nav-user">
        <span>{{ email }}</span>
        <a href="/logout" class="logout-btn">Sign Out</a>
    </div>
</nav>

<div class="container">
    {% with messages = get_flashed_messages(with_categories=true) %}
        {% if messages %}
            {% for category, message in messages %}
                <div class="alert {{ category }}">{{ message }}</div>
            {% endfor %}
        {% endif %}
    {% endwith %}

    <div class="card">
        <div class="card-header">
            <h2>Gmail App Password Settings</h2>
            <p>Your 16-character Google App Password is encrypted and automatically loaded when you sign in.</p>
        </div>

        <div class="status-box">
            <div>
                <div class="status-label">Active Saved App Password</div>
                <div class="status-value">{{ masked_pw }}</div>
            </div>
            <span class="badge">● Encrypted & Active</span>
        </div>

        <form method="POST" action="/dashboard">
            <input type="hidden" name="form_type" value="update_password">
            <label>Update 16-Character App Password</label>
            <div class="form-row">
                <div class="input-wrapper">
                    <input type="text" name="new_app_password" placeholder="Enter new 16-character App Password" maxlength="20" required oninput="checkLen(this)">
                    <div class="hint" id="update-hint">Spaces/hyphens are automatically removed (0 / 16 characters)</div>
                </div>
                <button type="submit" class="btn-primary">Update Password</button>
            </div>
        </form>
    </div>

    <div class="card">
        <div class="card-header">
            <h2>Send Test Email via Gmail</h2>
            <p>Uses your logged-in Gmail account and decrypted 16-character App Password.</p>
        </div>

        <form method="POST" action="/dashboard">
            <input type="hidden" name="form_type" value="send_test">
            <div class="form-group">
                <label for="recipient_email">Recipient Email</label>
                <input type="email" id="recipient_email" name="recipient_email" placeholder="recipient@example.com" required>
            </div>
            <div class="form-group">
                <label for="subject">Subject</label>
                <input type="text" id="subject" name="subject" placeholder="MailSync Pro Test">
            </div>
            <div class="form-group">
                <label for="body">Message</label>
                <textarea id="body" name="body" rows="4" placeholder="Write your message..." required></textarea>
            </div>
            <button type="submit" class="btn-primary">Send Email</button>
        </form>
    </div>
</div>

<script>
    function checkLen(input) {
        const clean = input.value.replace(/[\\s-]+/g, '');
        document.getElementById('update-hint').innerText = `Spaces/hyphens are automatically removed (${clean.length} / 16 characters)`;
    }
</script>

</body>
</html>
"""


def get_cipher() -> Fernet:
    """Load or generate the Fernet encryption key for 16-character App Passwords."""
    if not os.path.exists(KEY_FILE):
        with open(KEY_FILE, "wb") as f:
            f.write(Fernet.generate_key())
    with open(KEY_FILE, "rb") as f:
        return Fernet(f.read())


cipher = get_cipher()


def get_db_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_db_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                encrypted_app_password TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()


def normalize_app_password(raw_value: str) -> str:
    """Remove spaces/hyphens so 16-character Google App Passwords validate cleanly."""
    return "".join(raw_value.split()).replace("-", "")


def mask_app_password(plain_pw: str) -> str:
    if len(plain_pw) < 8:
        return "•" * len(plain_pw)
    return f"{plain_pw[:4]} •••• •••• {plain_pw[-4:]}"


def send_gmail_message(
    sender_email: str,
    app_password: str,
    recipient_email: str,
    subject: str,
    body: str,
) -> None:
    """Send an email through Gmail SMTP using the user's decrypted 16-char App Password."""
    msg = EmailMessage()
    msg["From"] = sender_email
    msg["To"] = recipient_email
    msg["Subject"] = subject
    msg.set_content(body)

    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as server:
        server.login(sender_email, app_password)
        server.send_message(msg)


@app.route("/", methods=["GET", "POST"])
def login():
    if "user_email" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        action = request.form.get("action", "returning").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not email or not password:
            flash("Please enter both your Gmail address and account password.", "error")
            return redirect(url_for("login"))

        with get_db_connection() as conn:
            user = conn.execute(
                "SELECT id, email, password_hash, encrypted_app_password FROM users WHERE email = ?",
                (email,),
            ).fetchone()

            if action == "first_time":
                app_password = normalize_app_password(request.form.get("app_password", ""))

                if user:
                    flash(
                        "This Gmail is already registered. Switch to 'Returning Login' and sign in with your Gmail and password.",
                        "error",
                    )
                    return redirect(url_for("login"))

                if len(app_password) != 16:
                    flash("Google App Password must be exactly 16 characters.", "error")
                    return redirect(url_for("login"))

                pw_hash = generate_password_hash(password)
                enc_app_pw = cipher.encrypt(app_password.encode("utf-8")).decode("utf-8")

                conn.execute(
                    """
                    INSERT INTO users (email, password_hash, encrypted_app_password)
                    VALUES (?, ?, ?)
                    """,
                    (email, pw_hash, enc_app_pw),
                )
                conn.commit()

                session.clear()
                session["user_email"] = email
                flash("Account created and 16-character Gmail App Password saved!", "success")
                return redirect(url_for("dashboard"))

            elif action == "returning":
                if not user or not check_password_hash(user["password_hash"], password):
                    flash("Invalid Gmail address or password.", "error")
                    return redirect(url_for("login"))

                session.clear()
                session["user_email"] = user["email"]
                flash("Signed in using your saved credentials.", "success")
                return redirect(url_for("dashboard"))

            else:
                flash("Invalid login mode selected.", "error")
                return redirect(url_for("login"))

    return render_template_string(LOGIN_HTML)


@app.route("/dashboard", methods=["GET", "POST"])
def dashboard():
    if "user_email" not in session:
        return redirect(url_for("login"))

    email = session["user_email"]

    with get_db_connection() as conn:
        user = conn.execute(
            "SELECT id, email, encrypted_app_password FROM users WHERE email = ?",
            (email,),
        ).fetchone()

        if not user:
            session.clear()
            flash("User session expired. Please sign in again.", "error")
            return redirect(url_for("login"))

        decrypted_app_pw = cipher.decrypt(
            user["encrypted_app_password"].encode("utf-8")
        ).decode("utf-8")

        if request.method == "POST":
            form_type = request.form.get("form_type", "update_password")

            if form_type == "update_password":
                new_app_pw = normalize_app_password(request.form.get("new_app_password", ""))

                if len(new_app_pw) != 16:
                    flash("New App Password must be exactly 16 characters.", "error")
                else:
                    enc_new_pw = cipher.encrypt(new_app_pw.encode("utf-8")).decode("utf-8")
                    conn.execute(
                        """
                        UPDATE users
                        SET encrypted_app_password = ?, updated_at = CURRENT_TIMESTAMP
                        WHERE email = ?
                        """,
                        (enc_new_pw, email),
                    )
                    conn.commit()
                    decrypted_app_pw = new_app_pw
                    flash("16-character Gmail App Password updated successfully!", "success")

            elif form_type == "send_test":
                recipient = request.form.get("recipient_email", "").strip()
                subject = request.form.get("subject", "MailSync Pro Test").strip()
                body = request.form.get("body", "").strip()

                if not recipient or not body:
                    flash("Recipient email and message body are required to send.", "error")
                else:
                    try:
                        send_gmail_message(
                            sender_email=email,
                            app_password=decrypted_app_pw,
                            recipient_email=recipient,
                            subject=subject or "MailSync Pro Test",
                            body=body,
                        )
                        flash(f"Email sent to {recipient} using your saved App Password!", "success")
                    except Exception as exc:
                        flash(f"Failed to send email: {exc}", "error")

    return render_template_string(
        DASHBOARD_HTML,
        email=email,
        masked_pw=mask_app_password(decrypted_app_pw),
    )


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been signed out.", "success")
    return redirect(url_for("login"))


init_db()

if __name__ == "__main__":
    app.run(debug=True)
