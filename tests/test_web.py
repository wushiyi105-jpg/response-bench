import http.client
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode

from app import server
from app.store import Store


def payload(**overrides):
    data = {
        "task": "写一封退款安抚邮件",
        "brief": "客户因延迟发货要求退款。",
        "outputs": (
            "model-alpha | 您好，退款申请已收到。\n"
            "model-beta | 非常抱歉，我们会在三个工作日内处理。\n"
            "model-gamma | 您的退款已进入审核。"
        ),
        "costs": "model-alpha | 0.0012 | 850\nmodel-beta | 0.0040 | 1200\nmodel-gamma | 0.0008 | 600",
        "rubric": "共情 | 0.4\n清晰 | 0.3\n可执行 | 0.3",
    }
    data.update(overrides)
    return data


SCORES = (
    "A | 共情=3.5 | 清晰=4.5 | 可执行=4\n"
    "B | 共情=5 | 清晰=4.5 | 可执行=4.5\n"
    "C | 共情=2 | 清晰=3 | 可执行=2.5"
)


class WebTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "app.db")
        server.STORE = self.store
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        server.STORE = None
        self.tmp.cleanup()

    def request(self, method, path, form=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        body = urlencode(form or {}).encode("utf-8") if form is not None else None
        headers = {"Content-Type": "application/x-www-form-urlencoded"} if body else {}
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        data = response.read().decode("utf-8")
        status = response.status
        location = response.getheader("Location")
        conn.close()
        return status, location, data

    def create_eval(self):
        status, location, _ = self.request("POST", "/app/evals/create", payload())
        self.assertEqual(status, 303)
        return location.rsplit("/", 1)[-1]

    def test_public_pages_and_health(self):
        for path, needle in (
            ("/", "先不看名字"),
            ("/app", "这批输出"),
            ("/app/evals", "盲评"),
            ("/app/evals/new", "新建盲评"),
            ("/app/ai", "AI 运行记录"),
            ("/app/settings/ai", "模型设置"),
            ("/help", "怎么用"),
        ):
            with self.subTest(path=path):
                status, _, body = self.request("GET", path)
                self.assertEqual(status, 200)
                self.assertIn(needle, body)
        status, _, body = self.request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["version"], "0.2.1")

    def test_create_detail_hides_models_before_score_and_export_sanitizes(self):
        eval_id = self.create_eval()
        status, _, body = self.request("GET", f"/app/evals/{eval_id}")
        self.assertEqual(status, 200)
        self.assertIn("评分提交后揭示模型", body)
        self.assertNotIn("model-alpha", body)
        self.assertNotIn("model-beta", body)
        status, _, body = self.request("GET", f"/app/evals/{eval_id}/export")
        data = json.loads(body)
        self.assertEqual(status, 200)
        self.assertTrue(data["boundary"]["model_names_hidden_before_scoring"])
        self.assertNotIn("model-alpha", body)
        self.assertFalse(data["boundary"]["key_material_included"])

    def test_invalid_create_and_missing_page(self):
        status, _, body = self.request("POST", "/app/evals/create", {**payload(), "outputs": "bad"})
        self.assertEqual(status, 400)
        self.assertIn("必须使用", body)
        status, _, _ = self.request("GET", "/app/evals/ffffffffffff")
        self.assertEqual(status, 404)

    def test_score_reveal_and_export(self):
        eval_id = self.create_eval()
        status, location, _ = self.request(
            "POST", f"/app/evals/{eval_id}/act", {"action": "score", "note": "罗总", "scores": SCORES}
        )
        self.assertEqual(status, 303)
        self.assertIn("msg=", location)
        status, _, body = self.request("GET", f"/app/evals/{eval_id}")
        self.assertEqual(status, 200)
        self.assertIn("B 胜出", body)
        self.assertIn("model-beta", body)
        status, _, body = self.request("GET", f"/app/evals/{eval_id}/export")
        data = json.loads(body)
        self.assertEqual(data["record"]["result"]["winner_label"], "B")
        self.assertFalse(data["boundary"]["model_names_hidden_before_scoring"])

    def test_approve_requires_score_and_archive(self):
        eval_id = self.create_eval()
        status, _, body = self.request("POST", f"/app/evals/{eval_id}/act", {"action": "approve"})
        self.assertEqual(status, 400)
        self.assertIn("不能采用", body)
        self.request("POST", f"/app/evals/{eval_id}/act", {"action": "score", "scores": SCORES})
        status, _, _ = self.request("POST", f"/app/evals/{eval_id}/act", {"action": "approve", "note": "罗总"})
        self.assertEqual(status, 303)
        self.assertIn("已采用", self.request("GET", f"/app/evals/{eval_id}")[2])
        status, _, _ = self.request("POST", f"/app/evals/{eval_id}/act", {"action": "archive"})
        self.assertEqual(status, 303)
        self.assertIn("已归档", self.request("GET", f"/app/evals/{eval_id}")[2])

    def test_settings_and_pending_confirmation_drift_returns_409(self):
        eval_id = self.create_eval()
        form = {
            "mode": "byok",
            "base_url": "http://127.0.0.1:9/v1",
            "model_name": "synthetic-model",
            "timeout_seconds": "5",
            "max_output_tokens": "600",
            "daily_limit": "20",
            "api_key": "sk-test-secret",
        }
        status, location, _ = self.request("POST", "/app/settings/ai", form)
        self.assertEqual(status, 303)
        self.assertEqual(location, "/app/settings/ai?saved=1")
        status, _, body = self.request("GET", "/app/settings/ai")
        self.assertNotIn("sk-test-secret", body)
        self.assertIn("已保存，指纹", body)

        status, location, _ = self.request("POST", f"/app/evals/{eval_id}/ai/explain", {"note": "解释一下"})
        self.assertEqual(status, 303)
        self.assertIn("/app/ai/pending/", location)
        pending_id = location.rsplit("/", 1)[-1]
        status, _, body = self.request("GET", f"/app/ai/pending/{pending_id}")
        self.assertEqual(status, 200)
        self.assertIn("确认后再外发", body)
        self.assertIn("/v1/chat/completions", body)
        self.assertNotIn("sk-test-secret", body)

        changed = {**form, "model_name": "changed-model", "api_key": ""}
        self.request("POST", "/app/settings/ai", changed)
        status, _, body = self.request("POST", f"/app/ai/pending/{pending_id}/confirm", {"record_id": eval_id})
        self.assertEqual(status, 409)
        self.assertIn("已变化", body)
        self.assertNotIn("确认并发送", body)
        self.assertEqual(self.store.get_pending(pending_id)["status"], "stale")

    def test_local_ai_creates_run_and_audit_page(self):
        eval_id = self.create_eval()
        status, location, _ = self.request("POST", f"/app/evals/{eval_id}/ai/judge", {})
        self.assertEqual(status, 303)
        self.assertIn("/app/ai/runs/", location)
        run_id = location.rsplit("/", 1)[-1]
        status, _, body = self.request("GET", f"/app/ai/runs/{run_id}")
        self.assertEqual(status, 200)
        self.assertIn("needs_tuning", body)
        status, _, body = self.request("GET", "/app/ai")
        self.assertEqual(status, 200)
        self.assertIn(run_id, body)

    def test_local_model_score_is_explicitly_unavailable(self):
        eval_id = self.create_eval()
        status, _, body = self.request("POST", f"/app/evals/{eval_id}/ai/score", {})
        self.assertEqual(status, 400)
        self.assertIn("不可用", body)
        self.assertEqual(self.store.get(eval_id)["result"]["status"], "awaiting_scores")

    def test_filter_and_invalid_score(self):
        eval_id = self.create_eval()
        status, _, body = self.request(
            "GET", "/app/evals?" + urlencode({"status": "awaiting_scores", "q": "退款"})
        )
        self.assertEqual(status, 200)
        self.assertIn(eval_id, body)
        status, _, body = self.request(
            "POST", f"/app/evals/{eval_id}/act", {"action": "score", "scores": "A | 共情=4"}
        )
        self.assertEqual(status, 400)
        self.assertIn("缺少评分项", body)


if __name__ == "__main__":
    unittest.main()
