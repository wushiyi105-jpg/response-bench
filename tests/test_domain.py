import unittest

from app import domain


def payload(**overrides):
    data = {
        "task": "写一封退款安抚邮件",
        "brief": "客户因延迟发货要求退款；语气真诚，给出处理时限。",
        "outputs": (
            "model-alpha | 您好，退款申请已收到，我们会在 3 个工作日内完成处理。\n"
            "model-beta | 非常抱歉这次延误给您带来不便。退款申请已受理，我们会在 3 个工作日内完成，并在处理后短信告知您。\n"
            "model-gamma | 您的退款已进入审核，请耐心等待。"
        ),
        "costs": "model-alpha | 0.0012 | 850\nmodel-beta | 0.0040 | 1200\nmodel-gamma | 0.0008 | 600",
        "rubric": "共情 | 0.4\n清晰 | 0.3\n可执行 | 0.3",
    }
    data.update(overrides)
    return data


def scores():
    return {
        "scores": (
            "A | 共情=3.5 | 清晰=4.5 | 可执行=4\n"
            "B | 共情=5 | 清晰=4.5 | 可执行=4.5\n"
            "C | 共情=2 | 清晰=3 | 可执行=2.5"
        ),
        "note": "罗总",
    }


class DomainTest(unittest.TestCase):
    def test_create_blind_labels_hide_models_and_costs(self):
        result = domain.create(payload())
        self.assertEqual(result["status"], "awaiting_scores")
        self.assertEqual([row["label"] for row in result["blind"]], ["A", "B", "C"])
        self.assertNotIn("model", result["blind"][0])
        self.assertEqual(result["models"][0]["name"], "model-alpha")
        self.assertEqual(result["weight_total"], 1.0)
        checks = {check["id"]: check["ok"] for check in result["checks"]}
        self.assertTrue(checks["outputs"])
        self.assertTrue(checks["rubric"])
        self.assertFalse(checks["coverage"])

    def test_rubric_weights_are_normalized(self):
        result = domain.create(payload(rubric="共情 | 3\n清晰 | 1"))
        self.assertEqual([row["weight"] for row in result["rubric"]], [0.75, 0.25])
        self.assertEqual(result["weight_total"], 1.0)

    def test_score_each_criterion_and_rank(self):
        created = domain.create(payload())
        result = domain.act({"result": created}, "score", scores())
        self.assertEqual(result["status"], "scored")
        self.assertEqual(result["winner"], "model-beta")
        self.assertEqual(result["winner_label"], "B")
        self.assertAlmostEqual(result["ranking"][0]["score"], 4.7, places=3)
        self.assertEqual([row["label"] for row in result["ranking"]], ["B", "A", "C"])
        self.assertTrue(all(check["ok"] for check in result["checks"]))

    def test_tie_breaks_by_cost_then_latency(self):
        created = domain.create(payload())
        result = domain.act(
            {"result": created},
            "score",
            {"scores": "A | 共情=4 | 清晰=4 | 可执行=4\nB | 共情=4 | 清晰=4 | 可执行=4\nC | 共情=4 | 清晰=4 | 可执行=4"},
        )
        self.assertEqual(result["winner_label"], "C")
        self.assertEqual(result["ranking"][0]["cost"], 0.0008)

    def test_legacy_single_score_is_broadcast(self):
        created = domain.create(payload())
        result = domain.act({"result": created}, "score", {"scores": "A=4\nB=5\nC=3"})
        self.assertEqual(result["winner_label"], "B")
        self.assertEqual(result["ranking"][0]["criteria"]["共情"], 5.0)

    def test_duplicate_model_and_bad_output_format(self):
        cases = [
            ("same | x\nsame | y", "重复"),
            ("bad", "必须使用"),
            ("only | one", "至少"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                with self.assertRaisesRegex(ValueError, expected):
                    domain.create(payload(outputs=raw))

    def test_cost_coverage_and_unique_costs(self):
        with self.assertRaisesRegex(ValueError, "缺少模型"):
            domain.create(payload(costs="model-alpha | 0.001 | 800"))
        with self.assertRaisesRegex(ValueError, "未输出"):
            domain.create(
                payload(
                    costs=(
                        "model-alpha | 0.001 | 800\nmodel-beta | 0.002 | 900\n"
                        "model-gamma | 0.003 | 700\nother | 0.1 | 10"
                    )
                )
            )
        with self.assertRaisesRegex(ValueError, "格式"):
            domain.create(payload(costs="model-alpha | 0.001"))

    def test_score_validation_and_missing_coverage(self):
        created = domain.create(payload())
        with self.assertRaisesRegex(ValueError, "缺少评分标签"):
            domain.act(
                {"result": created},
                "score",
                {"scores": "A | 共情=4 | 清晰=4 | 可执行=4\nB | 共情=4 | 清晰=4 | 可执行=4"},
            )
        with self.assertRaisesRegex(ValueError, "缺少评分项"):
            domain.act({"result": created}, "score", {"scores": "A | 共情=4\nB | 共情=4\nC | 共情=4"})
        with self.assertRaisesRegex(ValueError, "0.5"):
            domain.act(
                {"result": created},
                "score",
                {
                    "scores": (
                        "A | 共情=4.2 | 清晰=4 | 可执行=4\n"
                        "B | 共情=4 | 清晰=4 | 可执行=4\nC | 共情=4 | 清晰=4 | 可执行=4"
                    )
                },
            )
        with self.assertRaisesRegex(ValueError, "标签不存在"):
            domain.act({"result": created}, "score", {"scores": "D | 共情=4 | 清晰=4 | 可执行=4"})

    def test_approve_requires_score_then_archives(self):
        created = domain.create(payload())
        with self.assertRaisesRegex(ValueError, "不能采用"):
            domain.act({"result": created}, "approve", {})
        scored = domain.act({"result": created}, "score", scores())
        approved = domain.act({"result": scored}, "approve", {"note": "罗总"})
        self.assertEqual(approved["status"], "approved")
        self.assertEqual(approved["approved_by"], "罗总")
        archived = domain.act({"result": approved}, "archive", {})
        self.assertEqual(archived["status"], "archived")

    def test_rescore_resets_approval_and_keeps_history(self):
        scored = domain.act({"result": domain.create(payload())}, "score", scores())
        approved = domain.act({"result": scored}, "approve", {"note": "罗总"})
        rescored = domain.act(
            {"result": approved},
            "score",
            {"scores": "A | 共情=5 | 清晰=5 | 可执行=5\nB | 共情=1 | 清晰=1 | 可执行=1\nC | 共情=1 | 清晰=1 | 可执行=1"},
        )
        self.assertEqual(rescored["status"], "scored")
        self.assertEqual(rescored["winner_label"], "A")
        self.assertNotIn("approved_by", rescored)
        self.assertEqual(rescored["history"][0]["winner_label"], "B")

    def test_local_capabilities_and_tools(self):
        item = {"id": "a" * 12, "result": domain.create(payload()), "version": 0}
        judge = domain.local_output("judge", item)
        self.assertEqual(judge["verdict"], "needs_tuning")
        explain = domain.local_output("explain", item)
        self.assertIn("尚未评分", explain["body"])
        generated = domain.local_output("generate", item)
        self.assertTrue(generated["editable"])
        observe = domain.local_output("observe", item)
        self.assertEqual([step["tool"] for step in observe["steps"]], ["list_unscored", "cost_compare", "finish"])
        unscored = domain.run_tool(item, "list_unscored")
        self.assertEqual(len(unscored["labels"]), 3)
        detail = domain.run_tool(item, "label_detail", {"label": "B"})
        self.assertNotIn("model", detail["label"])
        compare = domain.run_tool(item, "cost_compare")
        self.assertEqual(compare["labels"][0]["label"], "C")
        with self.assertRaisesRegex(ValueError, "不存在"):
            domain.run_tool(item, "label_detail", {"label": "Z"})
        with self.assertRaisesRegex(ValueError, "未登记"):
            domain.run_tool(item, "shell")

    def test_scored_local_explain_and_observe(self):
        scored = domain.act({"result": domain.create(payload())}, "score", scores())
        item = {"id": "b" * 12, "result": scored, "version": 1}
        self.assertEqual(domain.local_output("judge", item)["verdict"], "usable")
        explain = domain.local_output("explain", item)
        self.assertIn("model-beta", explain["body"])
        observe = domain.local_output("observe", item)
        self.assertEqual([step["tool"] for step in observe["steps"]], ["cost_compare", "finish"])
        self.assertEqual(domain.run_tool(item, "list_unscored")["labels"], [])

    def test_context_digest_tracks_version(self):
        item = {"id": "a" * 12, "result": domain.create(payload()), "version": 0}
        self.assertEqual(domain.snapshot(item["result"])["status"], "awaiting_scores")
        self.assertEqual(domain.context_digest([item]), domain.context_digest([item]))
        changed = {**item, "version": 1}
        self.assertNotEqual(domain.context_digest([item]), domain.context_digest([changed]))

    def test_model_scores_are_validated_and_applied(self):
        created = domain.create(payload())
        model_scores = {
            "scores": [
                {"label": "A", "criteria": {"共情": 3.5, "清晰": 4.5, "可执行": 4}, "note": "直接但略短"},
                {"label": "B", "criteria": {"共情": 5, "清晰": 4.5, "可执行": 4.5}, "note": "完整且给出时限"},
                {"label": "C", "criteria": {"共情": 2, "清晰": 3, "可执行": 2.5}, "note": "缺少处理时限"},
            ]
        }
        result = domain.apply_model_scores(created, model_scores, "synthetic-model")
        self.assertEqual(result["score_source"], "model")
        self.assertEqual(result["scored_by"], "synthetic-model")
        self.assertEqual(result["winner_label"], "B")
        self.assertEqual(result["score_notes"]["B"], "完整且给出时限")
        self.assertEqual([row["label"] for row in result["ranking"]], ["B", "A", "C"])

    def test_model_scores_reject_missing_unknown_and_out_of_range(self):
        created = domain.create(payload())
        base = {
            "scores": [
                {"label": "A", "criteria": {"共情": 3.5, "清晰": 4.5, "可执行": 4}},
                {"label": "B", "criteria": {"共情": 5, "清晰": 4.5, "可执行": 4.5}},
                {"label": "C", "criteria": {"共情": 2, "清晰": 3, "可执行": 2.5}},
            ]
        }
        missing = {"scores": base["scores"][:2]}
        with self.assertRaisesRegex(ValueError, "缺少评分标签"):
            domain.apply_model_scores(created, missing, "synthetic-model")
        unknown = {"scores": [dict(row) for row in base["scores"]]}
        unknown["scores"][0]["label"] = "Z"
        with self.assertRaisesRegex(ValueError, "标签不存在"):
            domain.apply_model_scores(created, unknown, "synthetic-model")
        out_of_range = {"scores": [dict(row) for row in base["scores"]]}
        out_of_range["scores"][0] = {
            "label": "A",
            "criteria": {"共情": 5.5, "清晰": 4.5, "可执行": 4},
        }
        with self.assertRaisesRegex(ValueError, "0 到 5"):
            domain.apply_model_scores(created, out_of_range, "synthetic-model")

    def test_non_finite_numbers_are_rejected_everywhere(self):
        for field in ("costs", "rubric"):
            for token in ("NaN", "Infinity", "-Infinity"):
                data = payload()
                if field == "costs":
                    data["costs"] = f"model-alpha | 0.0012 | 850\nmodel-beta | 0.0040 | 1200\nmodel-gamma | {token} | 600"
                else:
                    data["rubric"] = f"共情 | 0.4\n清晰 | 0.3\n可执行 | {token}"
                with self.assertRaisesRegex(ValueError, "有限数字"):
                    domain.create(data)
        created = domain.create(payload())
        for token in ("NaN", "Infinity", "-Infinity"):
            with self.assertRaisesRegex(ValueError, "有限数字"):
                domain.act(
                    {"result": created},
                    "score",
                    {"scores": f"A | 共情={token} | 清晰=4 | 可执行=4\nB | 共情=5 | 清晰=4 | 可执行=4\nC | 共情=3 | 清晰=3 | 可执行=3"},
                )

    def test_scientific_notation_and_score_boundaries_are_accepted(self):
        data = payload(
            costs="model-alpha | 1e-3 | 800\nmodel-beta | 4e-3 | 1200\nmodel-gamma | 8e-4 | 600",
            rubric="共情 | 4e-1\n清晰 | 3e-1\n可执行 | 3e-1",
        )
        created = domain.create(data)
        result = domain.act(
            {"result": created},
            "score",
            {"scores": "A | 共情=0 | 清晰=5 | 可执行=0\nB | 共情=5 | 清晰=5 | 可执行=5\nC | 共情=0 | 清晰=0 | 可执行=0"},
        )
        self.assertEqual(result["winner_label"], "B")
        self.assertEqual(result["ranking"][0]["score"], 5.0)
        self.assertEqual(result["ranking"][-1]["score"], 0.0)

    def test_demo_is_scored(self):
        demo = domain.demo()
        self.assertEqual(demo["scored"]["status"], "scored")
        self.assertEqual(demo["scored"]["winner_label"], "B")


if __name__ == "__main__":
    unittest.main()
