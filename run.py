"""서버 실행 진입점 (waitress: Windows·macOS·Linux 모두 동작하는 순수 파이썬 WSGI 서버).

  python run.py
환경변수
  DASI_HOST (기본 0.0.0.0)   DASI_PORT / PORT (기본 3000)   DASI_DATA_DIR (DB·업로드 폴더)
  DASI_SEED=0 이면 시연용 샘플 데이터를 넣지 않습니다.   DASI_SECRET_KEY (미설정 시 data/.secret_key 자동 생성)
"""
import os

from waitress import serve

from app import create_app
from services import embedder

if __name__ == "__main__":
    host = os.environ.get("DASI_HOST", "0.0.0.0")
    port = int(os.environ.get("PORT") or os.environ.get("DASI_PORT") or 3000)
    application = create_app()
    if os.environ.get("DASI_WARMUP", "1") == "1":
        embedder.warmup()                       # 로컬 AI 모델을 미리 불러와 첫 요청 지연을 없앤다(실패해도 규칙 기반으로 동작)
    print(f"[DASI] 다시찾음 서버 시작 → http://{'localhost' if host == '0.0.0.0' else host}:{port}", flush=True)
    serve(application, host=host, port=port, threads=8, ident="dasi")
