"""Business rules. Dates and slot times are local, event timestamps are UTC."""
from datetime import datetime, timedelta, timezone
from reports import REPORTS

from flask import abort

from db import execute, query, query_one


def now():
    return datetime.now()


def utc(local):
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def members(uid=None):
    current = now()
    return query("""SELECT u.user_id,u.email,u.full_name,u.national_id,u.phone,u.birth_date,
                           m.city,m.street,m.house_number,m.registered_on,m.health_signed,m.is_approved,
                           (SELECT MAX(end_date) FROM membership_purchases WHERE member_id=u.user_id) AS last_end,
                           m.is_approved AND m.health_signed AND EXISTS (
                               SELECT 1 FROM membership_purchases p WHERE p.member_id=m.user_id
                               AND %s BETWEEN p.start_date AND p.end_date AND purchased_at<=%s
                           ) AS active
                    FROM members m JOIN users u ON u.user_id=m.user_id
                    WHERE %s IS NULL OR m.user_id=%s
                    ORDER BY m.is_approved, u.full_name""", (current.date(), utc(current), uid, uid))


def member_info(uid):
    rows = members(uid)
    if not rows:
        abort(403)
    return rows[0]


def lock_member(uid):
    # Serialize operations on one person's purchases, weekly quota and monthly credits.
    if not query_one("SELECT user_id FROM members WHERE user_id=%s FOR UPDATE", (uid,)):
        abort(403)


def require_active(uid):
    if not member_info(uid)["active"]:
        abort(403, "נדרש מנוי בתוקף.")


def purchase(uid, plan_id, shown_price):
    lock_member(uid)
    info = member_info(uid)
    if not info["is_approved"]:
        abort(403)
    plan = query_one("SELECT * FROM membership_plans WHERE plan_id=%s FOR UPDATE", (plan_id,))
    if not plan or str(plan["current_price"]) != shown_price:
        abort(400, "יש לבדוק את המחיר העדכני ולאשר מחדש.")
    start = now().date()
    if info["last_end"] and info["last_end"] >= start:
        if info["last_end"].year >= 9998:
            abort(400, "חריגה מטווח התאריכים.")
        start = info["last_end"] + timedelta(days=1)
    execute("""INSERT INTO membership_purchases
               (member_id,plan_id,purchased_at,amount_paid,start_date,end_date)
               VALUES (%s,%s,%s,%s,%s,DATE_ADD(%s, INTERVAL %s MONTH) - INTERVAL 1 DAY)""",
            (uid, plan_id, utc(now()), plan["current_price"], start, start, plan["duration_months"]))


def schedule(uid=None, history=False):
    # One query serves the manager calendar, the open window and personal history.
    current = now()
    return query("""SELECT w.*, s.kind, TIMESTAMP(w.workout_date,s.start_time) AS starts,
                           TIMESTAMP(w.workout_date,s.start_time)+INTERVAL 60 MINUTE AS ends,
                           t.full_name, t.removed_on, x.type_name,x.difficulty,x.current_price,
                           r.registration_id,r.registered_at,r.cancelled_at,r.amount_paid,r.uses_free_entitlement,
                           w.capacity-(SELECT COUNT(*) FROM registrations b
                                       WHERE b.workout_id=w.workout_id AND b.cancelled_at IS NULL) AS seats
                    FROM workouts w JOIN fixed_slots s ON s.slot_id=w.slot_id
                    JOIN trainers t ON t.trainer_id=w.trainer_id
                    LEFT JOIN special_workout_types x ON x.special_type_id=w.special_type_id
                    LEFT JOIN registrations r ON r.workout_id=w.workout_id AND r.member_id=%s
                    WHERE %s IS NULL OR (%s AND r.registration_id IS NOT NULL)
                       OR (NOT %s AND TIMESTAMP(w.workout_date,s.start_time)>%s
                           AND TIMESTAMP(w.workout_date,s.start_time)<=%s)
                    ORDER BY TIMESTAMP(w.workout_date,s.start_time)""",
                 (uid, uid, history, history, current, current + timedelta(days=14)))


