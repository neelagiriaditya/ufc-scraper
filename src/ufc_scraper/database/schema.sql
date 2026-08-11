-- =============================================================================
-- UFC SCRAPER — DATABASE SCHEMA
-- =============================================================================
-- Plain SQL, kept separate from Python so it's easy to read, diff, and
-- open directly in any SQLite viewer without touching a single .py file.
-- Loaded and run once at startup by database/connection.py.
-- =============================================================================
-- -----------------------------------------------------------------------------
-- fighter: one row per fighter, their bio + career stats
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS "fighter" (
    "fighter_id" VARCHAR NOT NULL,
    "fighter_name" VARCHAR NOT NULL,
    "fighter_nick_name" VARCHAR,
    "height" VARCHAR,
    "weight_lbs" INTEGER,
    "reach_inches" INTEGER,
    "stance" VARCHAR,
    "dob" DATE,
    "slpm" REAL,
    "str_acc" INTEGER,
    "sapm" REAL,
    "str_def" INTEGER,
    "td_avg" REAL,
    "td_acc" INTEGER,
    "td_def" INTEGER,
    "sub_avg" REAL,
    PRIMARY KEY ("fighter_id")
);
CREATE INDEX IF NOT EXISTS "fighter_index_id" ON "fighter" ("fighter_id");
-- -----------------------------------------------------------------------------
-- event: one row per UFC event (a fight night)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS "event" (
    "event_id" VARCHAR NOT NULL,
    "event_name" VARCHAR NOT NULL,
    "date" DATE,
    "location" VARCHAR,
    PRIMARY KEY ("event_id")
);
CREATE INDEX IF NOT EXISTS "event_index_id" ON "event" ("event_id");
-- -----------------------------------------------------------------------------
-- fight: one row per fight, belongs to one event, has two fighters
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS "fight" (
    "event_id" VARCHAR NOT NULL,
    "fight_id" VARCHAR NOT NULL,
    "weight_class" VARCHAR,
    "title_fight" BOOLEAN NOT NULL DEFAULT false,
    "r_id" VARCHAR NOT NULL,
    "b_id" VARCHAR NOT NULL,
    "winner_id" VARCHAR,
    "result_status" VARCHAR NOT NULL DEFAULT 'unknown',
    -- 'win' | 'draw' | 'no_contest' | 'unknown'
    "method" VARCHAR,
    "round" INTEGER,
    "time" TIME,
    "time_format" VARCHAR,
    "referee" VARCHAR,
    "details" VARCHAR,
    PRIMARY KEY ("fight_id"),
    FOREIGN KEY ("event_id") REFERENCES "event"("event_id") ON UPDATE NO ACTION ON DELETE NO ACTION,
    FOREIGN KEY ("r_id") REFERENCES "fighter"("fighter_id") ON UPDATE NO ACTION ON DELETE NO ACTION,
    FOREIGN KEY ("b_id") REFERENCES "fighter"("fighter_id") ON UPDATE NO ACTION ON DELETE NO ACTION,
    FOREIGN KEY ("winner_id") REFERENCES "fighter"("fighter_id") ON UPDATE NO ACTION ON DELETE NO ACTION
);
CREATE INDEX IF NOT EXISTS "fight_index_event" ON "fight" ("event_id");
-- -----------------------------------------------------------------------------
-- round: one row per round fought within a fight
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS "round" (
    "fight_id" VARCHAR NOT NULL,
    "round_no" INTEGER NOT NULL,
    "r_id" VARCHAR NOT NULL,
    "b_id" VARCHAR NOT NULL,
    "r_kd" INTEGER,
    "b_kd" INTEGER,
    "r_sig_landed" INTEGER,
    "r_sig_atmp" INTEGER,
    "b_sig_landed" INTEGER,
    "b_sig_atmp" INTEGER,
    "r_total_str_landed" INTEGER,
    "r_total_str_atmp" INTEGER,
    "b_total_str_landed" INTEGER,
    "b_total_str_atmp" INTEGER,
    "r_td_success" INTEGER,
    "r_td_atmp" INTEGER,
    "b_td_success" INTEGER,
    "b_td_atmp" INTEGER,
    "r_sub_att" INTEGER,
    "b_sub_att" INTEGER,
    "r_rev" INTEGER,
    "b_rev" INTEGER,
    "r_ctrl" TIME,
    "b_ctrl" TIME,
    "r_sig_str_landed_head" INTEGER,
    "r_sig_str_atmp_head" INTEGER,
    "b_sig_str_landed_head" INTEGER,
    "b_sig_str_atmp_head" INTEGER,
    "r_sig_str_landed_body" INTEGER,
    "r_sig_str_atmp_body" INTEGER,
    "b_sig_str_landed_body" INTEGER,
    "b_sig_str_atmp_body" INTEGER,
    "r_sig_str_landed_leg" INTEGER,
    "r_sig_str_atmp_leg" INTEGER,
    "b_sig_str_landed_leg" INTEGER,
    "b_sig_str_atmp_leg" INTEGER,
    "r_sig_str_landed_distance" INTEGER,
    "r_sig_str_atmp_distance" INTEGER,
    "b_sig_str_landed_distance" INTEGER,
    "b_sig_str_atmp_distance" INTEGER,
    "r_sig_str_landed_clinch" INTEGER,
    "r_sig_str_atmp_clinch" INTEGER,
    "b_sig_str_landed_clinch" INTEGER,
    "b_sig_str_atmp_clinch" INTEGER,
    "r_sig_str_landed_ground" INTEGER,
    "r_sig_str_atmp_ground" INTEGER,
    "b_sig_str_landed_ground" INTEGER,
    "b_sig_str_atmp_ground" INTEGER,
    PRIMARY KEY ("fight_id", "round_no"),
    FOREIGN KEY ("fight_id") REFERENCES "fight"("fight_id") ON UPDATE NO ACTION ON DELETE NO ACTION,
    FOREIGN KEY ("r_id") REFERENCES "fighter"("fighter_id") ON UPDATE NO ACTION ON DELETE NO ACTION,
    FOREIGN KEY ("b_id") REFERENCES "fighter"("fighter_id") ON UPDATE NO ACTION ON DELETE NO ACTION
);
-- -----------------------------------------------------------------------------
-- fighter_bonus: "Fight of the Night" etc. — zero or more per fight
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS "fighter_bonus" (
    "fight_id" VARCHAR NOT NULL,
    "bonus_type" VARCHAR NOT NULL,
    PRIMARY KEY ("fight_id", "bonus_type"),
    FOREIGN KEY ("fight_id") REFERENCES "fight"("fight_id") ON UPDATE NO ACTION ON DELETE NO ACTION
);
-- -----------------------------------------------------------------------------
-- scrape_error: any problem hit while scraping -- a page that failed to
-- load, a fight page missing its round tables, a fighter profile that
-- didn't match the expected layout, etc.
--
-- Nothing about a failure is ever silently dropped anymore: every error
-- gets one row here (what kind of page, which ID, which URL, what went
-- wrong), so a later run can query this table and specifically retry
-- only the things that had trouble -- instead of re-scraping everything
-- from scratch, or quietly losing that data forever.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS "scrape_error" (
    "error_id" INTEGER PRIMARY KEY AUTOINCREMENT,
    "entity_type" VARCHAR NOT NULL,
    -- 'event' | 'fighter' | 'fight'
    "entity_id" VARCHAR,
    -- the event_id / fighter_id / fight_id involved, if known
    "context" VARCHAR,
    -- the full failed job, as JSON -- enough to re-queue and retry it exactly
    "url" VARCHAR,
    -- the page being loaded when this happened
    "error_name" VARCHAR NOT NULL,
    -- short label, e.g. "MissingRoundTables", "PageTimeout"
    "description" VARCHAR,
    -- full error message / detail, for debugging
    "occurred_at" DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "resolved" BOOLEAN NOT NULL DEFAULT false -- set true once successfully re-scraped
);
CREATE INDEX IF NOT EXISTS "scrape_error_index_entity" ON "scrape_error" ("entity_type", "entity_id");
CREATE INDEX IF NOT EXISTS "scrape_error_index_resolved" ON "scrape_error" ("resolved");