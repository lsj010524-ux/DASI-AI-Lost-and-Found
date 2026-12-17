"""다시찾음(DASI) 설정.

- 비밀값(SECRET_KEY, 향후 LLM API 키)은 환경변수 또는 서버 로컬 파일에서만 읽습니다.
- 이 모듈의 값 중 '공개 가능한 것'만 templates/meta 를 통해 브라우저로 전달됩니다.
"""
from __future__ import annotations

import os
import secrets
from datetime import timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DASI_DATA_DIR", BASE_DIR / "data")).resolve()
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "dasi.db"

# 한국은 DST가 없으므로 고정 오프셋(+09:00)이 정확합니다.
KST = timezone(timedelta(hours=9), "KST")

# ── 업로드 제한 ─────────────────────────────────────────────
MAX_UPLOAD_BYTES = int(os.environ.get("DASI_MAX_UPLOAD_MB", "8")) * 1024 * 1024
MAX_IMAGE_SIDE = 1280     # 저장 시 긴 변 최대 px
THUMB_SIDE = 480          # 목록용 썸네일 긴 변 px

# ── 입력 제한 ───────────────────────────────────────────────
MAX_COLORS = 3
LOST_WINDOW_DAYS = 90     # 분실 일자 허용 범위(오늘 기준 과거)
FOUND_WINDOW_DAYS = 180   # 습득 일시 허용 범위

# ── 기능 플래그 ─────────────────────────────────────────────
# 구현되지 않은 기능은 반드시 False 로 두세요. UI 는 이 값을 보고 '개발 중' 을 표시합니다.
FEATURES = {
    "text_analysis": True,      # 로컬 규칙·사전 기반 자연어 분석 (LLM 아님)
    "image_analysis": True,     # 로컬 색상 추출 (비전 모델 아님)
    "semantic_search": True,    # 유의어·색상 근접 확장 검색
    "status_management": True,  # 작성자 본인의 상태 변경(반환 완료/취소)
    "matching": True,           # AI 자동 매칭·후보 3개 추천  (구현됨: services/matching.py, agent.py)
    "explanation": True,        # 매칭 근거·차이점 설명        (구현됨)
    "verify_questions": True,   # 추가 확인 질문 생성          (구현됨, 비공개 확인용 특징은 쓰지 않음)
    "admin": False,             # 관리자 페이지                (2단계)
    "llm": False,               # 정적 값은 쓰지 않음 → 실제 연결 여부는 /api/ai/status 가 환경을 보고 알려줌
}


def load_secret_key() -> bytes:
    """환경변수 DASI_SECRET_KEY 가 없으면 data/.secret_key 에 한 번만 생성해 보관합니다."""
    env = os.environ.get("DASI_SECRET_KEY")
    if env:
        return env.encode("utf-8")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / ".secret_key"
    if path.exists():
        return path.read_text().strip().encode("utf-8")
    key = secrets.token_hex(32)
    path.write_text(key)
    try:
        os.chmod(path, 0o600)
    except OSError:  # Windows 등
        pass
    return key.encode("utf-8")
