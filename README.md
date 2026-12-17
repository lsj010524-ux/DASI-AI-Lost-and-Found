# 다시찾음 DASI

캠퍼스에서 같은 물건을 서로 다른 이름으로 신고해도 비슷한 후보를 찾도록 돕는 웹 서비스입니다. 공모전용 Flask 시연 버전입니다. 가상 정보만 입력하세요.

## 로그인 없는 체험

‘물건을 잃어버렸어요’ → ‘예시로 채우기’ → ‘다음’으로 특징과 위치 확인 → 예시 연락처와 동의 내용 확인 → 신고 → ‘AI 매칭 결과 보기’ → ‘습득물 상세 보기’. 가상 데이터 기준으로 아이보리색 에어팟과 흰색 무선이어폰 충전 케이스를 비교합니다.

## 소스 구성

서버 진입점은 run.py, 웹 라우트는 app.py입니다. 하위 폴더 전체(services, static, templates, tools, seed, eval, tests)는 [dasi-source.tar.gz](dasi-source.tar.gz)에 포함됩니다. Docker 빌드에서는 자동으로 풀립니다. [화면과 검증 결과](PRD.pdf)를 확인할 수 있습니다.

## 실행

Python 3.12 가상환경에서 아래 명령을 순서대로 실행하세요. 인터넷 연결이 필요합니다.

```sh
python -m tarfile -e dasi-source.tar.gz .
python -m pip install -r requirements-local.txt
python tools/fetch_model.py
python run.py
```

http://127.0.0.1:3000 에서 확인하세요. 모델은 sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 ONNX 양자화 버전입니다. 모델이 없으면 규칙 기반으로 전환됩니다. /api/ai/status 에서 상태를 확인하세요.

## 배포

1. 새 GitHub Public 저장소에 이 폴더의 내용물을 올립니다. 저장소 첫 화면에 render.yaml, Dockerfile, run.py가 있어야 합니다.
2. Render 대시보드에서 New → Blueprint로 저장소를 연결합니다. 서비스 이름을 고유하게 조정하고 요금과 실행 설정을 확인한 뒤 배포합니다.
3. 생성된 서비스 URL을 시크릿 창에서 열고 위 신고 절차를 테스트합니다. /healthz는 서버 응답만 검사하므로 매칭 화면에 로컬 AI 모드가 표시되는지 별도로 확인합니다.
4. 무료 인스턴스의 로컬 데이터는 재시작 및 절전 시 초기화될 수 있습니다. 지속 보관이 필요하면 영구 디스크를 연결하고 DASI_DATA_DIR을 마운트 경로로 설정하세요. 추가 요금과 메모리 한도를 확인하세요.

## 구조 및 검증

브라우저에서 Flask·Waitress로 요청을 보내며 SQLite가 신고와 매칭 내역을 저장합니다. 사진은 Pillow·NumPy로 색상을 추출합니다. services/agent.py가 품목 규칙과 의미 임베딩 비교를 조율합니다. 새 습득물은 기존 신고와 다시 비교합니다.

합성 최종 평가에서 정답이 있는 35건 중 33건이 1순위에 적중했습니다. 정답이 없는 25건 중 22건에서 추천을 보류했습니다. 사례별 후보는 3~5개로 실제 운영 성능과 차이가 있을 수 있습니다. 결과는 eval/results/metrics_final.csv, 화면과 요구사항은 PRD.pdf를 참조하세요.

이 빌드에는 Node 관리자 API, 지도, 비전 모델을 통한 물건 분류와 소유권 인증이 포함되어 있지 않습니다. 추천은 반환 판단을 돕는 참고자료입니다. 실운영 전 개인정보 처리 및 접근 제어 검토가 필요합니다.
