import json
import unittest

from app import ai, domain


def item():
    payload = {
        "task": "退款安抚邮件",
        "outputs": "A | 已收到。\nB | 非常抱歉，我们会在三个工作日内处理。",
        "costs": "A | 0.001 | 800\nB | 0.002 | 900",
        "rubric": "共情 | 0.6\n清晰 | 0.4",
    }
    return {"id": "a" * 12, "result": domain.create(payload), "version": 0, "kind": domain.KIND}


class AITest(unittest.TestCase):
    def test_parse_judge_and_code_fence(self):
        value = ai.parse_output(
            "judge",
            '```json\n{"verdict":"usable","risk":"low","confidence":0.82,"findings":[{"qid":"A","finding":"ok"}],'
            '"missing":[],"next_action":"采用"}\n```',
        )
        self.assertEqual(value["verdict"], "usable")
        self.assertEqual(value["confidence"], 0.82)
        self.assertEqual(value["findings"][0]["qid"], "A")

    def test_parse_judge_rejects_bad_enum_and_findings(self):
        with self.assertRaisesRegex(ai.AIError, "verdict"):
            ai.parse_output("judge", '{"verdict":"yes","risk":"low"}')
        with self.assertRaisesRegex(ai.AIError, "risk"):
            ai.parse_output("judge", '{"verdict":"usable","risk":"none"}')
        with self.assertRaisesRegex(ai.AIError, "findings"):
            ai.parse_output("judge", '{"verdict":"usable","risk":"low","findings":{}}')

    def test_parse_explain_and_generate_bounds(self):
        explain = ai.parse_output(
            "explain",
            '{"title":"t","body":"b","citations":["A","B"],"uncertainties":["u"]}',
        )
        self.assertEqual(explain["citations"], ["A", "B"])
        generated = ai.parse_output(
            "generate",
            '{"title":"t","body":"b","suggestions":[{"qid":"A","suggestion":"s"},{"bad":1}],"editable":true}',
        )
        self.assertEqual(generated["suggestions"], [{"qid": "A", "suggestion": "s"}])
        with self.assertRaisesRegex(ai.AIError, "suggestions"):
            ai.parse_output("generate", '{"suggestions":{}}')

    def test_parse_observe_only_registered_tools(self):
        value = ai.parse_output("observe", '{"action":"cost_compare","args":{},"reason":"比价"}')
        self.assertEqual(value["action"], "cost_compare")
        with self.assertRaisesRegex(ai.AIError, "未登记工具"):
            ai.parse_output("observe", '{"action":"shell","args":{}}')
        with self.assertRaisesRegex(ai.AIError, "args"):
            ai.parse_output("observe", '{"action":"finish","args":[]}')

    def test_parse_score_requires_structured_rows(self):
        value = ai.parse_output(
            "score",
            '{"scores":[{"label":"A","criteria":{"共情":4.5},"note":"ok"}],"summary":"done"}',
        )
        self.assertEqual(value["scores"][0]["label"], "A")
        self.assertEqual(value["scores"][0]["criteria"], {"共情": 4.5})
        with self.assertRaisesRegex(ai.AIError, "scores"):
            ai.parse_output("score", '{"scores":{}}')
        with self.assertRaisesRegex(ai.AIError, "criteria"):
            ai.parse_output("score", '{"scores":[{"label":"A","criteria":[]}]}')

    def test_invalid_json_and_unknown_capability(self):
        with self.assertRaisesRegex(ai.AIError, "JSON"):
            ai.parse_output("judge", "not json")
        with self.assertRaisesRegex(ai.AIError, "未知"):
            ai.parse_output("unknown", "{}")

    def test_messages_hide_models_before_score_and_include_tools(self):
        messages = ai._messages("observe", item(), {}, [])
        self.assertEqual(messages[0]["role"], "system")
        payload = json.loads(messages[1]["content"])
        self.assertEqual(payload["task"], "选择下一步盲评检查动作")
        self.assertEqual(
            [tool["name"] for tool in payload["tools"]],
            ["list_unscored", "label_detail", "cost_compare", "finish"],
        )
        self.assertNotIn("models", payload["context"])
        self.assertEqual([row["label"] for row in payload["context"]["blind"]], ["A", "B"])

    def test_messages_reveal_models_after_score(self):
        record = item()
        record["result"] = domain.act(
            {"result": record["result"]},
            "score",
            {"scores": "A | 共情=4 | 清晰=4\nB | 共情=5 | 清晰=4"},
        )
        messages = ai._messages("explain", record, {}, [])
        payload = json.loads(messages[1]["content"])
        self.assertEqual(payload["context"]["winner"], "B")
        self.assertEqual(payload["context"]["ranking"][0]["model"], "B")


if __name__ == "__main__":
    unittest.main()
