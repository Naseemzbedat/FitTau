-- FITTAU post-load checks. A passing result has failures = 0 on every row.
USE fittau;
SET @validation_day = '2027-01-11';
SET @validation_utc = '2027-01-10 22:00:00';
WITH active_members AS (
    SELECT m.user_id
    FROM members AS m
    WHERE m.is_approved = 1 AND m.health_signed = 1
      AND EXISTS (
          SELECT 1 FROM membership_purchases AS p
          WHERE p.member_id = m.user_id AND p.purchased_at <= @validation_utc
            AND @validation_day BETWEEN p.start_date AND p.end_date
      )
),
daily_slots AS (
    SELECT day_of_week, SUM(kind = 'REGULAR') AS regular, SUM(kind = 'SPECIAL') AS special
    FROM fixed_slots GROUP BY day_of_week
),
intervals AS (
    SELECT member_id, start_date,
           LAG(end_date) OVER (PARTITION BY member_id ORDER BY start_date, purchase_id) AS previous_end
    FROM membership_purchases
),
workout_by_day AS (
    SELECT workout_date, w.slot_id
    FROM workouts AS w JOIN fixed_slots AS s ON s.slot_id = w.slot_id
    WHERE workout_date BETWEEN '2026-12-14' AND '2027-01-25'
),
expected_dates AS (
    SELECT DATE_ADD('2026-12-14', INTERVAL offset_num DAY) AS calendar_day
    FROM (
        SELECT a.i + 10 * b.i AS offset_num
        FROM (
            SELECT 0 i UNION ALL SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4
            UNION ALL SELECT 5 UNION ALL SELECT 6 UNION ALL SELECT 7 UNION ALL SELECT 8 UNION ALL SELECT 9
        ) AS a
        CROSS JOIN (SELECT 0 i UNION ALL SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4) AS b
    ) AS offsets WHERE offset_num <= 42
)
SELECT 'manager_minimum' AS check_name, IF(COUNT(*) >= 2, 0, 1) AS failures FROM managers
UNION ALL SELECT 'active_trainer_minimum', IF(COUNT(*) >= 5, 0, 1) FROM trainers WHERE removed_on IS NULL
UNION ALL SELECT 'approved_active_minimum', IF(COUNT(*) >= 50, 0, 1) FROM active_members
UNION ALL SELECT 'approved_inactive_minimum', IF(COUNT(*) >= 10, 0, 1)
    FROM members AS m LEFT JOIN active_members AS a ON a.user_id = m.user_id
    WHERE m.is_approved = 1 AND a.user_id IS NULL
UNION ALL SELECT 'special_type_minimum', IF(COUNT(*) >= 7, 0, 1) FROM special_workout_types
UNION ALL SELECT 'slot_day_counts', IF(COUNT(*) = 7, 0, 1) + COALESCE(SUM(
    regular <> CASE day_of_week WHEN 1 THEN 5 WHEN 2 THEN 2 WHEN 3 THEN 5 WHEN 4 THEN 2
            WHEN 5 THEN 5 WHEN 6 THEN 2 WHEN 7 THEN 1 END
    OR special <> IF(day_of_week IN (2,4), 2, 0)), 0) FROM daily_slots
UNION ALL SELECT 'missing_calendar_workouts', COUNT(*) FROM expected_dates AS d
    JOIN fixed_slots AS s ON s.day_of_week = DAYOFWEEK(d.calendar_day)
    LEFT JOIN workout_by_day AS w ON w.workout_date = d.calendar_day AND w.slot_id = s.slot_id
    WHERE w.slot_id IS NULL
UNION ALL SELECT 'wrong_slot_kind_day_capacity_or_trainer', COUNT(*) FROM workouts AS w
    JOIN fixed_slots AS s ON s.slot_id = w.slot_id
    JOIN trainers AS t ON t.trainer_id = w.trainer_id
    LEFT JOIN trainer_certifications AS c ON c.trainer_id = w.trainer_id AND c.special_type_id = w.special_type_id
    WHERE s.day_of_week <> DAYOFWEEK(w.workout_date)
       OR (t.removed_on IS NOT NULL AND w.workout_date >= t.removed_on)
       OR (s.kind = 'REGULAR' AND (w.special_type_id IS NOT NULL OR w.capacity <> 20))
       OR (s.kind = 'SPECIAL' AND (w.special_type_id IS NULL OR c.trainer_id IS NULL))
UNION ALL SELECT 'registration_outside_window_or_late_cancel', COUNT(*) FROM registrations AS r
    JOIN workouts AS w ON w.workout_id = r.workout_id JOIN fixed_slots AS s ON s.slot_id = w.slot_id
    WHERE r.registered_at >= TIMESTAMP(w.workout_date,s.start_time) - INTERVAL 2 HOUR
       OR r.registered_at < TIMESTAMP(w.workout_date,s.start_time) - INTERVAL 2 HOUR - INTERVAL 14 DAY
       OR r.cancelled_at >= TIMESTAMP(w.workout_date,s.start_time) - INTERVAL 2 HOUR
UNION ALL SELECT 'registration_category_conflict', COUNT(*) FROM registrations AS r
    JOIN workouts AS w ON w.workout_id = r.workout_id JOIN fixed_slots AS s ON s.slot_id = w.slot_id
    WHERE (s.kind = 'REGULAR' AND r.uses_free_entitlement IS NOT NULL)
       OR (s.kind = 'SPECIAL' AND r.uses_free_entitlement IS NULL)
UNION ALL SELECT 'overlapping_or_disconnected_seed_memberships', COUNT(*) FROM intervals
    WHERE previous_end IS NOT NULL AND start_date <> DATE_ADD(previous_end, INTERVAL 1 DAY)
UNION ALL SELECT 'no_paid_cancelled_registrations', IF(COUNT(*) > 0,0,1)
    FROM registrations WHERE uses_free_entitlement = 0 AND cancelled_at IS NOT NULL
UNION ALL SELECT 'no_held_workouts_without_registrations', IF(COUNT(*) > 0,0,1)
    FROM workouts AS w LEFT JOIN registrations AS r ON r.workout_id = w.workout_id
    WHERE w.workout_date < @validation_day AND r.registration_id IS NULL
UNION ALL SELECT 'no_paid_historical_prices_distinct_from_catalog', IF(COUNT(*) > 0,0,1)
    FROM registrations AS r JOIN workouts AS w ON w.workout_id = r.workout_id
    JOIN special_workout_types AS t ON t.special_type_id = w.special_type_id
    WHERE r.amount_paid <> t.current_price;

