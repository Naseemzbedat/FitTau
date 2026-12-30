"""Flask routes, form checks and access control for FITTAU."""
from datetime import date, timedelta
import os
import re
import secrets

from flask import Flask, abort, flash, redirect, render_template, request, session
import mysql.connector
from werkzeug.security import check_password_hash, generate_password_hash

import db
import studio
from db import execute, insert, query, query_one

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.getenv("SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=2),
    MAX_CONTENT_LENGTH=65536,
    DB_CONFIG=dict(host=os.getenv("DB_HOST", "127.0.0.1"),
                   port=int(os.getenv("DB_PORT", "3306")),
                   user=os.getenv("DB_USER"), password=os.getenv("DB_PASSWORD"),
                   database=os.getenv("DB_NAME", "fittau_submission")),
)
# Windows also supports a local MySQL named pipe.
if os.getenv("DB_PIPE"):
    app.config["DB_CONFIG"].update(host=".", unix_socket=os.environ["DB_PIPE"],
                                 use_pure=False, ssl_disabled=True)
app.teardown_appcontext(db.close_db)


def field(name, limit):
    value = request.form.get(name, "").strip()
    if not value or len(value) > limit or not value.isprintable():
        abort(400, "יש למלא את כל השדות לפי ההנחיות.")
    return value


def number(name, maximum=18446744073709551615):
    value = field(name, 20)
    if not value.isascii() or not value.isdigit() or not 1 <= int(value) <= maximum:
        abort(400, "המספר מחוץ לטווח המותר.")
    return int(value)


def price():
    value = field("price", 11)
    if not re.fullmatch(r"[0-9]{1,8}(\.[0-9]{1,2})?", value):
        abort(400, "המחיר חייב להיות חיובי או אפס, עד שתי ספרות אחרי הנקודה.")
    return value


def form_date(name):
    try:
        value = date.fromisoformat(field(name, 10))
    except ValueError:
        abort(400, "תאריך לא תקין.")
    if value.year < 1000 or value.isoformat() != request.form[name]:
        abort(400, "תאריך לא תקין.")
    return value


def person():
    name = field("full_name", 160)
    identity = field("national_id", 20)
    phone = field("phone", 32)
    birth = form_date("birth_date")
    if birth >= studio.now().date() or not re.fullmatch("[0-9]{9}", identity):
        abort(400, "נדרשים תאריך לידה בעבר ותעודת זהות בת תשע ספרות.")
    if not re.fullmatch(r"\+?[0-9]{7,15}", re.sub(r"[\s()-]", "", phone)):
        abort(400, "יש להזין מספר טלפון תקין.")
    return name, identity, phone, birth


def saved(message, location):
    db.get_db().commit()
    flash(message)
    return redirect(location)


@app.before_request
def check_request():
    if not request.endpoint or request.endpoint == "static":
        return
    if request.method == "POST":
        if not session.get("csrf") or request.form.get("csrf") != session["csrf"]:
            abort(400, "תוקף הטופס פג. יש לרענן את הדף.")
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(24)
    if request.endpoint in ("login", "register", "home"):
        return
    if "uid" not in session:
        return redirect("/login")
    account = query_one("""SELECT m.user_id AS member, a.user_id AS manager
                           FROM users u LEFT JOIN members m ON m.user_id=u.user_id
                           LEFT JOIN managers a ON a.user_id=u.user_id WHERE u.user_id=%s""",
                        (session["uid"],))
    role = session["role"]
    if not account or not account[role] or (account["member"] and account["manager"]):
        session.clear()
        return redirect("/login")
    if request.endpoint != "logout" and not request.path.startswith("/" + role):
        abort(403)


@app.after_request
def no_cache(response):
    response.headers["Cache-Control"] = "no-store"
    return response


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(413)
@app.errorhandler(500)
def problem(error):
    messages = {403: "אין לך הרשאה לעמוד הזה.", 404: "העמוד לא נמצא.",
                405: "פעולה לא נתמכת.", 413: "הטופס גדול מדי.", 500: "אירעה תקלה בשרת."}
    message = messages.get(error.code, error.description)
    if error.code == 403 and error.description != type(error).description:
        message = error.description
    return render_template("error.html", message=message), error.code


