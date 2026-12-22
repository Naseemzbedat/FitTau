-- FITTAU | MySQL Workbench import / schema installation
-- Requires MySQL 8.0.16+ for enforced CHECK constraints. Intended engine: InnoDB.
-- Import in Workbench: File > Import > Reverse Engineer MySQL Create Script.
-- No DROP statements, seed data, or reporting queries. Run against a new schema.
-- Application transactions enforce cross-table rules and active-registration quotas.

CREATE SCHEMA IF NOT EXISTS `fittau`
  DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
USE `fittau`;

CREATE TABLE `users` (
  `user_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `email` VARCHAR(254) COLLATE utf8mb4_bin NOT NULL,
  `password_hash` VARCHAR(255) NOT NULL,
  `national_id` VARCHAR(20) NOT NULL,
  `full_name` VARCHAR(160) NOT NULL,
  `phone` VARCHAR(32) NOT NULL,
  `birth_date` DATE NOT NULL,
  PRIMARY KEY (`user_id`),
  UNIQUE KEY `uq_users_email` (`email`)
) ENGINE=InnoDB;

CREATE TABLE `members` (
  `user_id` BIGINT UNSIGNED NOT NULL,
  `city` VARCHAR(100) NOT NULL,
  `street` VARCHAR(160) NOT NULL,
  `house_number` VARCHAR(20) NOT NULL,
  `registered_on` DATE NOT NULL,
  `is_approved` TINYINT UNSIGNED NOT NULL DEFAULT 0,
  `health_signed` TINYINT UNSIGNED NOT NULL DEFAULT 0,
  PRIMARY KEY (`user_id`),
  CONSTRAINT `fk_members_user_id` FOREIGN KEY (`user_id`)
    REFERENCES `users` (`user_id`),
  CONSTRAINT `members_approved_flag` CHECK (is_approved IN (0, 1)),
  CONSTRAINT `members_health_flag` CHECK (health_signed IN (0, 1))
) ENGINE=InnoDB;

CREATE TABLE `managers` (
  `user_id` BIGINT UNSIGNED NOT NULL,
  PRIMARY KEY (`user_id`),
  CONSTRAINT `fk_managers_user_id` FOREIGN KEY (`user_id`)
    REFERENCES `users` (`user_id`)
) ENGINE=InnoDB;

CREATE TABLE `trainers` (
  `trainer_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `national_id` VARCHAR(20) NOT NULL,
  `full_name` VARCHAR(160) NOT NULL,
  `phone` VARCHAR(32) NOT NULL,
  `birth_date` DATE NOT NULL,
  `removed_on` DATE NULL DEFAULT NULL,
  PRIMARY KEY (`trainer_id`)
) ENGINE=InnoDB;

CREATE TABLE `special_workout_types` (
  `special_type_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `type_name` VARCHAR(120) NOT NULL,
  `difficulty` TINYINT UNSIGNED NOT NULL,
  `max_participants` TINYINT UNSIGNED NOT NULL,
  `current_price` DECIMAL(10,2) NOT NULL,
  PRIMARY KEY (`special_type_id`),
  CONSTRAINT `special_types_difficulty_range` CHECK (difficulty BETWEEN 1 AND 5),
  CONSTRAINT `special_types_capacity_range` CHECK (max_participants BETWEEN 1 AND 20),
  CONSTRAINT `special_types_price_nonnegative` CHECK (current_price >= 0)
) ENGINE=InnoDB;

CREATE TABLE `trainer_certifications` (
  `trainer_id` BIGINT UNSIGNED NOT NULL,
  `special_type_id` BIGINT UNSIGNED NOT NULL,
  PRIMARY KEY (`trainer_id`, `special_type_id`),
  KEY `idx_certifications_type` (`special_type_id`),
  CONSTRAINT `fk_trainer_certifications_trainer_id` FOREIGN KEY (`trainer_id`)
    REFERENCES `trainers` (`trainer_id`),
  CONSTRAINT `fk_trainer_certifications_special_type_id` FOREIGN KEY (`special_type_id`)
    REFERENCES `special_workout_types` (`special_type_id`)
) ENGINE=InnoDB;

CREATE TABLE `fixed_slots` (
  `slot_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `kind` VARCHAR(7) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  `day_of_week` TINYINT UNSIGNED NOT NULL,
  `start_time` TIME NOT NULL,
  PRIMARY KEY (`slot_id`),
  UNIQUE KEY `uq_fixed_slots_kind_day_of_week_start_time` (`kind`, `day_of_week`, `start_time`),
  CONSTRAINT `fixed_slots_kind_domain` CHECK (kind IN ('REGULAR', 'SPECIAL')),
  CONSTRAINT `fixed_slots_day_range` CHECK (day_of_week BETWEEN 1 AND 7),
  CONSTRAINT `fixed_slots_clock_range` CHECK (start_time BETWEEN '00:00:00' AND '23:59:59')
) ENGINE=InnoDB;