def future_workout(wid):
    workout = query_one("""SELECT w.*,TIMESTAMP(w.workout_date,s.start_time) AS starts,s.kind
                           FROM workouts w JOIN fixed_slots s ON w.slot_id=s.slot_id
                           WHERE w.workout_id=%s FOR UPDATE""", (wid,))
    if not workout or workout["starts"] <= now():
        abort(400, "יש לבחור אימון עתידי.")
    return workout


def seats_taken(wid):
    return query_one("""SELECT COUNT(*) AS total FROM registrations
                        WHERE workout_id=%s AND cancelled_at IS NULL""", (wid,))["total"]


def check_week(uid, day):
    sunday = day - timedelta(days=(day.weekday() + 1) % 7)
    row = query_one("""SELECT COUNT(*) AS total FROM registrations r
                       JOIN workouts w ON w.workout_id=r.workout_id
                       JOIN fixed_slots s ON s.slot_id=w.slot_id
                       WHERE r.member_id=%s AND r.cancelled_at IS NULL AND s.kind='REGULAR'
                       AND w.workout_date BETWEEN %s AND %s""", (uid, sunday, sunday + timedelta(days=6)))
    if row["total"] >= 3:
        abort(400, "כבר נרשמת לשלושה אימונים רגילים בשבוע זה.")


def free_special(uid, day):
    row = query_one("""SELECT COUNT(*) AS total FROM registrations r
                       JOIN workouts w ON w.workout_id=r.workout_id
                       WHERE r.member_id=%s AND r.cancelled_at IS NULL AND r.uses_free_entitlement=1
                       AND YEAR(w.workout_date)=%s AND MONTH(w.workout_date)=%s""",
                    (uid, day.year, day.month))
    return row["total"] < 2


def book(uid, wid, confirmed_quote):
    lock_member(uid)
    workout = future_workout(wid)  # One booking at a time for the last place.
    require_active(uid)
    if workout["starts"] > now() + timedelta(days=14):
        abort(400, "ההרשמה נפתחת 14 ימים לפני האימון.")
    if query_one("SELECT 1 FROM registrations WHERE member_id=%s AND workout_id=%s", (uid, wid)):
        abort(400, "כבר נרשמת לאימון זה. אין אפשרות להירשם שוב אחרי ביטול.")
    if seats_taken(wid) >= workout["capacity"]:
        abort(400, "לא נותרו מקומות באימון.")
    free = paid = None
    if workout["kind"] == "REGULAR":
        check_week(uid, workout["workout_date"])
    else:
        special = special_type(workout["special_type_id"])
        free = free_special(uid, workout["workout_date"])
        if not free:
            paid = special["current_price"]
            quote = dict(workout=wid, special=special["special_type_id"], name=special["type_name"],
                         price=str(paid), starts=workout["starts"].strftime("%d/%m/%Y %H:%M"))
            if confirmed_quote != quote:
                return quote
    if workout["starts"] <= now():
        abort(400, "האימון כבר התחיל.")
    execute("""INSERT INTO registrations
               (member_id,workout_id,registered_at,uses_free_entitlement,amount_paid)
               VALUES (%s,%s,%s,%s,%s)""", (uid, wid, utc(now()), free, paid))


def cancel(uid, wid):
    lock_member(uid)
    future_workout(wid)
    require_active(uid)
    stamp = utc(now())
    if not execute("""UPDATE registrations SET cancelled_at=%s
                      WHERE member_id=%s AND workout_id=%s AND cancelled_at IS NULL
                      AND registered_at<=%s""", (stamp, uid, wid, stamp)):
        abort(400, "אין הרשמה פעילה שניתן לבטל במועד זה.")


def types():
    return query("SELECT * FROM special_workout_types ORDER BY type_name")


def special_type(sid):
    row = query_one("SELECT * FROM special_workout_types WHERE special_type_id=%s FOR UPDATE", (sid,))
    if not row:
        abort(400, "יש לבחור סוג אימון מיוחד קיים.")
    return row


def trainer_record(tid):
    row = query_one("SELECT * FROM trainers WHERE trainer_id=%s FOR UPDATE", (tid,))
    if not row:
        abort(400, "מאמן לא קיים.")
    return row


