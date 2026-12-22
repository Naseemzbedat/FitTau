-- FITTAU Part A, five independent report queries. No VIEW usage.
-- Dates in workouts and hours in fixed_slots are local. Registration timestamps are UTC.
-- To reproduce a different snapshot, set BOTH cutoff variables in the same session.
USE fittau;
SET @as_of_local = COALESCE(@as_of_local, CAST('2027-01-11 00:00:00' AS DATETIME));
SET @as_of_utc = COALESCE(@as_of_utc, CAST('2027-01-10 22:00:00' AS DATETIME));
SET @workout_minutes = COALESCE(@workout_minutes, 60);

-- REPORT 1 | Occupancy by fixed slot
WITH held_slot_workouts AS (
    SELECT w.workout_id, w.slot_id
    FROM workouts AS w
    JOIN fixed_slots AS s ON s.slot_id = w.slot_id
    WHERE TIMESTAMP(w.workout_date, s.start_time)
          + INTERVAL @workout_minutes MINUTE <= @as_of_local
),
per_workout AS (
    SELECT w.slot_id, w.workout_id, COUNT(r.registration_id) AS active_count
    FROM held_slot_workouts AS w
    LEFT JOIN registrations AS r ON r.workout_id = w.workout_id
        AND r.registered_at <= @as_of_utc
        AND (r.cancelled_at IS NULL OR r.cancelled_at > @as_of_utc)
    GROUP BY w.slot_id, w.workout_id
)
SELECT s.day_of_week, s.start_time, s.kind,
       COUNT(p.workout_id) AS held_workouts,
       CAST(AVG(p.active_count) AS DECIMAL(7,2)) AS avg_active_registrations
FROM fixed_slots AS s
LEFT JOIN per_workout AS p ON p.slot_id = s.slot_id
GROUP BY s.slot_id, s.day_of_week, s.start_time, s.kind
ORDER BY AVG(p.active_count) DESC, s.day_of_week, s.start_time, s.kind;

-- REPORT 2 | Member preferences by age band
WITH age_bands AS (
    SELECT 1 AS band_order, '25 and under' AS age_band, 0 AS min_age, 25 AS max_age
    UNION ALL SELECT 2, '26-35', 26, 35
    UNION ALL SELECT 3, '36-45', 36, 45
    UNION ALL SELECT 4, '46-55', 46, 55
    UNION ALL SELECT 5, '56 and above', 56, NULL
),
held_active AS (
    SELECT r.registration_id, r.member_id, s.kind, s.start_time, r.amount_paid,
           TIMESTAMPDIFF(YEAR, u.birth_date, w.workout_date) AS age_at_workout
    FROM registrations AS r
    JOIN users AS u ON u.user_id = r.member_id
    JOIN workouts AS w ON w.workout_id = r.workout_id
    JOIN fixed_slots AS s ON s.slot_id = w.slot_id
    WHERE TIMESTAMP(w.workout_date, s.start_time)
          + INTERVAL @workout_minutes MINUTE <= @as_of_local
      AND r.registered_at <= @as_of_utc
      AND (r.cancelled_at IS NULL OR r.cancelled_at > @as_of_utc)
)
SELECT a.age_band,
       COUNT(DISTINCT h.member_id) AS distinct_members,
       COUNT(h.registration_id) AS total_registrations,
       SUM(CASE WHEN h.kind = 'SPECIAL' THEN 1 ELSE 0 END) AS special_registrations,
       SUM(CASE WHEN h.start_time < '12:00:00' THEN 1 ELSE 0 END) AS morning,
       SUM(CASE WHEN h.start_time >= '12:00:00' AND h.start_time < '17:00:00'
                THEN 1 ELSE 0 END) AS midday,
       SUM(CASE WHEN h.start_time >= '17:00:00' THEN 1 ELSE 0 END) AS evening,
       COALESCE(SUM(h.amount_paid), 0.00) AS extra_payments
FROM age_bands AS a
LEFT JOIN held_active AS h ON h.age_at_workout >= a.min_age
                          AND (a.max_age IS NULL OR h.age_at_workout <= a.max_age)
