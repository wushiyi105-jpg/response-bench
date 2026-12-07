from __future__ import annotations

import json
from typing import Any

from . import domain, model
from .ports import ModelGatewayPort


class AIError(ValueError):
    pass


SYSTEM_PROMPT = (
    "你是 Response Bench 的盲评助手。你只处理当前评测任务的盲评标签、评分项、成本、延迟与排名，"
    "不得编造模型名、价格或业务事实。评分前只使用 A/B/C 等标签，不推断模型身份；"
    "评分完成后才可使用已揭示的模型名。任何外发请求都必须由用户预览并逐次确认。"
    "只输出一个 JSON 对象，不要 Markdown 代码围栏。"
)

SCHEMAS = {
    "score": '{"scores":[{"label":"A","criteria":{"评分项":4.5},"note":"依据"}],"summary":"..."}',
    "judge": '{"verdict":"usable|needs_tuning|blocked","risk":"low|medium|high","confidence":0.0,'
    '"findings":[{"qid":"标签","finding":"..."}],"missing":[],"next_action":"..."}',
    "explain": '{"title":"...","body":"...","citations":["标签"],"uncertainties":["..."]}',
    "generate": '{"title":"...","body":"...","suggestions":[{"qid":"标签","suggestion":"..."}],"editable":true}',
    "observe": '{"action":"list_unscored|label_detail|cost_compare|finish","args":{},"reason":"..."}',
}


def _label_costs(item: dict[str, Any]) -> list[dict[str, Any]]:
    result = item["result"]
    rows = []
    for index, blind in enumerate(result.get("blind", [])):
        model_row = result.get("models", [])[index] if index < len(result.get("models", [])) else {}
        rows.append(
            {
                "label": blind["label"],
                "cost": model_row.get("cost", 0),
                "latency": model_row.get("latency", 0),
            }
        )
    return rows


def _context(item: dict[str, Any], records: list[dict[str, Any]]) -> dict[str, Any]:
    result = item["result"]
    scored = bool(result.get("ranking"))
    context: dict[str, Any] = {
        "run_id": item["id"],
        "task": result.get("task"),
        "brief": result.get("brief"),
        "status": result.get("status"),
        "blind": result.get("blind", []),
        "rubric": result.get("rubric", []),
        "label_costs": _label_costs(item),
        "summary": result.get("summary"),
        "runs": domain.public_context(records),
    }
    if scored:
        context["ranking"] = result.get("ranking", [])
        context["winner"] = result.get("winner", "")
        context["winner_label"] = result.get("winner_label", "")
        context["margin"] = result.get("margin", 0)
    else:
        context["ranking"] = []
        context["note"] = "尚未评分，禁止输出或推断隐藏的模型名。"
    return context


def _messages(
    capability: str,
    item: dict[str, Any],
    payload: dict[str, Any],
    records: list[dict[str, Any]],
    history: list[dict[str, Any]] | None = None,
) -> list[dict[str, str]]:
    context = _context(item, records)
    if capability == "observe":
        prompt = {
            "task": "选择下一步盲评检查动作",
            "context": context,
            "history": history or [],
            "tools": domain.TOOL_SPECS,
            "rules": [
                "只能选择已登记工具",
                "先看未评分标签，再比成本；信息足够就 finish",
                "每次只选一个动作，最多 4 步",
            ],
        }
    elif capability == "score":
        prompt = {
            "task": "按评分项为全部盲评输出打分",
            "context": context,
            "user_input": payload or {},
            "rules": [
                "每个盲评标签只能出现一次，且必须覆盖全部标签",
                "每个评分项都必须给出 0 到 5 之间、0.5 步长的有限数字",
                "评分只能依据盲评文本、评分项定义和成本/延迟，不得推断模型身份",
                "note 用一句话说明扣分或给分依据",
            ],
        }
    else:
        prompt = {"task": capability, "context": context, "user_input": payload or {}}
    return [
        {"role": "system", "content": SYSTEM_PROMPT + "\n输出 schema：" + SCHEMAS[capability]},
        {"role": "user", "content": json.dumps(prompt, ensure_ascii=False, sort_keys=True)},
    ]


def _request(messages: list[dict[str, str]], ctx: dict[str, Any]) -> dict[str, Any]:
    return {
        "endpoint": model.endpoint(ctx["settings"]["base_url"]),
        "model": ctx["settings"]["model_name"],
        "messages": messages,
        "max_tokens": int(ctx["settings"]["max_output_tokens"]),
        "timeout": int(ctx["settings"]["timeout_seconds"]),
    }


