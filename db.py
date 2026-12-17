"""SQLite 연결·스키마. 요청마다 연결을 열고 닫습니다(WAL 모드로 동시 읽기 허용)."""
from __future__ import annotations

import sqlite3

from flask import Flask, g

import config

SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    receipt_no     TEXT    NOT NULL UNIQUE,
    kind           TEXT    NOT NULL CHECK (kind IN ('lost','found')),
    title          TEXT    NOT NULL,
    description    TEXT    NOT NULL DEFAULT '',
    category       TEXT    NOT NULL,
    colors         TEXT    NOT NULL DEFAULT '[]',     -- 사용자가 고른 색상 key 의 JSON 배열
    brand          TEXT    NOT NULL DEFAULT '',
    place_code     TEXT    NOT NULL,
    place_detail   TEXT    NOT NULL DEFAULT '',
    event_at       TEXT    NOT NULL,                  -- 분실(시작)/습득 일시, KST 'YYYY-MM-DDTHH:MM:SS'
    event_end_at   TEXT,                              -- 분실 시간대 끝(범위)
    storage_type   TEXT    NOT NULL DEFAULT '',       -- 습득물 보관 방식
    storage_detail TEXT    NOT NULL DEFAULT '',
    secret_note    TEXT    NOT NULL DEFAULT '',       -- 소유자 확인용 비공개 특징 (절대 공개 API 로 나가지 않음)
    contact_name   TEXT    NOT NULL DEFAULT '',       -- 개인정보 (작성자 본인에게만 노출)
    contact        TEXT    NOT NULL DEFAULT '',       -- 개인정보 (작성자 본인에게만 노출)
    image_file     TEXT,
    thumb_file     TEXT,
    text_features  TEXT    NOT NULL DEFAULT '{}',     -- 자연어 분석 결과(JSON)
    image_features TEXT    NOT NULL DEFAULT '{}',     -- 사진 분석 결과(JSON)
    search_text    TEXT    NOT NULL DEFAULT '',
    status         TEXT    NOT NULL DEFAULT 'open'
                   CHECK (status IN ('open','in_progress','returned','closed')),
    owner_hash     TEXT    NOT NULL,                  -- HMAC(client key) — 원본 키는 저장하지 않음
    code_hash      TEXT    NOT NULL,                  -- 확인코드 해시
    is_demo        INTEGER NOT NULL DEFAULT 0,
    created_at     TEXT    NOT NULL,
    updated_at     TEXT    NOT NULL,
    returned_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_items_kind_status ON items(kind, status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_items_owner ON items(owner_hash);

-- 접수번호+확인코드로 '내 신고'를 다른 기기에서 불러온 경우의 추가 접근 권한
CREATE TABLE IF NOT EXISTS item_access (
    item_id     INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    client_hash TEXT    NOT NULL,
    created_at  TEXT    NOT NULL,
    PRIMARY KEY (item_id, client_hash)
);
CREATE INDEX IF NOT EXISTS idx_access_client ON item_access(client_hash);

-- 상태 변경 이력(타임라인)
CREATE TABLE IF NOT EXISTS item_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id    INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    kind       TEXT    NOT NULL,
    message    TEXT    NOT NULL,
    created_at TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_item ON item_events(item_id, id);

-- ── AI 매칭 에이전트 (2단계) ──────────────────────────────────
-- 항목별 '자연어 구조화' 결과(10개 필드 JSON). 같은 글을 매번 다시 분석하지 않도록 저장
CREATE TABLE IF NOT EXISTS item_ai (
    item_id    INTEGER PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    engine     TEXT NOT NULL,
    mode       TEXT NOT NULL,
    structured TEXT NOT NULL,
    created_at TEXT NOT NULL
);
-- 에이전트 실행 기록(무엇이 언제 어떤 방식으로 실행됐는지)
CREATE TABLE IF NOT EXISTS agent_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    trigger     TEXT NOT NULL,           -- lost_created | found_created | manual | backfill
    item_id     INTEGER REFERENCES items(id) ON DELETE SET NULL,
    mode        TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'queued',   -- queued | running | done | error
    compared    INTEGER NOT NULL DEFAULT 0,
    recommended INTEGER NOT NULL DEFAULT 0,
    excluded    INTEGER NOT NULL DEFAULT 0,
    info        TEXT NOT NULL DEFAULT '{}',        -- 파이프라인 단계별 사용 엔진·대체(fallback) 기록(JSON)
    error       TEXT,
    started_at  TEXT,
    finished_at TEXT,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_runs_item ON agent_runs(item_id, id DESC);
-- 분실 신고 ↔ 습득물 비교 결과(분실 신고 작성자에게만 공개)
CREATE TABLE IF NOT EXISTS matches (
    lost_id    INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    found_id   INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    score      REAL    NOT NULL,
    coverage   REAL    NOT NULL,
    excluded   INTEGER NOT NULL DEFAULT 0,
    detail     TEXT    NOT NULL,            -- matching.compare() 결과 JSON
    seen       INTEGER NOT NULL DEFAULT 0,  -- 분실 신고자가 결과 화면을 본 적이 있는지
    run_id     INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (lost_id, found_id)
);
CREATE INDEX IF NOT EXISTS idx_matches_found ON matches(found_id);
"""


def connect(path=None) -> sqlite3.Connection:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path or config.DB_PATH), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA busy_timeout = 8000")
    return conn


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = connect()
    return g.db


def close_db(_exc=None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_db() -> None:
    conn = connect()
    try:
        conn.executescript(SCHEMA)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()
    finally:
        conn.close()


def init_app(app: Flask) -> None:
    app.teardown_appcontext(close_db)
    init_db()