CREATE TABLE `workouts` (
  `workout_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `slot_id` BIGINT UNSIGNED NOT NULL,
  `workout_date` DATE NOT NULL,
  `trainer_id` BIGINT UNSIGNED NOT NULL,
  `last_assigned_by_manager_id` BIGINT UNSIGNED NOT NULL,
  `special_type_id` BIGINT UNSIGNED NULL DEFAULT NULL,
  `capacity` TINYINT UNSIGNED NOT NULL,
  PRIMARY KEY (`workout_id`),
  UNIQUE KEY `uq_workouts_slot_id_workout_date` (`slot_id`, `workout_date`),
  KEY `idx_workouts_date` (`workout_date`),
  KEY `idx_workouts_trainer_date` (`trainer_id`, `workout_date`),
  KEY `idx_workouts_manager` (`last_assigned_by_manager_id`),
  KEY `idx_workouts_special_type` (`special_type_id`),
  CONSTRAINT `fk_workouts_slot_id` FOREIGN KEY (`slot_id`)
    REFERENCES `fixed_slots` (`slot_id`),
  CONSTRAINT `fk_workouts_trainer_id` FOREIGN KEY (`trainer_id`)
    REFERENCES `trainers` (`trainer_id`),
  CONSTRAINT `fk_workouts_last_assigned_by_manager_id` FOREIGN KEY (`last_assigned_by_manager_id`)
    REFERENCES `managers` (`user_id`),
  CONSTRAINT `fk_workouts_special_type_id` FOREIGN KEY (`special_type_id`)
    REFERENCES `special_workout_types` (`special_type_id`),
  CONSTRAINT `workouts_capacity_range` CHECK (capacity BETWEEN 1 AND 20)
) ENGINE=InnoDB COMMENT='Capacity is fixed per occurrence. Validate slot kind, date and trainer eligibility in the service.';

CREATE TABLE `membership_plans` (
  `plan_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `plan_name` VARCHAR(12) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  `duration_months` TINYINT UNSIGNED NOT NULL,
  `current_price` DECIMAL(10,2) NOT NULL,
  PRIMARY KEY (`plan_id`),
  UNIQUE KEY `uq_membership_plans_plan_name` (`plan_name`),
  CONSTRAINT `membership_plans_code_and_duration` CHECK ((plan_name = 'MONTHLY' AND duration_months = 1) OR (plan_name = 'ANNUAL' AND duration_months = 12)),
  CONSTRAINT `membership_plans_price_nonnegative` CHECK (current_price >= 0)
) ENGINE=InnoDB;

CREATE TABLE `membership_purchases` (
  `purchase_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `member_id` BIGINT UNSIGNED NOT NULL,
  `plan_id` BIGINT UNSIGNED NOT NULL,
  `purchased_at` DATETIME(6) NOT NULL,
  `amount_paid` DECIMAL(10,2) NOT NULL,
  `start_date` DATE NOT NULL,
  `end_date` DATE NOT NULL,
  PRIMARY KEY (`purchase_id`),
  KEY `idx_purchases_member_coverage` (`member_id`, `end_date`, `start_date`),
  KEY `idx_purchases_plan` (`plan_id`),
  CONSTRAINT `fk_membership_purchases_member_id` FOREIGN KEY (`member_id`)
    REFERENCES `members` (`user_id`),
  CONSTRAINT `fk_membership_purchases_plan_id` FOREIGN KEY (`plan_id`)
    REFERENCES `membership_plans` (`plan_id`),
  CONSTRAINT `membership_purchases_amount_nonnegative` CHECK (amount_paid >= 0),
  CONSTRAINT `membership_purchases_valid_interval` CHECK (end_date >= start_date)
) ENGINE=InnoDB COMMENT='Each completed purchase records the historical charge and date coverage.';

CREATE TABLE `registrations` (
  `registration_id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `member_id` BIGINT UNSIGNED NOT NULL,
  `workout_id` BIGINT UNSIGNED NOT NULL,
  `registered_at` DATETIME(6) NOT NULL,
  `cancelled_at` DATETIME(6) NULL DEFAULT NULL,
  `uses_free_entitlement` TINYINT UNSIGNED NULL DEFAULT NULL,
  `amount_paid` DECIMAL(10,2) NULL DEFAULT NULL,
  PRIMARY KEY (`registration_id`),
  UNIQUE KEY `uq_registrations_member_id_workout_id` (`member_id`, `workout_id`),
  KEY `idx_registrations_workout_status` (`workout_id`, `cancelled_at`),
  CONSTRAINT `fk_registrations_member_id` FOREIGN KEY (`member_id`)
    REFERENCES `members` (`user_id`),
  CONSTRAINT `fk_registrations_workout_id` FOREIGN KEY (`workout_id`)
    REFERENCES `workouts` (`workout_id`),
  CONSTRAINT `registrations_cancel_not_earlier` CHECK (cancelled_at IS NULL OR cancelled_at >= registered_at),
  CONSTRAINT `registrations_billing_state` CHECK ((uses_free_entitlement IS NULL AND amount_paid IS NULL)
    OR (uses_free_entitlement IS NOT NULL AND (
      (uses_free_entitlement = 1 AND amount_paid IS NULL)
      OR (uses_free_entitlement = 0 AND amount_paid IS NOT NULL AND amount_paid >= 0)
    )))
) ENGINE=InnoDB COMMENT='Keep canceled registrations and their original charges.';