def _preview(capability: str, item: dict[str, Any], ctx: dict[str, Any], messages: list[dict[str, str]]) -> str:
    result = item["result"]
    return (
        f"能力：{capability}\n"
        f"对象：{result.get('task', '')} / {item['id']}\n"
        f"盲评标签：{''.join(row['label'] for row in result.get('blind', []))}\n"
        f"目的地：{model.endpoint(ctx['settings']['base_url'])} · {ctx['settings']['model_name']}\n"
        f"消息：{len(messages)} 条 · 输出上限 {ctx['settings']['max_output_tokens']} tokens\n"
        "确认前不会发起网络请求。确认页会展示本次请求摘要与评测版本。"
    )


def _json_block(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.startswith("json"):
            cleaned = cleaned[4:]
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        raise AIError("模型响应中没有 JSON 对象")
    try:
        value = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as exc:
        raise AIError("模型响应 JSON 无法解析") from exc
    if not isinstance(value, dict):
        raise AIError("模型响应必须是 JSON 对象")
    return value


def parse_output(capability: str, text: str) -> dict[str, Any]:
    value = _json_block(text)
    if capability == "score":
        scores = value.get("scores")
        if not isinstance(scores, list):
            raise AIError("score.scores 必须是数组")
        clean = []
        for row in scores:
            if not isinstance(row, dict):
                raise AIError("score.scores 项必须是对象")
            criteria = row.get("criteria")
            if not isinstance(criteria, dict):
                raise AIError("score.criteria 必须是对象")
            clean.append(
                {
                    "label": str(row.get("label", "")).strip().upper(),
                    "criteria": {str(key)[:40]: val for key, val in criteria.items()},
                    "note": str(row.get("note", ""))[:500],
                }
            )
        return {"scores": clean, "summary": str(value.get("summary", ""))[:800]}
    if capability == "judge":
        verdict = str(value.get("verdict", ""))
        risk = str(value.get("risk", ""))
        if verdict not in {"usable", "needs_tuning", "blocked"}:
            raise AIError("judge.verdict 不在允许值内")
        if risk not in {"low", "medium", "high"}:
            raise AIError("judge.risk 不在允许值内")
        findings = value.get("findings")
        if not isinstance(findings, list):
            raise AIError("judge.findings 必须是数组")
        clean_findings = []
        for item in findings[:20]:
            if not isinstance(item, dict):
                raise AIError("judge.findings 项必须是对象")
            clean_findings.append({"qid": str(item.get("qid", ""))[:40], "finding": str(item.get("finding", ""))[:500]})
        return {
            "verdict": verdict,
            "risk": risk,
            "confidence": max(0.0, min(1.0, float(value.get("confidence") or 0))),
            "findings": clean_findings,
            "missing": [str(item)[:80] for item in (value.get("missing") or [])][:50],
            "next_action": str(value.get("next_action", ""))[:800],
        }
    if capability == "explain":
        return {
            "title": str(value.get("title", ""))[:200],
            "body": str(value.get("body", ""))[:4000],
            "citations": [str(item)[:40] for item in (value.get("citations") or [])][:20],
            "uncertainties": [str(item)[:500] for item in (value.get("uncertainties") or [])][:10],
        }
    if capability == "generate":
        suggestions = value.get("suggestions")
        if not isinstance(suggestions, list):
            raise AIError("generate.suggestions 必须是数组")
        return {
            "title": str(value.get("title", ""))[:200],
            "body": str(value.get("body", ""))[:8000],
            "suggestions": [
                {"qid": str(item.get("qid", ""))[:40], "suggestion": str(item.get("suggestion", ""))[:500]}
                for item in suggestions[:50]
                if isinstance(item, dict)
                and (str(item.get("qid", "")).strip() or str(item.get("suggestion", "")).strip())
            ],
            "editable": True,
        }
    if capability == "observe":
        action = str(value.get("action", ""))
        if action not in {tool["name"] for tool in domain.TOOL_SPECS}:
            raise AIError(f"observe.action 未登记工具：{action}")
        args = value.get("args")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise AIError("observe.args 必须是对象")
        return {"action": action, "args": args, "reason": str(value.get("reason", ""))[:800]}
    raise AIError("未知模型能力")


def preview(
    store: Any,
    item: dict[str, Any],
    capability: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if capability not in {cap["key"] for cap in domain.CAPABILITIES}:
        raise ValueError("未知模型能力")
    if not item or item.get("kind") != domain.KIND:
        raise ValueError("评测不存在")
    payload = payload or {}
    records = store.context_records()
    ctx = store.config_context()
    if ctx["settings"]["mode"] == "local":
        if capability == "score":
            raise AIError("模型评分不可用：未配置 BYOK。手工评分会标注 manual，不能用本地规则冒充模型评分。")
        output = domain.local_output(capability, item)
        run = store.save_run(
            item["id"],
            capability,
            {"user_input": payload, "record": domain.snapshot(item["result"])},
            output,
            provider="local",
            model="local",
        )
        return {"kind": "run", "run": run}
    messages = _messages(capability, item, payload, records)
    request = _request(messages, ctx)
    pending = store.create_pending(
        record_id=item["id"],
        capability=capability,
        payload=payload,
        messages=messages,
        preview=_preview(capability, item, ctx, messages),
        request=request,
        request_digest=domain.digest(domain.snapshot(item["result"])),
        config_digest=ctx["config_digest"],
        send_digest=domain.digest(messages),
        request_snapshot=domain.snapshot(item["result"]),
        config_snapshot=ctx["config_snapshot"],
        record_version=int(item["version"]),
        context_digest=domain.context_digest(records),
    )
    return {"kind": "pending", "pending": pending}


def confirm(
    store: Any,
    pending_id: str,
    item: dict[str, Any],
    gateway: ModelGatewayPort | None = None,
) -> dict[str, Any]:
    pending = store.get_pending(pending_id, item["id"])
    if not pending:
        raise ValueError("待确认请求不存在")
    if pending["status"] == "completed":
        return store.recover_confirmation(pending_id, item["id"])
    if pending["status"] != "pending":
        raise ValueError("待确认请求已处理，请刷新")
    claimed = store.claim_pending(
        pending_id,
        item["id"],
        request_digest=pending["request_digest"],
        config_digest=pending["config_digest"],
        send_digest=domain.digest(pending["messages"]),
        record_version=pending["record_version"],
    )
    try:
        request = claimed["request_json"]
        if gateway is None:
            result = model.complete(
                base_url=claimed["settings"]["base_url"],
                api_key=claimed["api_key"],
                model=request["model"],
                messages=request["messages"],
                max_tokens=int(request["max_tokens"]),
                timeout=float(request["timeout"]),
            )
        else:
            result = gateway.complete(
                base_url=claimed["settings"]["base_url"],
                api_key=claimed["api_key"],
                model=request["model"],
                messages=request["messages"],
                max_tokens=int(request["max_tokens"]),
                timeout=float(request["timeout"]),
            )
        output = parse_output(claimed["capability"], result.content)
        input_data = {
            "payload": claimed["payload"],
            "request": request,
            "step": int(claimed["step"]),
            "tool_history": claimed["tool_history"],
        }
        if claimed["capability"] != "observe":
            record_result = None
            if claimed["capability"] == "score":
                record_result = domain.apply_model_scores(item["result"], output, request["model"])
                output = {
                    "scores": output["scores"],
                    "summary": output.get("summary", ""),
                    "winner": record_result["winner"],
                    "winner_label": record_result["winner_label"],
                    "margin": record_result["margin"],
                    "score_source": "model",
                    "applied_to_record": True,
                }
            run = store.finish_pending(
                claimed,
                output,
                model=request["model"],
                latency_ms=result.latency_ms,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                input_data=input_data,
                record_result=record_result,
            )
            return {"kind": "run", "run": run}
        store.assert_claim_current(claimed)
        records = store.context_records()
        tool = output["action"]
        tool_result = domain.run_tool(item, tool, output.get("args") or {})
        history = claimed["tool_history"] + [
            {"tool": tool, "args": output.get("args") or {}, "result": tool_result, "reason": output.get("reason", "")}
        ]
        if tool == "finish":
            final_output = {
                "title": "观察结论",
                "summary": tool_result["summary"],
                "status": tool_result["status"],
                "steps": history,
            }
            run = store.finish_pending(
                claimed,
                final_output,
                model=request["model"],
                latency_ms=result.latency_ms,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                input_data=input_data,
            )
            return {"kind": "run", "run": run}
        if len(history) >= 4:
            raise AIError("观察步骤已达 4 步上限，请重新生成")
        ctx = {
            "settings": claimed["settings"],
            "config_snapshot": claimed["config_snapshot"],
            "config_digest": claimed["config_digest"],
        }
        next_messages = _messages("observe", item, claimed["payload"], records, history)
        next_pending = store.finish_pending_and_create_next(
            claimed,
            next_messages=next_messages,
            next_preview=_preview("observe", item, ctx, next_messages),
            next_request=_request(next_messages, ctx),
            next_send_digest=domain.digest(next_messages),
            next_step=int(claimed["step"]) + 1,
            next_tool_history=history,
        )
        return {"kind": "pending", "pending": next_pending, "step": int(claimed["step"]) + 1, "tool": tool}
    except Exception as exc:
        try:
            store.fail_pending(pending_id, str(exc), claimed["claim_token"])
        except Exception:
            pass
        if isinstance(exc, (AIError, ValueError)):
            raise
        raise AIError(str(exc)) from exc
