import os
import json
import sqlite3
from collections import Counter
from datetime import datetime
from flask import Flask, render_template, render_template_string, request, redirect, url_for, flash, session

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "patient_care_barguna_secret_key")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_NAME = os.path.join(BASE_DIR, "hospital.db")

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

ADMIN_PIN = os.environ.get("ADMIN_PIN", "pcare")

INITIAL_EMPLOYEES = [
    ("Dr. Abdul Khalek", "RMO", "Full time", "", ""),
    ("Md. Taslim Uddin Jewel", "Manager (Information)", "03:00 pm", "09:00 pm", ""),
    ("Safaat Ullah", "Receptionist", "08:30 am", "02:30 pm", ""),
    ("Becharon Chandra Roy", "Manager (Marketing)", "-", "-", ""),
    ("Nusrat Jahan Sony", "Receptionist", "02:30 pm", "09:00 pm", ""),
    ("Arafat Islam Omi", "Blood Collection (Assist)", "09:00 pm", "09:00 am", ""),
    ("Rahmatullah Zisan", "It Officer", "-", "-", ""),
    ("Prosanto Baral", "Lab Technologist", "09:00 am", "10:00 pm", ""),
    ("Sabiha Akter Sayma", "Lab Assistant", "Off", "", ""),
    ("Sagor Chandra Sikder", "Lab Assistant (Blood Collector)", "09:00 am", "09:00 pm", ""),
    ("Nasrin Akter", "OT Incharge (Nurse)", "", "", ""),
    ("Rina", "Nurse", "-", "-", ""),
    ("Kali Rani", "Nurse", "08:00 am", "02:00 am", ""),
    ("Tanzila", "Nurse", "08:00 pm", "08:00 am", ""),
    ("Angali", "Nurse", "02:00 pm", "08:00 pm", ""),
    ("Fatematuzzohora", "Doctor Assistant", "02:00 pm", "09:00 pm", ""),
    ("Dulia Akther Shathi", "Doctor Assistant", "09:00 am", "09:00 pm", ""),
    ("Arman Dakua", "Doctor Assistant", "09:00 am", "09:00 pm", ""),
    ("Abbas Uddin Nepu", "Electrician", "-", "-", ""),
    ("Sobuj Sardar", "Ward Boy", "09:00 am", "09:00 pm", ""),
    ("Aklima Begum", "Cleaner", "Full time", "", ""),
    ("Afroja Akter", "Cleaner", "02:00 pm", "08:00 pm", ""),
    ("Nazma", "Cleaner", "09:00 pm", "09:00 am", ""),
    ("Monika Sarkar", "Ayea", "Full time", "", ""),
    ("Salma", "Ayea", "-", "-", ""),
    ("Arif", "Night Guard", "-", "-", ""),
]


def get_db():
    if DATABASE_URL:
        import psycopg
        from psycopg.rows import dict_row
        return psycopg.connect(DATABASE_URL, row_factory=dict_row), True
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn, False


def q(sql, is_pg):
    return sql.replace("?", "%s") if is_pg else sql


