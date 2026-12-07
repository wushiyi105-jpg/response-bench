import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app import ai, domain, security
from app.model import ModelResult
from app.store import Store


def payload():
    return {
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


def score_form():
    return {
        "scores": (
            "A | 共情=3.5 | 清晰=4.5 | 可执行=4\n"
            "B | 共情=5 | 清晰=4.5 | 可执行=4.5\n"
            "C | 共情=2 | 清晰=3 | 可执行=2.5"
        ),
        "note": "罗总",
    }


def make_store(root: Path) -> Store:
    store = Store(root / "app.db")
    store.save_settings(
        {
            "mode": "byok",
            "base_url": "http://127.0.0.1:9/v1",
            "model_name": "synthetic-model",
            "timeout_seconds": "5",
            "max_output_tokens": "600",
            "daily_limit": "20",
        },
        api_key="sk-test-secret",
    )
    return store


class FakeGateway:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def complete(self, *, base_url, api_key, model, messages, max_tokens, timeout):
        self.calls.append(
            {"base_url": base_url, "model": model, "messages": messages, "max_tokens": max_tokens, "timeout": timeout}
        )
        response = self.responses.pop(0)
        return ModelResult(content=json.dumps(response, ensure_ascii=False), input_tokens=11, output_tokens=7, latency_ms=3)


class StoreTest(unittest.TestCase):
    def test_migrates_bootstrap_database_and_keeps_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.db"
            with sqlite3.connect(path) as conn:
                conn.execute(
                    "CREATE TABLE records (id TEXT PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL, "
                    "result TEXT NOT NULL, created_at TEXT NOT NULL)"
                )
                conn.execute(
                    "INSERT INTO records VALUES (?, ?, '{}', '{}', '2026-12-07T00:00:00+00:00')",
                    ("a" * 12, domain.KIND),
                )
            store = Store(path)
            self.assertEqual(store.get("a" * 12)["version"], 0)
            self.assertEqual(store.dashboard()["total"], 1)
            with sqlite3.connect(path) as conn:
                self.assertEqual(conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0], 3)
                columns = {row[1] for row in conn.execute("PRAGMA table_info(ai_pending)")}
                self.assertIn("context_digest", columns)
                self.assertIn("next_pending_id", columns)

    def test_record_versions_and_optimistic_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "app.db")
            item = store.save(domain.KIND, payload(), domain.create(payload()))
            updated = store.update_result(
                item["id"], domain.act(item, "score", score_form()), expected_version=0
            )
            self.assertEqual(updated["version"], 1)
            self.assertEqual(updated["result"]["winner_label"], "B")
            with self.assertRaisesRegex(ValueError, "发生变化"):
                store.update_result(item["id"], updated["result"], expected_version=0)

    def test_encrypted_key_never_plaintext(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(Path(tmp))
            settings = store.get_settings()
            self.assertTrue(settings["api_key_saved"])
            self.assertEqual(store.get_api_key(), "sk-test-secret")
            with sqlite3.connect(store.path) as conn:
                raw = " ".join(row[0] for row in conn.execute("SELECT value FROM settings"))
            self.assertNotIn("sk-test-secret", raw)
            ciphertext = security.encrypt_secret("sk-test-secret", store.key_path)
            self.assertEqual(security.decrypt_secret(ciphertext, store.key_path), "sk-test-secret")
            self.assertNotEqual(ciphertext, security.encrypt_secret("sk-test-secret", store.key_path))

    def test_confirmation_is_idempotent_and_never_returns_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(Path(tmp))
            item = store.save(domain.KIND, payload(), domain.create(payload()))
            pending = ai.preview(store, item, "judge")["pending"]
            gateway = FakeGateway(
                [{"verdict": "needs_tuning", "risk": "medium", "confidence": 0.8, "findings": [], "missing": ["A"], "next_action": "补评分"}]
            )
            run = ai.confirm(store, pending["id"], item, gateway)["run"]
            self.assertEqual(run["output"]["verdict"], "needs_tuning")
            self.assertEqual(len(gateway.calls), 1)
            again = ai.confirm(store, pending["id"], item, gateway)["run"]
            self.assertEqual(again["id"], run["id"])
            self.assertEqual(len(gateway.calls), 1)
            self.assertNotIn("sk-test-secret", json.dumps(run, ensure_ascii=False))

    def test_model_score_is_core_result_and_record_updates_atomically(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(Path(tmp))
            item = store.save(domain.KIND, payload(), domain.create(payload()))
            pending = ai.preview(store, item, "score")["pending"]
            gateway = FakeGateway(
                [
                    {
                        "scores": [
                            {"label": "A", "criteria": {"共情": 3.5, "清晰": 4.5, "可执行": 4}, "note": "直接"},
                            {"label": "B", "criteria": {"共情": 5, "清晰": 4.5, "可执行": 4.5}, "note": "完整"},
                            {"label": "C", "criteria": {"共情": 2, "清晰": 3, "可执行": 2.5}, "note": "缺时限"},
                        ],
                        "summary": "B 最完整",
                    }
                ]
            )
            run = ai.confirm(store, pending["id"], item, gateway)["run"]
            updated = store.get(item["id"])
            self.assertEqual(updated["version"], 1)
            self.assertEqual(updated["result"]["score_source"], "model")
            self.assertEqual(updated["result"]["winner_label"], "B")
            self.assertEqual(updated["result"]["scored_by"], "synthetic-model")
            self.assertTrue(run["output"]["applied_to_record"])
            self.assertEqual(store.get_pending(pending["id"])["status"], "completed")

    def test_invalid_model_score_does_not_touch_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(Path(tmp))
            item = store.save(domain.KIND, payload(), domain.create(payload()))
            pending = ai.preview(store, item, "score")["pending"]
            gateway = FakeGateway(
                [
                    {
                        "scores": [
                            {"label": "A", "criteria": {"共情": 3.5, "清晰": 4.5, "可执行": 4}},
                            {"label": "B", "criteria": {"共情": 5, "清晰": 4.5, "可执行": 4.5}},
                        ]
                    }
                ]
            )
            with self.assertRaisesRegex(ValueError, "缺少评分标签"):
                ai.confirm(store, pending["id"], item, gateway)
            self.assertEqual(store.get(item["id"])["version"], 0)
            self.assertEqual(store.get(item["id"])["result"]["status"], "awaiting_scores")
            self.assertEqual(store.get_pending(pending["id"])["status"], "failed")

    def test_local_mode_refuses_to_fake_model_score(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "app.db")
            item = store.save(domain.KIND, payload(), domain.create(payload()))
            with self.assertRaisesRegex(ValueError, "不可用"):
                ai.preview(store, item, "score")
            self.assertEqual(store.get(item["id"])["result"]["status"], "awaiting_scores")
            self.assertEqual(store.run_counts()["total"], 0)

    def test_config_drift_invalidates_pending_without_calling_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(Path(tmp))
            item = store.save(domain.KIND, payload(), domain.create(payload()))
            pending = ai.preview(store, item, "explain")["pending"]
            store.save_settings(
                {
                    "mode": "byok",
                    "base_url": "http://127.0.0.1:9/v1",
                    "model_name": "changed-model",
                    "timeout_seconds": "5",
                    "max_output_tokens": "600",
                    "daily_limit": "20",
                }
            )
            gateway = FakeGateway([{"title": "x", "body": "y", "citations": [], "uncertainties": []}])
            with self.assertRaisesRegex(ValueError, "已变化"):
                ai.confirm(store, pending["id"], item, gateway)
            self.assertEqual(gateway.calls, [])
            self.assertEqual(store.get_pending(pending["id"])["status"], "stale")

    def test_daily_budget_is_atomic_and_second_pending_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(Path(tmp))
            store.save_settings(
                {
                    "mode": "byok",
                    "base_url": "http://127.0.0.1:9/v1",
                    "model_name": "synthetic-model",
                    "timeout_seconds": "5",
                    "max_output_tokens": "600",
                    "daily_limit": "1",
                }
            )
            item = store.save(domain.KIND, payload(), domain.create(payload()))
            first = ai.preview(store, item, "judge")["pending"]
            second = ai.preview(store, item, "explain")["pending"]
            gateway = FakeGateway(
                [{"verdict": "needs_tuning", "risk": "medium", "confidence": 0.8, "findings": [], "missing": ["A"], "next_action": "补评分"}]
            )
            ai.confirm(store, first["id"], item, gateway)
            with self.assertRaisesRegex(ValueError, "上限"):
                ai.confirm(store, second["id"], item, gateway)
            self.assertEqual(store.remote_attempts_today(), 1)

    def test_observation_uses_only_registered_tools_and_finishes(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(Path(tmp))
            item = store.save(domain.KIND, payload(), domain.create(payload()))
            pending = ai.preview(store, item, "observe")["pending"]
            gateway = FakeGateway(
                [
                    {"action": "list_unscored", "args": {}, "reason": "先看未评分"},
                    {"action": "label_detail", "args": {"label": "A"}, "reason": "看 A"},
                    {"action": "cost_compare", "args": {}, "reason": "再比成本"},
                    {"action": "finish", "args": {}, "reason": "可以收口"},
                ]
            )
            steps = []
            outcome = ai.confirm(store, pending["id"], item, gateway)
            steps.append(outcome)
            self.assertEqual(outcome["kind"], "pending")
            outcome = ai.confirm(store, outcome["pending"]["id"], item, gateway)
            steps.append(outcome)
            outcome = ai.confirm(store, outcome["pending"]["id"], item, gateway)
            steps.append(outcome)
            outcome = ai.confirm(store, outcome["pending"]["id"], item, gateway)
            self.assertEqual(outcome["kind"], "run")
            self.assertEqual(
                [step["tool"] for step in steps if step["kind"] == "pending"],
                ["list_unscored", "label_detail", "cost_compare"],
            )
            self.assertEqual(outcome["run"]["output"]["steps"][-1]["tool"], "finish")
            with self.assertRaisesRegex(ValueError, "未登记工具"):
                ai.parse_output("observe", '{"action":"shell","args":{}}')

    def test_context_digest_changes_after_record_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "app.db")
            item = store.save(domain.KIND, payload(), domain.create(payload()))
            before = store.context_digest()
            store.update_result(item["id"], domain.act(item, "score", score_form()), expected_version=0)
            self.assertNotEqual(before, store.context_digest())

    def test_local_mode_saves_four_capability_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "app.db")
            item = store.save(domain.KIND, payload(), domain.create(payload()))
            for capability in ("judge", "explain", "generate", "observe"):
                result = ai.preview(store, item, capability)
                self.assertEqual(result["kind"], "run")
            self.assertEqual(store.run_counts()["local"], 4)
            self.assertEqual(len(store.context_digest()), 64)

    def test_settings_validation_and_key_clear(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(Path(tmp))
            with self.assertRaisesRegex(ValueError, "模式"):
                store.save_settings({"mode": "bad"})
            with self.assertRaisesRegex(ValueError, "API Key"):
                store.save_settings(
                    {
                        "mode": "byok",
                        "base_url": "http://127.0.0.1:9/v1",
                        "model_name": "m",
                        "timeout_seconds": "5",
                        "max_output_tokens": "600",
                        "daily_limit": "20",
                        "clear_key": "1",
                    },
                    clear_key=True,
                )
            store.save_settings({"mode": "local", "base_url": "http://127.0.0.1:9/v1", "model_name": "m"})
            self.assertEqual(store.get_settings()["mode"], "local")

    def test_pending_cancel_and_recovery_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(Path(tmp))
            item = store.save(domain.KIND, payload(), domain.create(payload()))
            pending = ai.preview(store, item, "judge")["pending"]
            self.assertTrue(store.cancel_pending(pending["id"], item["id"]))
            self.assertFalse(store.cancel_pending(pending["id"], item["id"]))
            self.assertEqual(store.get_pending(pending["id"])["status"], "cancelled")


if __name__ == "__main__":
    unittest.main()