def certification(tid, sid, action):
    trainer = trainer_record(tid)
    special_type(sid)
    if action == "certify":
        if trainer["removed_on"]:
            abort(400, "המאמן הוסר.")
        execute("INSERT INTO trainer_certifications (trainer_id,special_type_id) VALUES (%s,%s)",
                (tid, sid))
    else:
        if query_one("""SELECT w.workout_id FROM workouts w JOIN fixed_slots s ON w.slot_id=s.slot_id
                        WHERE w.trainer_id=%s AND w.special_type_id=%s
                        AND TIMESTAMP(w.workout_date,s.start_time)>%s LIMIT 1""", (tid, sid, now())):
            abort(400, "יש להחליף את המאמן בשיבוצים העתידיים לפני הסרת ההסמכה.")
        if not execute("DELETE FROM trainer_certifications WHERE trainer_id=%s AND special_type_id=%s",
                       (tid, sid)):
            abort(400, "ההסמכה אינה קיימת.")


def assign(manager, tid, sid, workout=None, slot=None, day=None):
    trainer = trainer_record(tid)
    if trainer["removed_on"]:
        abort(400, "יש לבחור מאמן פעיל.")
    if workout:
        old = future_workout(workout)
        kind = old["kind"]
        if sid != old["special_type_id"] and seats_taken(workout):
            abort(400, "לא ניתן לשנות סוג אימון כשיש הרשמות פעילות.")
    else:
        fixed = query_one("SELECT * FROM fixed_slots WHERE slot_id=%s FOR UPDATE", (slot,))
        if not fixed or fixed["day_of_week"] != (day.weekday() + 1) % 7 + 1:
            abort(400, "יום האימון אינו מתאים למועד הקבוע.")
        start = datetime.combine(day, datetime.min.time()) + fixed["start_time"]
        if start <= now() or day.year == 9999:
            abort(400, "יש לבחור מועד עתידי בטווח הנתמך.")
        kind = fixed["kind"]
    capacity = 20
    if kind == "SPECIAL":
        capacity = special_type(sid)["max_participants"]
        if not query_one("""SELECT 1 FROM trainer_certifications
                            WHERE trainer_id=%s AND special_type_id=%s""", (tid, sid)):
            abort(400, "המאמן אינו מוסמך לסוג האימון שנבחר.")
    elif sid is not None:
        abort(400, "במועד רגיל אין לבחור סוג מיוחד.")
    if workout:
        if sid == old["special_type_id"]:
            capacity = old["capacity"]
            if tid == old["trainer_id"]:
                abort(400, "לא נבחר שינוי בשיבוץ.")
        execute("""UPDATE workouts SET trainer_id=%s,special_type_id=%s,capacity=%s,
                   last_assigned_by_manager_id=%s WHERE workout_id=%s""",
                (tid, sid, capacity, manager, workout))
    else:
        execute("""INSERT INTO workouts
                   (slot_id,workout_date,trainer_id,last_assigned_by_manager_id,special_type_id,capacity)
                   VALUES (%s,%s,%s,%s,%s,%s)""", (slot, day, tid, manager, sid, capacity))


def reports():
    current = now()
    cutoff = utc(current)
    people = query_one("""SELECT totals.*, approved-active AS inactive FROM (SELECT SUM(is_approved=0) AS pending, SUM(is_approved=1) AS approved,
                          SUM(is_approved AND health_signed AND EXISTS (
                              SELECT 1 FROM membership_purchases p WHERE p.member_id=m.user_id
                              AND %s BETWEEN start_date AND end_date AND purchased_at<=%s)) AS active
                          FROM members m) AS totals""", (current.date(), cutoff))
    income = query_one("""SELECT totals.*, bookings-cancelled AS open_bookings FROM (SELECT COUNT(*) AS bookings, COUNT(CASE WHEN cancelled_at<=%s THEN 1 END) AS cancelled,
                          COALESCE(SUM(amount_paid),0) AS extra,
                          (SELECT COALESCE(SUM(amount_paid),0) FROM membership_purchases
                           WHERE purchased_at<=%s) AS plans
                          FROM registrations WHERE registered_at<=%s) AS totals""", (cutoff, cutoff, cutoff))
    execute("SET @as_of_local=%s, @as_of_utc=%s, @workout_minutes=60", (current, cutoff))
    tables = [query(sql) for sql in REPORTS]
    return dict(people=people, income=income, tables=tables, current=current)