def init_db():
    conn, is_pg = get_db()
    cur = conn.cursor()

    if is_pg:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS employees (
                id SERIAL PRIMARY KEY,
                sort_order INTEGER NOT NULL,
                name TEXT NOT NULL,
                designation TEXT NOT NULL,
                morning_shift TEXT DEFAULT '',
                afternoon_shift TEXT DEFAULT '',
                remarks TEXT DEFAULT ''
            )
        """)
    else:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS employees (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sort_order INTEGER NOT NULL,
                name TEXT NOT NULL,
                designation TEXT NOT NULL,
                morning_shift TEXT DEFAULT '',
                afternoon_shift TEXT DEFAULT '',
                remarks TEXT DEFAULT ''
            )
        """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS schedule_history (
            schedule_date TEXT PRIMARY KEY,
            data_json TEXT NOT NULL,
            saved_at TEXT NOT NULL
        )
    """)

    cur.execute("SELECT COUNT(*) AS cnt FROM employees")
    if cur.fetchone()["cnt"] == 0:
        for idx, emp in enumerate(INITIAL_EMPLOYEES, start=1):
            cur.execute(
                q("""INSERT INTO employees (sort_order, name, designation, morning_shift, afternoon_shift, remarks)
                     VALUES (?, ?, ?, ?, ?, ?)""", is_pg),
                (idx, emp[0], emp[1], emp[2], emp[3], emp[4])
            )

    cur.execute("SELECT value FROM settings WHERE key = 'schedule_date'")
    if not cur.fetchone():
        today_str = datetime.now().strftime("%d.%m.%Y")
        cur.execute(q("INSERT INTO settings (key, value) VALUES ('schedule_date', ?)", is_pg), (today_str,))

    conn.commit()
    conn.close()


init_db()


def resequence_orders(conn, is_pg):
    cur = conn.cursor()
    cur.execute("SELECT id FROM employees ORDER BY sort_order ASC, id ASC")
    rows = cur.fetchall()
    for idx, row in enumerate(rows, start=1):
        cur.execute(q("UPDATE employees SET sort_order = ? WHERE id = ?", is_pg), (idx, int(row["id"])))
    conn.commit()


def compute_stats(employees):
    total = len(employees)
    active = morning = afternoon = 0
    for emp in employees:
        m = (emp["morning_shift"] or "").strip().lower()
        a = (emp["afternoon_shift"] or "").strip().lower()
        m_ok = bool(m and m != "-" and m != "off")
        a_ok = bool(a and a != "-" and a != "off")
        if m_ok:
            morning += 1
        if a_ok:
            afternoon += 1
        if m_ok or a_ok:
            active += 1
    return {"total": total, "active": active, "morning": morning, "afternoon": afternoon}


def get_common_context(cur):
    cur.execute("SELECT key, value FROM settings")
    s = {r["key"]: r["value"] for r in cur.fetchall()}
    current_date = s.get("schedule_date", datetime.now().strftime("%d.%m.%Y"))
    app_info = {
        "hospital_name": s.get("hospital_name", "Patient Care Hospital & Diagnostic Center"),
        "hospital_address": s.get("hospital_address", "College Road, Barguna"),
        "hospital_slogan": s.get("hospital_slogan", "Better Care • Healthier Community"),
    }
    cur.execute("SELECT schedule_date FROM schedule_history ORDER BY saved_at DESC")
    history_dates = [r["schedule_date"] for r in cur.fetchall()]
    return current_date, history_dates, app_info


def get_admin_pin(cur):
    cur.execute("SELECT value FROM settings WHERE key = 'admin_pin'")
    row = cur.fetchone()
    return row["value"] if row and row["value"] else ADMIN_PIN


LOGIN_HTML = """
<!DOCTYPE html>
<html lang="bn">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Admin Login - Patient Care</title>
    <style>
        body { font-family: sans-serif; background: #eef4f7; display: flex; justify-content: center; align-items: center; height: 100vh; margin: 0; }
        .card { background: #fff; padding: 28px; border-radius: 10px; box-shadow: 0 4px 15px rgba(0,0,0,0.1); width: 90%; max-width: 340px; text-align: center; }
        h2 { color: #0b4f6c; margin-bottom: 15px; }
        input { width: 100%; padding: 10px; margin: 10px 0; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 16px; text-align: center; box-sizing: border-box; }
        button { width: 100%; padding: 10px; background: #0b4f6c; color: #fff; border: none; border-radius: 6px; font-size: 16px; font-weight: bold; cursor: pointer; }
        .err { color: #dc2626; font-size: 14px; margin-bottom: 8px; }
        a { display: inline-block; margin-top: 12px; color: #475569; text-decoration: none; font-size: 14px; }
    </style>
</head>
<body>
    <div class="card">
        <h2>🔒 Admin Login</h2>
        {% if error %}<div class="err">{{ error }}</div>{% endif %}
        <form method="POST">
            <input type="password" name="pin" placeholder="এডমিন পিন দিন" required autofocus>
            <button type="submit">লগইন করুন</button>
        </form>
        <a href="{{ url_for('index') }}">← শিডিউল দেখুন</a>
    </div>
</body>
</html>
"""


@app.route("/admin-login", methods=["GET", "POST"])
def admin_login():
    error = None
    if request.method == "POST":
        conn, _ = get_db()
        cur = conn.cursor()
        valid_pin = get_admin_pin(cur)
        conn.close()
        if request.form.get("pin") == valid_pin:
            session["is_admin"] = True
            return redirect(url_for("index", mode="admin"))
        error = "ভুল পিন! আবার চেষ্টা করুন।"
    return render_template_string(LOGIN_HTML, error=error)


@app.route("/logout")
def logout():
    session.pop("is_admin", None)
    flash("সফলভাবে লগআউট হয়েছেন।", "success")
    return redirect(url_for("index"))


@app.route("/")
def index():
    selected_date = request.args.get("date", "").strip()
    requested_mode = request.args.get("mode", "view")

    conn, is_pg = get_db()
    cur = conn.cursor()
    current_date, history_dates, app_info = get_common_context(cur)

    if selected_date:
        cur.execute(q("SELECT data_json FROM schedule_history WHERE schedule_date = ?", is_pg), (selected_date,))
        hist_row = cur.fetchone()
        if hist_row:
            employees = json.loads(hist_row["data_json"])
            conn.close()
            return render_template(
                "index.html",
                active_tab="schedule",
                employees=employees,
                schedule_date=selected_date,
                current_date=current_date,
                history_dates=history_dates,
                app_info=app_info,
                is_history=True,
                mode="view"
            )

    if requested_mode == "admin" and not session.get("is_admin"):
        conn.close()
        return redirect(url_for("admin_login"))
    mode = "admin" if (requested_mode == "admin" and session.get("is_admin")) else "view"

    cur.execute("SELECT * FROM employees ORDER BY sort_order ASC, id ASC")
    employees = cur.fetchall()
    conn.close()

    return render_template(
        "index.html",
        active_tab="schedule",
        employees=employees,
        schedule_date=current_date,
        current_date=current_date,
        history_dates=history_dates,
        app_info=app_info,
        is_history=False,
        mode=mode
    )


@app.route("/dashboard")
def dashboard():
    conn, _ = get_db()
    cur = conn.cursor()
    current_date, history_dates, app_info = get_common_context(cur)
    cur.execute("SELECT * FROM employees ORDER BY sort_order ASC, id ASC")
    employees = cur.fetchall()
    conn.close()

    stats = compute_stats(employees)
    desig_counts = Counter(emp["designation"] for emp in employees).most_common()
    mode = "admin" if session.get("is_admin") else "view"

    return render_template(
        "index.html",
        active_tab="dashboard",
        stats=stats,
        desig_counts=desig_counts,
        schedule_date=current_date,
        current_date=current_date,
        history_dates=history_dates,
        app_info=app_info,
        is_history=False,
        mode=mode
    )


@app.route("/attendance")
def attendance():
    conn, _ = get_db()
    cur = conn.cursor()
    current_date, history_dates, app_info = get_common_context(cur)
    cur.execute("SELECT schedule_date, data_json, saved_at FROM schedule_history ORDER BY saved_at DESC")
    rows = cur.fetchall()
    conn.close()

    records = []
    for r in rows:
        emps = json.loads(r["data_json"])
        st = compute_stats(emps)
        records.append({
            "schedule_date": r["schedule_date"],
            "saved_at": r["saved_at"],
            "total": st["total"],
            "active": st["active"],
            "morning": st["morning"],
            "afternoon": st["afternoon"]
        })

    mode = "admin" if session.get("is_admin") else "view"
    return render_template(
        "index.html",
        active_tab="attendance",
        history_records=records,
        schedule_date=current_date,
        current_date=current_date,
        history_dates=history_dates,
        app_info=app_info,
        is_history=False,
        mode=mode
    )


@app.route("/reports")
def reports():
    conn, _ = get_db()
    cur = conn.cursor()
    current_date, history_dates, app_info = get_common_context(cur)
    cur.execute("SELECT * FROM employees ORDER BY sort_order ASC, id ASC")
    employees = cur.fetchall()
    conn.close()

    full_time, morning_list, afternoon_list, off_list = [], [], [], []
    for emp in employees:
        m = (emp["morning_shift"] or "").strip()
        a = (emp["afternoon_shift"] or "").strip()
        ml, al = m.lower(), a.lower()

        if "full" in ml:
            full_time.append(emp)
        else:
            m_ok = bool(ml and ml != "-" and ml != "off")
            a_ok = bool(al and al != "-" and al != "off")
            if m_ok:
                morning_list.append(emp)
            if a_ok:
                afternoon_list.append(emp)
            if not m_ok and not a_ok:
                off_list.append(emp)

    mode = "admin" if session.get("is_admin") else "view"
    return render_template(
        "index.html",
        active_tab="reports",
        report_data={
            "full_time": full_time,
            "morning_list": morning_list,
            "afternoon_list": afternoon_list,
            "off_list": off_list
        },
        schedule_date=current_date,
        current_date=current_date,
        history_dates=history_dates,
        app_info=app_info,
        is_history=False,
        mode=mode
    )


@app.route("/settings", methods=["GET", "POST"])
def settings():
    if not session.get("is_admin"):
        return redirect(url_for("admin_login"))

    conn, is_pg = get_db()
    cur = conn.cursor()

    if request.method == "POST":
        for key in ("hospital_name", "hospital_address", "hospital_slogan"):
            val = request.form.get(key, "").strip()
            if val:
                cur.execute(
                    q("""INSERT INTO settings (key, value) VALUES (?, ?)
                         ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value""", is_pg),
                    (key, val)
                )
        new_pin = request.form.get("new_pin", "").strip()
        if new_pin:
            cur.execute(
                q("""INSERT INTO settings (key, value) VALUES ('admin_pin', ?)
                     ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value""", is_pg),
                (new_pin,)
            )
        conn.commit()
        flash("সেটিংস সফলভাবে আপডেট করা হয়েছে!", "success")
        conn.close()
        return redirect(url_for("settings"))

    current_date, history_dates, app_info = get_common_context(cur)
    conn.close()
    return render_template(
        "index.html",
        active_tab="settings",
        schedule_date=current_date,
        current_date=current_date,
        history_dates=history_dates,
        app_info=app_info,
        is_history=False,
        mode="admin"
    )


@app.route("/update_all", methods=["POST"])
def update_all():
    if not session.get("is_admin"):
        return redirect(url_for("admin_login"))

    conn, is_pg = get_db()
    cur = conn.cursor()
    schedule_date = request.form.get("schedule_date", "").strip()
    if schedule_date:
        cur.execute(
            q("""INSERT INTO settings (key, value) VALUES ('schedule_date', ?)
                 ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value""", is_pg),
            (schedule_date,)
        )
    else:
        cur.execute("SELECT value FROM settings WHERE key = 'schedule_date'")
        row = cur.fetchone()
        schedule_date = row["value"] if row else datetime.now().strftime("%d.%m.%Y")

    emp_ids = request.form.getlist("emp_id")
    for eid in emp_ids:
        morning = request.form.get(f"morning_{eid}", "").strip()
        afternoon = request.form.get(f"afternoon_{eid}", "").strip()
        remarks = request.form.get(f"remarks_{eid}", "").strip()
        cur.execute(
            q("UPDATE employees SET morning_shift = ?, afternoon_shift = ?, remarks = ? WHERE id = ?", is_pg),
            (morning, afternoon, remarks, int(eid))
        )

    cur.execute("SELECT sort_order, name, designation, morning_shift, afternoon_shift, remarks FROM employees ORDER BY sort_order ASC, id ASC")
    snapshot = [dict(r) for r in cur.fetchall()]
    saved_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur.execute(
        q("""INSERT INTO schedule_history (schedule_date, data_json, saved_at)
             VALUES (?, ?, ?)
             ON CONFLICT (schedule_date) DO UPDATE
             SET data_json = EXCLUDED.data_json, saved_at = EXCLUDED.saved_at""", is_pg),
        (schedule_date, json.dumps(snapshot, ensure_ascii=False), saved_at)
    )

    conn.commit()
    conn.close()
    flash(f"{schedule_date} তারিখের ডিউটি শিডিউল সফলভাবে সেভ ও আর্কাইভ করা হয়েছে!", "success")
    return redirect(url_for("index", mode="admin"))


@app.route("/add_employee", methods=["POST"])
def add_employee():
    if not session.get("is_admin"):
        return redirect(url_for("admin_login"))

    name = request.form.get("name", "").strip()
    designation = request.form.get("designation", "").strip()
    morning = request.form.get("morning_shift", "").strip()
    afternoon = request.form.get("afternoon_shift", "").strip()
    remarks = request.form.get("remarks", "").strip()
    position = request.form.get("position", "").strip()

    if not name or not designation:
        flash("নাম এবং পদবী (Designation) অবশ্যই দিতে হবে!", "error")
        return redirect(url_for("index", mode="admin"))

    conn, is_pg = get_db()
    cur = conn.cursor()
    cur.execute("SELECT COALESCE(MAX(sort_order), 0) AS max_ord FROM employees")
    max_ord = cur.fetchone()["max_ord"]

    if position.isdigit() and 1 <= int(position) <= max_ord + 1:
        target_pos = int(position)
        cur.execute(q("UPDATE employees SET sort_order = sort_order + 1 WHERE sort_order >= ?", is_pg), (target_pos,))
    else:
        target_pos = max_ord + 1

    cur.execute(
        q("""INSERT INTO employees (sort_order, name, designation, morning_shift, afternoon_shift, remarks)
             VALUES (?, ?, ?, ?, ?, ?)""", is_pg),
        (target_pos, name, designation, morning, afternoon, remarks)
    )
    conn.commit()
    resequence_orders(conn, is_pg)
    conn.close()
    flash(f"নতুন কর্মচারী '{name}' যুক্ত করা হয়েছে!", "success")
    return redirect(url_for("index", mode="admin"))


@app.route("/edit_employee/<int:emp_id>", methods=["POST"])
def edit_employee(emp_id):
    if not session.get("is_admin"):
        return redirect(url_for("admin_login"))

    name = request.form.get("name", "").strip()
    designation = request.form.get("designation", "").strip()
    morning = request.form.get("morning_shift", "").strip()
    afternoon = request.form.get("afternoon_shift", "").strip()
    remarks = request.form.get("remarks", "").strip()
    new_pos = request.form.get("position", "").strip()

    conn, is_pg = get_db()
    cur = conn.cursor()
    cur.execute(q("SELECT sort_order FROM employees WHERE id = ?", is_pg), (emp_id,))
    current = cur.fetchone()
    if current:
        old_pos = current["sort_order"]
        if new_pos.isdigit():
            target_pos = max(1, int(new_pos))
            if target_pos < old_pos:
                cur.execute(
                    q("UPDATE employees SET sort_order = sort_order + 1 WHERE sort_order >= ? AND sort_order < ?", is_pg),
                    (target_pos, old_pos)
                )
            elif target_pos > old_pos:
                cur.execute(
                    q("UPDATE employees SET sort_order = sort_order - 1 WHERE sort_order <= ? AND sort_order > ?", is_pg),
                    (target_pos, old_pos)
                )
        else:
            target_pos = old_pos

        cur.execute(
            q("""UPDATE employees
                 SET sort_order = ?, name = ?, designation = ?, morning_shift = ?, afternoon_shift = ?, remarks = ?
                 WHERE id = ?""", is_pg),
            (target_pos, name, designation, morning, afternoon, remarks, emp_id)
        )
        conn.commit()
        resequence_orders(conn, is_pg)
        flash(f"'{name}'-এর তথ্য আপডেট করা হয়েছে!", "success")
    conn.close()
    return redirect(url_for("index", mode="admin"))


@app.route("/delete_employee/<int:emp_id>", methods=["POST"])
def delete_employee(emp_id):
    if not session.get("is_admin"):
        return redirect(url_for("admin_login"))

    conn, is_pg = get_db()
    cur = conn.cursor()
    cur.execute(q("DELETE FROM employees WHERE id = ?", is_pg), (emp_id,))
    conn.commit()
    resequence_orders(conn, is_pg)
    conn.close()
    flash("কর্মচারীকে তালিকা থেকে ডিলিট করা হয়েছে!", "success")
    return redirect(url_for("index", mode="admin"))


@app.route("/move/<int:emp_id>/<direction>", methods=["POST"])
def move_employee(emp_id, direction):
    if not session.get("is_admin"):
        return redirect(url_for("admin_login"))

    conn, is_pg = get_db()
    cur = conn.cursor()
    cur.execute(q("SELECT id, sort_order FROM employees WHERE id = ?", is_pg), (emp_id,))
    curr = cur.fetchone()
    if curr:
        pos = curr["sort_order"]
        if direction == "up" and pos > 1:
            cur.execute(q("SELECT id FROM employees WHERE sort_order = ?", is_pg), (pos - 1,))
            other = cur.fetchone()
            if other:
                cur.execute(q("UPDATE employees SET sort_order = ? WHERE id = ?", is_pg), (pos, int(other["id"])))
                cur.execute(q("UPDATE employees SET sort_order = ? WHERE id = ?", is_pg), (pos - 1, emp_id))
        elif direction == "down":
            cur.execute(q("SELECT id FROM employees WHERE sort_order = ?", is_pg), (pos + 1,))
            other = cur.fetchone()
            if other:
                cur.execute(q("UPDATE employees SET sort_order = ? WHERE id = ?", is_pg), (pos, int(other["id"])))
                cur.execute(q("UPDATE employees SET sort_order = ? WHERE id = ?", is_pg), (pos + 1, emp_id))
        conn.commit()
    conn.close()
    return redirect(url_for("index", mode="admin"))


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)