@app.errorhandler(mysql.connector.Error)
def database_error(error):
    app.logger.error("MySQL error %s at %s", error.errno, request.endpoint)
    if error.errno == 1062:
        return render_template("error.html", message="הרשומה כבר קיימת במערכת."), 409
    return render_template("error.html", message="לא ניתן להשלים את הפעולה מול מסד הנתונים. נסו שוב."), 503


@app.route("/")
def home():
    return redirect("/" + session.get("role", "login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if "uid" in session:
        return redirect("/")
    if request.method == "POST":
        user = query_one("""SELECT u.user_id, u.full_name, u.password_hash,
                                   m.user_id AS member, a.user_id AS manager
                            FROM users u LEFT JOIN members m ON u.user_id=m.user_id
                            LEFT JOIN managers a ON u.user_id=a.user_id WHERE u.email=%s""",
                         (field("email", 254).lower(),))
        if (user and bool(user["member"]) != bool(user["manager"])
                and check_password_hash(user["password_hash"], request.form.get("password", ""))):
            session.clear()
            session.permanent = True
            session.update(uid=user["user_id"], name=user["full_name"],
                           role="manager" if user["manager"] else "member")
            return redirect("/")
        flash("כתובת הדוא״ל או הסיסמה שגויה.", "error")
    return render_template("login.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if "uid" in session:
        return redirect("/")
    if request.method == "POST":
        email = field("email", 254).lower()
        password = request.form.get("password", "")
        if not re.fullmatch(r"[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+", email) or len(email) > 254:
            abort(400, "כתובת דוא״ל לא תקינה.")
        if not 8 <= len(password) <= 128 or not password.strip():
            abort(400, "אורך הסיסמה צריך להיות בין 8 ל־128 תווים.")
        if query_one("SELECT user_id FROM users WHERE email=%s", (email,)):
            abort(400, "כתובת הדוא״ל כבר רשומה.")
        profile = person()
        address = field("city", 100), field("street", 160), field("house_number", 20)
        uid = insert("""INSERT INTO users (email,password_hash,full_name,national_id,phone,birth_date)
                        VALUES (%s,%s,%s,%s,%s,%s)""",
                     (email, generate_password_hash(password), *profile))
        execute("""INSERT INTO members (user_id,city,street,house_number,registered_on,health_signed)
                   VALUES (%s,%s,%s,%s,%s,%s)""",
                (uid, *address, studio.now().date(), request.form.get("health") == "yes"))
        return saved("נרשמת בהצלחה. החשבון ממתין לאישור מנהל.", "/login")
    return render_template("register.html")


@app.post("/logout")
def logout():
    session.clear()
    return redirect("/login")


@app.route("/member")
def member():
    uid = session["uid"]
    info = studio.member_info(uid)
    purchases = query("""SELECT p.*, l.plan_name FROM membership_purchases p
                         JOIN membership_plans l ON p.plan_id=l.plan_id
                         WHERE p.member_id=%s ORDER BY p.start_date DESC""", (uid,))
    return render_template("member.html", info=info, purchases=purchases,
                           plans=query("SELECT * FROM membership_plans ORDER BY duration_months"))


@app.post("/member/health")
def health():
    if request.form.get("health") != "yes":
        abort(400, "יש לאשר את החתימה.")
    execute("UPDATE members SET health_signed=1 WHERE user_id=%s", (session["uid"],))
    return saved("הצהרת הבריאות עודכנה.", "/member")


@app.post("/member/purchase")
def purchase():
    studio.purchase(session["uid"], number("plan"), price())
    return saved("הרכישה נשמרה.", "/member")


@app.route("/member/schedule")
def schedule():
    uid = session["uid"]
    studio.require_active(uid)
    return render_template("schedule.html", workouts=studio.schedule(uid))


@app.route("/member/bookings")
def bookings():
    uid = session["uid"]
    studio.require_active(uid)
    return render_template("bookings.html", workouts=studio.schedule(uid, history=True),
                           now=studio.now(), utc_now=studio.utc(studio.now()))


@app.post("/member/book")
def book():
    wid = number("workout")
    # A payment button from another tab cannot accept a newer quote.
    confirmed = None
    if request.form.get("confirm") == "yes" and session.get("quote_token"):
        if request.form.get("quote_token") == session["quote_token"]:
            confirmed = session.pop("quote", None)
            session.pop("quote_token")
    quote = studio.book(session["uid"], wid, confirmed)
    if quote:
        session["quote_token"] = secrets.token_hex(16)
        session["quote"] = quote
        return render_template("payment.html", quote=quote)
    return saved("נרשמת לאימון.", "/member/bookings")


@app.post("/member/cancel")
def cancel():
    studio.cancel(session["uid"], number("workout"))
    return saved("ההרשמה בוטלה.", "/member/bookings")


@app.route("/manager")
def manager():
    return render_template("manager.html", members=studio.members(),
                           plans=query("SELECT * FROM membership_plans ORDER BY duration_months"))


@app.post("/manager/approve")
def approve():
    if not execute("UPDATE members SET is_approved=1 WHERE user_id=%s AND is_approved=0",
                   (number("member"),)):
        abort(400, "לא נמצא חשבון הממתין לאישור.")
    return saved("החשבון אושר.", "/manager")


@app.post("/manager/price")
def plan_price():
    plan = number("plan")
    if not query_one("SELECT plan_id FROM membership_plans WHERE plan_id=%s", (plan,)):
        abort(400, "מסלול לא קיים.")
    execute("UPDATE membership_plans SET current_price=%s WHERE plan_id=%s", (price(), plan))
    return saved("מחיר המנוי עודכן.", "/manager")


@app.route("/manager/team")
def team():
    return render_template("team.html", trainers=query("SELECT * FROM trainers ORDER BY removed_on, full_name"),
                           types=studio.types(), certs=query("SELECT * FROM trainer_certifications"))


@app.post("/manager/trainer")
def trainer():
    action = field("action", 10)
    if action == "add":
        execute("INSERT INTO trainers (full_name,national_id,phone,birth_date) VALUES (%s,%s,%s,%s)",
                person())
    elif action == "remove":
        if not execute("UPDATE trainers SET removed_on=%s WHERE trainer_id=%s AND removed_on IS NULL",
                       (studio.now().date(), number("trainer"))):
            abort(400, "המאמן אינו פעיל.")
    elif action in ("certify", "revoke"):
        studio.certification(number("trainer"), number("special"), action)
    else:
        abort(400, "פעולה לא תקינה.")
    return saved("פרטי הצוות עודכנו.", "/manager/team")


@app.post("/manager/type")
def special_type():
    values = field("name", 120), number("difficulty", 5), number("capacity", 20), price()
    if "special" in request.form:
        sid = number("special")
        studio.special_type(sid)
        execute("""UPDATE special_workout_types SET type_name=%s,difficulty=%s,
                   max_participants=%s,current_price=%s WHERE special_type_id=%s""", (*values, sid))
    else:
        execute("""INSERT INTO special_workout_types (type_name,difficulty,max_participants,current_price)
                   VALUES (%s,%s,%s,%s)""", values)
    return saved("סוג האימון נשמר.", "/manager/team")


@app.route("/manager/schedule")
def manager_schedule():
    return render_template("schedule.html", workouts=studio.schedule(), now=studio.now(),
                           slots=query("SELECT * FROM fixed_slots ORDER BY day_of_week,start_time"),
                           trainers=query("SELECT * FROM trainers WHERE removed_on IS NULL ORDER BY full_name"),
                           types=studio.types())


@app.post("/manager/schedule")
def assign():
    trainer_id = number("trainer")
    special = number("special") if request.form.get("special") else None
    if "workout" in request.form:
        studio.assign(session["uid"], trainer_id, special, workout=number("workout"))
    else:
        studio.assign(session["uid"], trainer_id, special, slot=number("slot"),
                      day=form_date("day"))
    return saved("השיבוץ נשמר.", "/manager/schedule")


@app.route("/manager/reports")
def reports():
    return render_template("reports.html", **studio.reports())


if __name__ == "__main__":
    app.run(host="127.0.0.1", debug=False)
