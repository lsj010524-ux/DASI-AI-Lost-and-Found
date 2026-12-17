"""다시찾음(DASI) — Flask 앱: 페이지 라우트 + JSON API.

실행:  python run.py        (개발: DASI_DEV=1 python run.py)
"""
from __future__ import annotations

import json
import os
from datetime import timedelta
from pathlib import Path

from flask import Flask, abort, jsonify, render_template, request, send_from_directory
from markupsafe import Markup

import config
import db as database
from services import agent, image_ai, repo, structure, text_ai, uploads
from services.meta import CATEGORY_BY_KEY, STATUS_LABELS, public_meta
from services.security import RateLimiter, Security
from services.validation import validate_item_form


class ApiError(Exception):
    def __init__(self, status: int, message: str, errors: dict | None = None):
        super().__init__(message)
        self.status, self.message, self.errors = status, message, errors or {}


def create_app() -> Flask:
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = config.MAX_UPLOAD_BYTES + 1024 * 1024   # 멀티파트 오버헤드 여유
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 3600
    app.json.ensure_ascii = False
    app.json.sort_keys = False
    if os.environ.get("DASI_DEV") == "1":              # 개발 중에는 템플릿을 바로 반영
        app.config["TEMPLATES_AUTO_RELOAD"] = True
        app.jinja_env.auto_reload = True

    sec = Security(config.load_secret_key())
    limiter = RateLimiter()
    config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    database.init_app(app)
    app.extensions["dasi_security"] = sec
    app.extensions["dasi_limiter"] = limiter

    from services.seed import seed_if_empty
    if os.environ.get("DASI_SEED", "1") != "0":
        seed_if_empty(sec)

    # ── 공통 헬퍼 ───────────────────────────────────────────
    def db():
        return database.get_db()

    def client_hash(required: bool = False) -> str | None:
        h = sec.client_hash(request.headers.get("X-Client-Key"))
        if required and not h:
            raise ApiError(401, "브라우저 식별 정보를 만들지 못했어요. 페이지를 새로고침한 뒤 다시 시도해 주세요.")
        return h

    def throttle(bucket: str, limit: int, window: float, message: str = "요청이 너무 많아요. 잠시 후 다시 시도해 주세요."):
        who = client_hash() or request.remote_addr or "anon"
        if not limiter.allow(f"{bucket}:{who}", limit, window):
            raise ApiError(429, message)

    def url_root() -> str:
        """현재 주소에서 사이트 루트까지의 상대 경로('' 또는 '../'…).
        프록시·하위 경로(예: /preview/3000/) 배포에서도 링크가 깨지지 않도록 모든 URL을 상대 경로로 만든다."""
        try:
            return "../" * max(request.path.count("/") - 1, 0)
        except RuntimeError:        # 요청 밖(테스트 등)
            return ""

    def asset(path: str) -> str:
        f = Path(app.static_folder) / path
        v = int(f.stat().st_mtime) if f.exists() else 0
        return f"{url_root()}static/{path}?v={v}"

    def icon(name: str, cls: str = "") -> Markup:
        return Markup('<svg class="icon {cls}" aria-hidden="true" focusable="false"><use href="{href}#{name}"/></svg>').format(
            cls=cls, href=asset("img/icons.svg"), name=name)

    app.jinja_env.globals.update(asset=asset, icon=icon)

    @app.context_processor
    def inject_globals():
        return {
            "R": url_root(), "HOME": url_root() or "./",
            "M": public_meta(),
            "meta_json": json.dumps(public_meta(), ensure_ascii=False).replace("</", "<\\/"),
            "features": config.FEATURES,
            "engine": text_ai.ENGINE,
            "ai": agent.mode_info(),
        }

    # ── 보안 헤더 ───────────────────────────────────────────
    @app.after_request
    def secure(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=()")
        resp.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
            "connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'")
        if request.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    # ── 오류 처리 ───────────────────────────────────────────
    @app.errorhandler(ApiError)
    def handle_api_error(e: ApiError):
        return jsonify(ok=False, message=e.message, errors=e.errors), e.status

    @app.errorhandler(404)
    def not_found(_e):
        if request.path.startswith("/api/"):
            return jsonify(ok=False, message="찾을 수 없어요."), 404
        return render_template("error.html", code=404, title="페이지를 찾을 수 없어요",
                               message="주소가 바뀌었거나 삭제된 페이지예요."), 404

    @app.errorhandler(413)
    def too_large(_e):
        mb = config.MAX_UPLOAD_BYTES // 1024 // 1024
        return jsonify(ok=False, message=f"사진 용량이 너무 커요. {mb}MB 이하로 올려 주세요.", errors={"photo": "용량 초과"}), 413

    @app.errorhandler(405)
    def not_allowed(_e):
        return jsonify(ok=False, message="허용되지 않는 요청이에요."), 405

    @app.errorhandler(500)
    def server_error(_e):
        if request.path.startswith("/api/"):
            return jsonify(ok=False, message="서버에 문제가 생겼어요. 잠시 후 다시 시도해 주세요."), 500
        return render_template("error.html", code=500, title="일시적인 오류예요",
                               message="잠시 후 다시 시도해 주세요."), 500

    # ═══════════════════════ 페이지 ═══════════════════════
    @app.get("/")
    def page_home():
        return render_template("home.html", nav="home")

    def form_dates() -> dict:
        n = repo.now_kst()
        return dict(today=n.strftime("%Y-%m-%d"), now_local=n.strftime("%Y-%m-%dT%H:%M"),
                    min_lost=(n - timedelta(days=config.LOST_WINDOW_DAYS)).strftime("%Y-%m-%d"),
                    min_found=(n - timedelta(days=config.FOUND_WINDOW_DAYS)).strftime("%Y-%m-%dT00:00"))

    @app.get("/lost/new")
    def page_lost_new():
        return render_template("report_form.html", nav="lost", kind="lost", **form_dates())

    @app.get("/found/new")
    def page_found_new():
        return render_template("report_form.html", nav="found_new", kind="found", **form_dates())

    @app.get("/found")
    def page_found_list():
        return render_template("found_list.html", nav="found")

    @app.get("/items/<int:item_id>")
    def page_item(item_id: int):
        return render_template("item_detail.html", nav="", item_id=item_id)

    @app.get("/my")
    def page_my():
        return render_template("my.html", nav="my")

    @app.get("/match")
    def page_match():
        return render_template("match.html", nav="match")

    @app.get("/admin")
    def page_admin():
        return render_template("coming_soon.html", nav="admin", page="admin")

    @app.get("/healthz")
    def healthz():
        db().execute("SELECT 1")
        return jsonify(ok=True, engine=text_ai.ENGINE)

    # ═══════════════════════ 사진 파일 ═══════════════════════
    @app.get("/media/<name>")
    def media(name: str):
        if not uploads.MEDIA_NAME_RE.match(name):
            abort(404)
        row = db().execute("SELECT category FROM items WHERE image_file=? OR thumb_file=?", (name, name)).fetchone()
        if not row:
            abort(404)
        if CATEGORY_BY_KEY.get(row["category"], {}).get("sensitive"):
            if not sec.verify_media(name, request.args.get("exp"), request.args.get("sig")):
                abort(404)          # 서명이 없거나 만료되면 존재 자체를 숨김
            resp = send_from_directory(config.UPLOAD_DIR, name, max_age=0)
            resp.headers["Cache-Control"] = "private, no-store"
            return resp
        resp = send_from_directory(config.UPLOAD_DIR, name, max_age=7 * 86400)
        resp.headers["Cache-Control"] = "public, max-age=604800, immutable"
        return resp

    # ═══════════════════════ API ═══════════════════════
    @app.get("/api/stats")
    def api_stats():
        return jsonify(ok=True, stats=repo.stats(db()))

    @app.get("/api/items")
    def api_list_items():
        if request.args.get("kind", "found") != "found":
            raise ApiError(403, "분실 신고는 작성자 본인만 볼 수 있어요.")

        def num(name: str, default: int) -> int:
            try:
                return int(request.args.get(name, default))
            except ValueError:
                return default

        throttle("list", 240, 60)
        data = repo.list_found(
            db(), sec, q=request.args.get("q", ""), category=request.args.get("category", ""),
            place=request.args.get("place", ""), status=request.args.get("status", "active"),
            sort=request.args.get("sort", "relevance" if request.args.get("q") else "recent"),
            page=num("page", 1), per_page=num("per_page", 12))
        return jsonify(ok=True, **data)

    @app.get("/api/items/<int:item_id>")
    def api_get_item(item_id: int):
        row = repo.get_item(db(), item_id)
        if not row:
            raise ApiError(404, "찾을 수 없는 항목이에요.")
        owner = repo.can_manage(db(), row, client_hash())
        if not owner and (row["kind"] != "found" or row["status"] == "closed"):
            raise ApiError(404, "찾을 수 없는 항목이에요.")      # 존재 여부도 노출하지 않음
        events = repo.get_events(db(), item_id) if owner else None
        return jsonify(ok=True, item=repo.serialize(row, owner=owner, sec=sec, events=events))

    @app.post("/api/items")
    def api_create_item():
        owner = client_hash(required=True)
        throttle("create", 20, 600, "짧은 시간에 너무 많이 등록했어요. 10분 뒤에 다시 시도해 주세요.")
        cleaned, errors = validate_item_form(request.form, repo.now_kst())

        photo = request.files.get("photo")
        has_photo = bool(photo and photo.filename)
        if cleaned.get("kind") == "found" and not has_photo:
            errors["photo"] = "습득물은 사진을 꼭 올려 주세요. (소유자 확인에 필요해요)"
        image = None
        if has_photo and "kind" in cleaned:
            try:
                image = uploads.open_image(uploads.read_bytes(photo))
            except uploads.UploadError as e:
                errors["photo"] = str(e)
        if errors:
            raise ApiError(422, "입력 내용을 다시 확인해 주세요.", errors)

        image_file = thumb_file = None
        image_features: dict = {}
        if image is not None:
            image_features = image_ai.extract_colors(image)
            image_file, thumb_file = uploads.store_image(image)

        text_features = text_ai.analyze(cleaned["title"], cleaned["description"], cleaned["colors"],
                                        cleaned["brand"], cleaned["category"])
        code = sec.new_access_code()
        try:
            item_id, receipt = repo.create_item(
                db(), c=cleaned, owner_hash=owner, code_hash_fn=lambda r: sec.code_hash(r, code),
                text_features=text_features, image_features=image_features,
                image_file=image_file, thumb_file=thumb_file)
        except Exception:
            uploads.delete_files(image_file, thumb_file)
            raise
        # 분실 신고 → 보관 중인 습득물 검색 / 습득물 등록 → 찾는 중인 분실 신고와 재비교 (AI 에이전트)
        run_id = agent.start(db(), "lost_created" if cleaned["kind"] == "lost" else "found_created", item_id)
        run = agent.wait(db(), run_id, 2.5)                     # 빨리 끝나면 결과까지, 아니면 진행 중으로 응답(화면이 이어서 확인)
        row = repo.get_item(db(), item_id)
        return jsonify(ok=True, item=repo.serialize(row, owner=True, sec=sec, events=repo.get_events(db(), item_id)),
                       access={"receipt_no": receipt, "code": code}, agent=_agent_view(run, cleaned["kind"])), 201

    @app.patch("/api/items/<int:item_id>")
    def api_update_status(item_id: int):
        who = client_hash(required=True)
        row = repo.get_item(db(), item_id)
        if not row or not repo.can_manage(db(), row, who):
            raise ApiError(404, "찾을 수 없는 항목이에요.")
        body = request.get_json(silent=True) or {}
        new_status = body.get("status")
        if new_status not in STATUS_LABELS[row["kind"]]:
            raise ApiError(422, "올바르지 않은 상태 값이에요.")
        try:
            repo.set_status(db(), row, new_status)
        except ValueError as e:
            raise ApiError(409, str(e)) from None
        row = repo.get_item(db(), item_id)
        return jsonify(ok=True, item=repo.serialize(row, owner=True, sec=sec, events=repo.get_events(db(), item_id)))

    @app.delete("/api/items/<int:item_id>")
    def api_delete_item(item_id: int):
        who = client_hash(required=True)
        row = repo.get_item(db(), item_id)
        if not row or not repo.can_manage(db(), row, who):
            raise ApiError(404, "찾을 수 없는 항목이에요.")
        uploads.delete_files(*repo.delete_item(db(), row))
        return jsonify(ok=True)

    @app.get("/api/my/items")
    def api_my_items():
        who = client_hash(required=True)
        items = repo.my_items(db(), sec, who)
        agent.attach_summaries(db(), items)
        return jsonify(ok=True, items=items)

    @app.post("/api/my/claim")
    def api_claim():
        who = client_hash(required=True)
        body = request.get_json(silent=True) or {}
        receipt = str(body.get("receipt_no", "")).strip().upper()[:24]
        code = str(body.get("code", "")).strip()[:12]
        throttle("claim", 10, 900, "시도 횟수가 많아요. 15분 뒤에 다시 시도해 주세요.")
        if receipt:
            if not limiter.allow(f"claim-receipt:{receipt}", 8, 900):       # 접수번호 단위로도 제한(무차별 대입 방지)
                raise ApiError(429, "이 접수번호는 잠시 조회할 수 없어요. 15분 뒤에 다시 시도해 주세요.")
        row = repo.find_by_receipt(db(), receipt) if receipt else None
        if not row or not code or not sec.code_matches(receipt, code, row["code_hash"]):
            raise ApiError(404, "접수번호 또는 확인코드가 맞지 않아요.")
        repo.claim(db(), row, who)
        return jsonify(ok=True, item=repo.serialize(row, owner=True, sec=sec))

    # ═══════════════════════ AI 매칭 에이전트 ═══════════════════════
    def _agent_view(run: dict, kind: str) -> dict:
        """등록 직후 응답용: 습득물 등록자에게는 건수만 알리고 분실 신고의 내용은 보여 주지 않는다."""
        v = {"run_id": run["id"], "status": run["status"], "mode": run.get("mode"), "mode_label": run.get("mode_label"),
             "compared": run.get("compared"), "fallbacks": run.get("fallbacks", []), "seconds": run.get("seconds")}
        if kind == "lost":
            v.update(recommended=run.get("recommended"), excluded=run.get("excluded"))
        else:
            v.update(notified=run.get("notified"))
        return v

    def _my_lost(item_id: int):
        who = client_hash(required=True)
        row = repo.get_item(db(), item_id)
        if not row or row["kind"] != "lost" or not repo.can_manage(db(), row, who):
            raise ApiError(404, "찾을 수 없는 분실 신고예요.")
        return row

    def _match_payload(row) -> dict:
        lr = agent.latest_run(db(), row["id"])
        base = {"ok": True, "ai": agent.mode_info(), "lost": {"id": row["id"], "receipt_no": row["receipt_no"], "title": row["title"], "status": row["status"],
                                                               "status_label": STATUS_LABELS["lost"][row["status"]]}}
        if lr is None:                                           # 기능 추가 전에 등록된 신고: 처음 열 때 한 번 분석
            agent.start(db(), "backfill", row["id"])
            return {**base, "state": "running", "understood": None}
        if lr["status"] in ("queued", "running"):
            return {**base, "state": "running", "understood": None}
        res = agent.candidates(db(), row["id"], sec)
        return {**base, "state": "error" if lr["status"] == "error" else "ready", "run": agent.run_status(db(), lr["id"]),
                "understood": agent.lost_view(db(), row), **res}

    @app.get("/api/ai/status")
    def api_ai_status():
        return jsonify(ok=True, ai=agent.mode_info())

    @app.get("/api/items/<int:item_id>/matches")
    def api_matches(item_id: int):
        return jsonify(_match_payload(_my_lost(item_id)))

    @app.post("/api/items/<int:item_id>/matches/refresh")
    def api_matches_refresh(item_id: int):
        row = _my_lost(item_id)
        throttle("match-refresh", 12, 600, "다시 비교는 10분에 12번까지 할 수 있어요.")
        if row["status"] != "open":
            raise ApiError(409, "찾는 중인 신고만 다시 비교할 수 있어요.")
        run_id = agent.start(db(), "manual", row["id"])
        agent.wait(db(), run_id, 2.5)
        return jsonify(_match_payload(row))

    @app.get("/api/runs/<int:run_id>")
    def api_run(run_id: int):
        who = client_hash(required=True)
        r = agent.run_status(db(), run_id)
        row = repo.get_item(db(), r["item_id"]) if r.get("item_id") else None
        if r["status"] == "none" or not row or not repo.can_manage(db(), row, who):
            raise ApiError(404, "찾을 수 없는 실행 기록이에요.")
        return jsonify(ok=True, run=_agent_view(r, row["kind"]))

    @app.post("/api/ai/structure")
    def api_ai_structure():
        """체험용: 문장 하나를 10개 필드 JSON 으로 구조화(저장하지 않음). 외부 LLM 호출 없이 규칙·로컬 AI 로만 처리한다."""
        throttle("ai-structure", 60, 60)
        body = request.get_json(silent=True) or {}
        text = str(body.get("text", "")).strip()[:300]
        if len(text) < 2:
            raise ApiError(422, "문장을 입력해 주세요.")
        kind = body.get("kind") if body.get("kind") in ("lost", "found") else None
        s = structure.structure_text(text, kind, use_embedding=agent.mode_info()["real_ai"])
        return jsonify(ok=True, engine=s["engine"], rows=structure.describe(s), unspecified=s["unspecified"],
                       json={k: s.get(k) for k in structure.FIELDS})

    # ── 분석 미리보기 ──
    @app.post("/api/analyze/text")
    def api_analyze_text():
        throttle("analyze-text", 120, 60)
        body = request.get_json(silent=True) or {}
        colors = [c for c in (body.get("colors") or []) if isinstance(c, str)][:config.MAX_COLORS]
        f = text_ai.analyze(str(body.get("title", ""))[:80], str(body.get("description", ""))[:500],
                            colors, str(body.get("brand", ""))[:30])
        hints = text_ai.extract_context(f"{body.get('title', '')} {body.get('description', '')}"[:600])
        return jsonify(ok=True, analysis=text_ai.brief(f), hints=hints)

    @app.post("/api/analyze/image")
    def api_analyze_image():
        throttle("analyze-image", 30, 60)
        photo = request.files.get("photo")
        if not photo or not photo.filename:
            raise ApiError(422, "사진을 선택해 주세요.", {"photo": "사진이 없어요."})
        try:
            img = uploads.open_image(uploads.read_bytes(photo))
        except uploads.UploadError as e:
            raise ApiError(422, str(e), {"photo": str(e)}) from None
        return jsonify(ok=True, analysis=image_ai.extract_colors(img))

    @app.post("/api/demo/compare")
    def api_demo_compare():
        throttle("compare", 60, 60)
        body = request.get_json(silent=True) or {}
        a, b = str(body.get("a", "")).strip()[:80], str(body.get("b", "")).strip()[:80]
        if len(a) < 2 or len(b) < 2:
            raise ApiError(422, "두 표현을 모두 2자 이상 입력해 주세요.")
        return jsonify(ok=True, **text_ai.compare_texts(a, b))

    # ── 개발 전용: 모바일 폭 미리보기(DASI_DEV=1 일 때만) ──
    if os.environ.get("DASI_DEV") == "1":
        @app.get("/__dev/mobile")
        def dev_mobile():
            """개발 전용 뷰어: 원하는 폭(w)·높이(h)로 페이지를 iframe 에 담아 배율(scale)로 줄여 보여 준다."""
            import html as _html
            path = request.args.get("path", "/")
            if not path.startswith("/") or path.startswith("//"):
                abort(400)
            f = lambda k, d, lo, hi: min(max(float(request.args.get(k, d)), lo), hi)    # noqa: E731
            w, h, sc = int(f("w", 390, 320, 1600)), int(f("h", 844, 400, 4000)), f("scale", 1, 0.2, 1.5)
            src = _html.escape("../" + path.lstrip("/"), quote=True)
            return (f'<!doctype html><meta charset="utf-8"><body style="margin:0;background:#222">'
                    f'<div style="width:{int(w * sc)}px;height:{int(h * sc)}px;margin:0 auto;overflow:hidden">'
                    f'<iframe src="{src}" style="width:{w}px;height:{h}px;border:0;background:#fff;'
                    f'transform:scale({sc});transform-origin:0 0"></iframe></div>')

    return app


app = create_app() if os.environ.get("DASI_AUTOCREATE") == "1" else None
