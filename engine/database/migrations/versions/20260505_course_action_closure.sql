-- Course Open Platform W7-W18: action closure requests.

CREATE TABLE IF NOT EXISTS course_school_course_requests (
    request_id TEXT PRIMARY KEY,
    school_id TEXT NOT NULL DEFAULT '',
    course_id TEXT NOT NULL DEFAULT '',
    provider_id TEXT NOT NULL DEFAULT '',
    requested_by TEXT NOT NULL DEFAULT '',
    subject_type TEXT NOT NULL DEFAULT 'tenant',
    subject_id TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'submitted',
    reason TEXT NOT NULL DEFAULT '',
    review_notes TEXT NOT NULL DEFAULT '',
    reviewed_by TEXT NOT NULL DEFAULT '',
    entitlement_id TEXT NOT NULL DEFAULT '',
    submitted_at TEXT NOT NULL DEFAULT (NOW()::TEXT),
    updated_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);

CREATE INDEX IF NOT EXISTS idx_course_school_requests_school_status
    ON course_school_course_requests(school_id, status);
CREATE INDEX IF NOT EXISTS idx_course_school_requests_course
    ON course_school_course_requests(course_id, status);

CREATE TABLE IF NOT EXISTS course_support_requests (
    support_request_id TEXT PRIMARY KEY,
    requester_role TEXT NOT NULL DEFAULT '',
    requester_id TEXT NOT NULL DEFAULT '',
    related_type TEXT NOT NULL DEFAULT '',
    related_id TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'submitted',
    priority TEXT NOT NULL DEFAULT 'normal',
    assigned_to TEXT NOT NULL DEFAULT '',
    resolution_notes TEXT NOT NULL DEFAULT '',
    submitted_at TEXT NOT NULL DEFAULT (NOW()::TEXT),
    updated_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);

CREATE INDEX IF NOT EXISTS idx_course_support_requests_requester
    ON course_support_requests(requester_role, requester_id, status);
CREATE INDEX IF NOT EXISTS idx_course_support_requests_related
    ON course_support_requests(related_type, related_id);