GROUP BY a.band_order, a.age_band
ORDER BY a.band_order;

-- REPORT 3 | Trainer activity
WITH held_counts AS (
    SELECT w.workout_id, w.trainer_id, s.kind, COUNT(r.registration_id) AS active_count
    FROM workouts AS w
    JOIN fixed_slots AS s ON s.slot_id = w.slot_id
    LEFT JOIN registrations AS r ON r.workout_id = w.workout_id
        AND r.registered_at <= @as_of_utc
        AND (r.cancelled_at IS NULL OR r.cancelled_at > @as_of_utc)
    WHERE TIMESTAMP(w.workout_date, s.start_time)
          + INTERVAL @workout_minutes MINUTE <= @as_of_local
    GROUP BY w.workout_id, w.trainer_id, s.kind
)
SELECT t.trainer_id, t.full_name AS trainer_name,
       SUM(CASE WHEN h.kind = 'REGULAR' THEN 1 ELSE 0 END) AS regular_workouts,
       SUM(CASE WHEN h.kind = 'REGULAR' THEN h.active_count ELSE 0 END) AS regular_active_regs,
       SUM(CASE WHEN h.kind = 'SPECIAL' THEN 1 ELSE 0 END) AS special_workouts,
       SUM(CASE WHEN h.kind = 'SPECIAL' THEN h.active_count ELSE 0 END) AS special_active_regs,
       COUNT(*) AS total_workouts
FROM held_counts AS h
JOIN trainers AS t ON t.trainer_id = h.trainer_id
GROUP BY t.trainer_id, t.full_name
ORDER BY total_workouts DESC, t.trainer_id;

-- REPORT 4 | Special-workout entitlements by member and workout month
-- Working interpretation AM-06: include future workouts already booked as of cutoff.
SELECT r.member_id, u.full_name AS member_name,
       DATE_FORMAT(w.workout_date, '%Y-%m') AS workout_month,
       SUM(CASE WHEN r.cancelled_at IS NULL OR r.cancelled_at > @as_of_utc
                THEN 1 ELSE 0 END) AS active_special_registrations,
       SUM(CASE WHEN r.uses_free_entitlement = 1
                 AND (r.cancelled_at IS NULL OR r.cancelled_at > @as_of_utc)
                THEN 1 ELSE 0 END) AS active_free_registrations,
       SUM(CASE WHEN r.uses_free_entitlement = 0 THEN 1 ELSE 0 END) AS paid_registrations_incl_cancelled,
       COALESCE(SUM(r.amount_paid), 0.00) AS extra_payments_incl_cancelled
FROM registrations AS r
JOIN users AS u ON u.user_id = r.member_id
JOIN workouts AS w ON w.workout_id = r.workout_id
JOIN fixed_slots AS s ON s.slot_id = w.slot_id
WHERE s.kind = 'SPECIAL'
  AND r.registered_at <= @as_of_utc
GROUP BY r.member_id, u.full_name, DATE_FORMAT(w.workout_date, '%Y-%m')
ORDER BY r.member_id, workout_month;

-- REPORT 5 | Daily summary for workouts already held
SELECT w.workout_date, COUNT(DISTINCT w.workout_id) AS held_workouts,
       SUM(CASE WHEN r.registration_id IS NOT NULL
                 AND (r.cancelled_at IS NULL OR r.cancelled_at > @as_of_utc)
                THEN 1 ELSE 0 END) AS active_registrations,
       SUM(CASE WHEN r.cancelled_at <= @as_of_utc THEN 1 ELSE 0 END) AS cancelled_registrations,
       COALESCE(SUM(r.amount_paid), 0.00) AS extra_payments_incl_cancelled
FROM workouts AS w
JOIN fixed_slots AS s ON s.slot_id = w.slot_id
LEFT JOIN registrations AS r ON r.workout_id = w.workout_id
    AND r.registered_at <= @as_of_utc
WHERE TIMESTAMP(w.workout_date, s.start_time)
      + INTERVAL @workout_minutes MINUTE <= @as_of_local
GROUP BY w.workout_date
ORDER BY w.workout_date;

