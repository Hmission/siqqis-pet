-- Course Open Platform Phase 14: runtime launch payload signature metadata.

ALTER TABLE course_launch_events
    ADD COLUMN IF NOT EXISTS launch_payload_hash TEXT NOT NULL DEFAULT '';

ALTER TABLE course_launch_events
    ADD COLUMN IF NOT EXISTS signature_status TEXT NOT NULL DEFAULT '';
