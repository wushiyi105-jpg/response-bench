"""Capture deterministic UI evidence with a synthetic OpenAI-compatible server.

No real model, key, customer data or supplier endpoint is used. The only HTTP
model calls go to a loopback fake endpoint created by this script.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

from app import ai, domain, server
from app.store import Store

SECRET = "sk-evidence-secret"


def payload(task="写一封退款安抚邮件"):
    return {
        "task": task,
        "brief": "客户因延迟发货要求退款；语气真诚，给出处理时限，不承诺额外赔偿。",
        "outputs": (
            "model-alpha | 您好，退款申请已收到，我们会在 3 个工作日内完成处理。\n"
            "model-beta | 非常抱歉这次延误给您带来不便。退款申请已受理，我们会在 3 个工作日内完成，并在处理后短信告知您。\n"
            "model-gamma | 您的退款已进入审核，请耐心等待。"
        ),
        "costs": "model-alpha | 0.0012 | 850\nmodel-beta | 0.0040 | 1200\nmodel-gamma | 0.0008 | 600",
        "rubric": "共情 | 0.4\n清晰 | 0.3\n可执行 | 0.3",
    }


SCORES = (
    "A | 共情=3.5 | 清晰=4.5 | 可执行=4\n"
    "B | 共情=5 | 清晰=4.5 | 可执行=4.5\n"
    "C | 共情=2 | 清晰=3 | 可执行=2.5"
)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()[:24]
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"not a PNG: {path}")
    return struct.unpack(">II", data[16:24])


class FakeModel:
    def __init__(self):
        self.calls = 0
        self.targets: list[str] = []
        self.key_seen = False

    def response(self, messages: list[dict]) -> dict:
        system = messages[0].get("content", "")
        user = json.loads(messages[1].get("content", "{}"))
        if '"scores"' in system:
            if (user.get("user_input") or {}).get("note") == "fail":
                return {"scores": []}
            context = user.get("context") or {}
            rubric = [row["name"] for row in context.get("rubric", [])]
            labels = [row["label"] for row in context.get("blind", [])]
            note = (user.get("user_input") or {}).get("note", "")
            winner = "C" if note.startswith("第二个") else "B"
            scores = []
            for label in labels:
                high = label == winner
                criteria = {
                    name: (5.0 if high else 2.5) if name == "共情" else (4.5 if high else 3.0)
                    for name in rubric
                }
                scores.append({"label": label, "criteria": criteria, "note": f"合成模型对 {label} 的评分"})
            return {"scores": scores, "summary": f"合成评分选择 {winner}"}
        if '"action"' in system:
            history = user.get("history") or []
            action = ["list_unscored", "cost_compare", "finish"][min(len(history), 2)]
            return {"action": action, "args": {}, "reason": f"合成观察第 {len(history) + 1} 步"}
        if '"verdict"' in system:
            return {
                "verdict": "needs_tuning",
                "risk": "medium",
                "confidence": 0.86,
                "findings": [{"qid": "A", "finding": "A 尚未评分。"}, {"qid": "B", "finding": "B 尚未评分。"}],
                "missing": ["A", "B", "C"],
                "next_action": "先补全全部标签与评分项。",
            }
        if '"citations"' in system:
            return {
                "title": "为什么 B 胜出",
                "body": "B 在共情、清晰和可执行三项上更均衡，加权得分领先；A 更短，C 成本最低但共情不足。",
                "citations": ["B", "A", "C"],
                "uncertainties": ["评分来自本机评审人，存在主观性。"],
            }
        return {
            "title": "退款安抚邮件选型备忘",
            "body": "# 退款安抚邮件\n\n- 胜出 B / model-beta\n- 备选 A / model-alpha\n- 上线前复核评分与成本",
            "suggestions": [{"qid": "B", "suggestion": "复核 1200ms 是否为当前实测值。"}],
            "editable": True,
        }


class Handler(BaseHTTPRequestHandler):
    fake: FakeModel

    def do_POST(self):
        type(self).fake.calls += 1
        type(self).fake.targets.append(self.path)
        if self.headers.get("Authorization") == f"Bearer {SECRET}":
            type(self).fake.key_seen = True
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        content = json.dumps(type(self).fake.response(payload["messages"]), ensure_ascii=False)
        body = json.dumps(
            {
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 80},
            },
            ensure_ascii=False,
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        return


def wait_http(url: str) -> None:
    for _ in range(80):
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except Exception:
            time.sleep(0.05)
    raise RuntimeError(f"server did not start: {url}")


def post_no_redirect(url: str, form: dict) -> tuple[int, str]:
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    data = urllib.parse.urlencode(form).encode("utf-8")
    request = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST"
    )
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(request, timeout=10) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="ui-evidence")
    args = parser.parse_args()
    out = Path(args.out)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    temporary = tempfile.TemporaryDirectory()
    db = Path(temporary.name) / "app.db"
    store = Store(db)

    store.save_settings(
        {
            "mode": "local",
            "base_url": "https://api.openai.com/v1",
            "model_name": "gpt-4o-mini",
            "timeout_seconds": "20",
            "max_output_tokens": "900",
            "daily_limit": "50",
        }
    )
    eval_a = store.save(domain.KIND, payload(), domain.create(payload()))
    b_payload = payload("客服对话摘要")
    b_created = domain.create(b_payload)
    b_scored = domain.act({"result": b_created}, "score", {"scores": SCORES, "note": "罗总"})
    b_approved = domain.act({"result": b_scored}, "approve", {"note": "罗总"})
    eval_b = store.save(domain.KIND, b_payload, b_approved)
    c_payload = payload()
    eval_c = store.save(domain.KIND, c_payload, domain.create(c_payload))
    local_runs = {cap: ai.preview(store, eval_a, cap)["run"] for cap in ("judge", "explain", "generate", "observe")}
    try:
        ai.preview(store, eval_a, "score")
        missing_score_error = ""
    except ValueError as exc:
        missing_score_error = str(exc)
    if "不可用" not in missing_score_error:
        raise RuntimeError("local mode did not refuse to fake a model score")

    fake = FakeModel()
    Handler.fake = fake
    model_httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    model_port = model_httpd.server_address[1]
    model_thread = threading.Thread(target=model_httpd.serve_forever, daemon=True)
    model_thread.start()

    store.save_settings(
        {
            "mode": "byok",
            "base_url": f"http://127.0.0.1:{model_port}/v1",
            "model_name": "synthetic-model",
            "timeout_seconds": "10",
            "max_output_tokens": "900",
            "daily_limit": "50",
        },
        api_key=SECRET,
    )

    server.STORE = store
    app_httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    app_port = app_httpd.server_address[1]
    app_thread = threading.Thread(target=app_httpd.serve_forever, daemon=True)
    app_thread.start()
    base = f"http://127.0.0.1:{app_port}"
    wait_http(base + "/api/health")

    html_snapshots = []
    overflow = []
    files = []

    def record(name: str, path: str, target: Path) -> None:
        dimension = png_size(target)
        files.append(
            {
                "name": name,
                "path": path,
                "bytes": target.stat().st_size,
                "sha256": sha256(target),
                "width": dimension[0],
                "height": dimension[1],
            }
        )

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()

        def shot(name: str, path: str, width: int, height: int) -> None:
            page = browser.new_page(viewport={"width": width, "height": height})
            page.goto(base + path, wait_until="networkidle")
            page.screenshot(path=str(out / name), full_page=True)
            html_snapshots.append(page.content())
            overflow.append(page.evaluate("document.documentElement.scrollWidth > window.innerWidth"))
            page.close()
            record(name, path, out / name)

        shot("01-landing-1280.png", "/", 1280, 900)
        shot("02-workbench-1280.png", "/app", 1280, 900)
        shot("03-evals-1280.png", "/app/evals", 1280, 900)
        shot("04-new-1280.png", "/app/evals/new", 1280, 900)
        shot("05-detail-blind-1280.png", f"/app/evals/{eval_a['id']}", 1280, 1000)
        shot("06-detail-blind-768.png", f"/app/evals/{eval_a['id']}", 768, 1000)
        shot("07-detail-blind-390.png", f"/app/evals/{eval_a['id']}", 390, 844)
        shot("08-detail-scored-1280.png", f"/app/evals/{eval_b['id']}", 1280, 1000)
        shot("09-detail-scored-390.png", f"/app/evals/{eval_b['id']}", 390, 844)
        shot("10-settings-1280.png", "/app/settings/ai", 1280, 900)
        shot("11-help-1280.png", "/help", 1280, 900)
        shot("12-local-judge-run-1280.png", f"/app/ai/runs/{local_runs['judge']['id']}", 1280, 900)
        shot("13-local-observe-run-1280.png", f"/app/ai/runs/{local_runs['observe']['id']}", 1280, 900)

        score_pending = ai.preview(store, eval_a, "score", {"note": "按评分项完成盲评"})["pending"]
        shot("14-pending-preview-1280.png", f"/app/ai/pending/{score_pending['id']}", 1280, 900)
        shot("15-pending-preview-390.png", f"/app/ai/pending/{score_pending['id']}", 390, 844)

        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(base + f"/app/ai/pending/{score_pending['id']}", wait_until="networkidle")
        with page.expect_navigation(wait_until="networkidle"):
            page.get_by_role("button", name="确认并发送").click()
        if "/app/ai/runs/" not in page.url:
            raise RuntimeError(f"score confirmation did not finish: {page.url}")
        page.screenshot(path=str(out / "27-synthetic-score-run-1280.png"), full_page=True)
        html_snapshots.append(page.content())
        overflow.append(page.evaluate("document.documentElement.scrollWidth > window.innerWidth"))
        record("27-synthetic-score-run-1280.png", "/app/ai/runs/*", out / "27-synthetic-score-run-1280.png")
        page.close()
        eval_a = store.get(eval_a["id"])
        if eval_a["result"].get("score_source") != "model" or eval_a["result"].get("winner_label") != "B":
            raise RuntimeError("model score did not become the core result")
        shot("28-model-scored-detail-1280.png", f"/app/evals/{eval_a['id']}", 1280, 1000)

        score_c_pending = ai.preview(store, eval_c, "score", {"note": "第二个合规模型输出"})["pending"]
        ai.confirm(store, score_c_pending["id"], eval_c)
        eval_c = store.get(eval_c["id"])
        if eval_c["result"].get("score_source") != "model" or eval_c["result"].get("winner_label") != "C":
            raise RuntimeError("second model score did not produce a different core result")

        failure_payload = payload("模型失败评测")
        eval_d = store.save(domain.KIND, failure_payload, domain.create(failure_payload))
        failure_pending = ai.preview(store, eval_d, "score", {"note": "fail"})["pending"]
        try:
            ai.confirm(store, failure_pending["id"], eval_d)
            failure_error = ""
        except ValueError as exc:
            failure_error = str(exc)
        failure_record = store.get(eval_d["id"])
        if not failure_error or failure_record["version"] != 0 or failure_record["result"].get("status") != "awaiting_scores":
            raise RuntimeError("invalid model score did not fail closed")
        if store.get_pending(failure_pending["id"])["status"] != "failed":
            raise RuntimeError("failed model score pending was not marked failed")

        pending = ai.preview(store, eval_a, "judge", {"note": "请检查盲评完整性"})["pending"]
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(base + f"/app/ai/pending/{pending['id']}", wait_until="networkidle")
        with page.expect_navigation(wait_until="networkidle"):
            page.get_by_role("button", name="确认并发送").click()
        if "/app/ai/runs/" not in page.url:
            raise RuntimeError(f"judge confirmation did not finish: {page.url}")
        page.screenshot(path=str(out / "16-synthetic-judge-run-1280.png"), full_page=True)
        html_snapshots.append(page.content())
        overflow.append(page.evaluate("document.documentElement.scrollWidth > window.innerWidth"))
        record("16-synthetic-judge-run-1280.png", "/app/ai/runs/*", out / "16-synthetic-judge-run-1280.png")
        page.close()

        explain_pending = ai.preview(store, eval_a, "explain")["pending"]
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(base + f"/app/ai/pending/{explain_pending['id']}", wait_until="networkidle")
        with page.expect_navigation(wait_until="networkidle"):
            page.get_by_role("button", name="确认并发送").click()
        page.screenshot(path=str(out / "17-synthetic-explain-run-1280.png"), full_page=True)
        html_snapshots.append(page.content())
        overflow.append(page.evaluate("document.documentElement.scrollWidth > window.innerWidth"))
        record("17-synthetic-explain-run-1280.png", "/app/ai/runs/*", out / "17-synthetic-explain-run-1280.png")
        page.close()

        generate_pending = ai.preview(store, eval_a, "generate")["pending"]
        generate_outcome = ai.confirm(store, generate_pending["id"], eval_a)
        if generate_outcome["kind"] != "run":
            raise RuntimeError("generate confirmation did not finish")
        shot("18-synthetic-generate-run-1280.png", f"/app/ai/runs/{generate_outcome['run']['id']}", 1280, 900)

        observe_pending = ai.preview(store, eval_a, "observe")["pending"]
        tools = []
        outcome = ai.confirm(store, observe_pending["id"], eval_a)
        while outcome["kind"] == "pending":
            tools.append(outcome["tool"])
            outcome = ai.confirm(store, outcome["pending"]["id"], eval_a)
        observe_run = outcome["run"]
        tools.extend(step["tool"] for step in observe_run["output"].get("steps", []) if step["tool"] not in tools)
        shot("19-observe-final-run-1280.png", f"/app/ai/runs/{observe_run['id']}", 1280, 900)
        shot("20-ai-audit-1280.png", "/app/ai", 1280, 900)
        shot("21-workbench-390.png", "/app", 390, 844)
        shot("22-evals-390.png", "/app/evals", 390, 844)
        shot("23-new-390.png", "/app/evals/new", 390, 844)

        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(base + "/app/evals/new", wait_until="networkidle")
        page.get_by_label("业务任务").focus()
        page.keyboard.type("键盘创建的盲评")
        page.get_by_label("业务背景与约束（可选）").fill("客户要求退款。")
        page.get_by_label("模型输出（每行：模型 | 输出）").fill(
            "kbd-alpha | 已收到退款申请。\nkbd-beta | 非常抱歉，我们会在三个工作日内处理。"
        )
        page.get_by_label("成本与延迟（每行：模型 | 成本USD | 延迟ms）").fill(
            "kbd-alpha | 0.001 | 800\nkbd-beta | 0.002 | 900"
        )
        page.get_by_label("评分项（每行：评分项 | 权重）").fill("共情 | 0.6\n清晰 | 0.4")
        page.screenshot(path=str(out / "24-keyboard-new-1280.png"), full_page=True)
        html_snapshots.append(page.content())
        overflow.append(page.evaluate("document.documentElement.scrollWidth > window.innerWidth"))
        record("24-keyboard-new-1280.png", "/app/evals/new", out / "24-keyboard-new-1280.png")
        page.get_by_role("button", name="建立并进入盲评").focus()
        with page.expect_navigation(wait_until="networkidle"):
            page.keyboard.press("Enter")
        page.screenshot(path=str(out / "25-keyboard-created-1280.png"), full_page=True)
        html_snapshots.append(page.content())
        overflow.append(page.evaluate("document.documentElement.scrollWidth > window.innerWidth"))
        record("25-keyboard-created-1280.png", "/app/evals/*", out / "25-keyboard-created-1280.png")
        keyboard_url = page.url
        page.close()

        export_url = base + f"/app/evals/{eval_a['id']}/export"
        with urllib.request.urlopen(export_url, timeout=10) as response:
            export_bytes = response.read()
        export_path = out / "exports" / "eval-export.json"
        export_path.parent.mkdir(parents=True, exist_ok=True)
        export_path.write_bytes(export_bytes)
        export_data = json.loads(export_bytes)
        files.append(
            {
                "name": "exports/eval-export.json",
                "path": f"/app/evals/{eval_a['id']}/export",
                "bytes": export_path.stat().st_size,
                "sha256": sha256(export_path),
            }
        )

        before = fake.calls
        drift_pending = ai.preview(store, eval_a, "judge")["pending"]
        store.save_settings(
            {
                "mode": "byok",
                "base_url": f"http://127.0.0.1:{model_port}/v1",
                "model_name": "drift-model",
                "timeout_seconds": "10",
                "max_output_tokens": "900",
                "daily_limit": "50",
            }
        )
        drift_status, drift_html = post_no_redirect(
            base + f"/app/ai/pending/{drift_pending['id']}/confirm", {"record_id": eval_a["id"]}
        )
        after = fake.calls
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.set_content(drift_html)
        page.screenshot(path=str(out / "26-drift-blocked-1280.png"), full_page=True)
        overflow.append(page.evaluate("document.documentElement.scrollWidth > window.innerWidth"))
        html_snapshots.append(page.content())
        record("26-drift-blocked-1280.png", f"/app/ai/pending/{drift_pending['id']}/confirm", out / "26-drift-blocked-1280.png")
        page.close()
        browser.close()

    app_httpd.shutdown()
    app_httpd.server_close()
    app_thread.join(timeout=2)
    model_httpd.shutdown()
    model_httpd.server_close()
    model_thread.join(timeout=2)

    key_leak = any(SECRET in html for html in html_snapshots)
    key_leak = key_leak or SECRET in export_path.read_text(encoding="utf-8")
    manifest = {
        "version": domain.VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "horizontal_overflow": any(overflow),
        "real_model_sent": False,
        "synthetic_model_calls": fake.calls,
        "synthetic_http_targets": [{"path": path} for path in fake.targets],
        "key_leak": key_leak,
        "synthetic_key_seen": fake.key_seen,
        "drift_blocked": {
            "http_status": drift_status,
            "model_calls_before": before,
            "model_calls_after": after,
            "pending_status": store.get_pending(drift_pending["id"])["status"],
            "result": "blocked_before_send" if drift_status == 409 and after == before else "unexpected",
            "confirm_hidden": "确认并发送" not in drift_html,
        },
        "observe_branches": {
            "tools": tools,
            "step_count": len(observe_run["output"].get("steps", [])),
        },
        "model_score": {
            "missing_model_refused": "不可用" in missing_score_error,
            "main_winner_label": eval_a["result"].get("winner_label"),
            "main_score_source": eval_a["result"].get("score_source"),
            "main_scored_by": eval_a["result"].get("scored_by"),
            "second_task": eval_c["result"].get("task"),
            "second_winner_label": eval_c["result"].get("winner_label"),
            "different_core_results": eval_a["result"].get("winner_label") != eval_c["result"].get("winner_label"),
            "failure_pending_status": store.get_pending(failure_pending["id"])["status"],
            "failure_record_version": failure_record["version"],
            "failure_error": failure_error,
            "export_score_source": export_data["record"]["result"].get("score_source"),
            "export_winner_label": export_data["record"]["result"].get("winner_label"),
        },
        "local_runs": store.run_counts()["local"],
        "byok_runs": store.run_counts()["byok"],
        "evals": {"blind": eval_a["id"], "scored": eval_b["id"], "extra": eval_c["id"]},
        "keyboard_url": keyboard_url,
        "export_record_id": export_data["record"]["id"],
        "export_winner_label": export_data["record"]["result"]["winner_label"],
        "export_key_material_included": export_data["boundary"]["key_material_included"],
        "files": files,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.cleanup()
    print(
        json.dumps(
            {
                key: manifest[key]
                for key in ("version", "synthetic_model_calls", "drift_blocked", "observe_branches", "local_runs", "byok_runs")
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
