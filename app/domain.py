"""Blind evaluation of model outputs for a single business task.

The business object is an evaluation run: several model outputs for the same
task, a weighted rubric, per-label scores, and a cost/latency comparison. Model
names stay out of the blind review section until scores are committed.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
from datetime import datetime, timezone
from typing import Any

TITLE = "Response Bench"
TAGLINE = "把多模型输出放到同一张盲评表上，用评分、成本与延迟给出可解释的选型。"
KIND = "eval_run"
VERSION = "0.2.1"
LABELS = "ABCDEF"
MIN_OUTPUTS = 2
MAX_OUTPUTS = 6

CAPABILITIES = [
    {"key": "score", "label": "模型评分", "hint": "模型读取全部盲评输出，按评分项逐项打分；程序校验范围后确定性计算排名，模型结果直接进入评测记录。"},
    {"key": "judge", "label": "判断", "hint": "检查盲评是否完整、评分与成本是否足以支持选型。"},
    {"key": "explain", "label": "解释", "hint": "解释胜出标签的评分、成本与延迟，不把盲评说成绝对质量。"},
    {"key": "generate", "label": "生成", "hint": "生成可编辑的模型选型备忘与逐标签建议。"},
    {"key": "observe", "label": "观察", "hint": "按已登记工具先查未评分标签，再比成本，最后收口。"},
]

FIELDS = [
    {
        "name": "task",
        "label": "业务任务",
        "type": "text",
        "required": True,
        "placeholder": "写一封退款安抚邮件",
    },
    {
        "name": "brief",
        "label": "业务背景与约束（可选）",
        "type": "textarea",
        "required": False,
        "placeholder": "客户因延迟发货要求退款；语气要真诚、给出处理时限，不承诺额外赔偿。",
    },
    {
        "name": "outputs",
        "label": "模型输出（每行：模型 | 输出）",
        "type": "textarea",
        "required": True,
        "placeholder": "model-alpha | 您好，退款申请已收到……\nmodel-beta | 非常抱歉给您带来不便……",
    },
    {
        "name": "costs",
        "label": "成本与延迟（每行：模型 | 成本USD | 延迟ms）",
        "type": "textarea",
        "required": True,
        "placeholder": "model-alpha | 0.0012 | 850\nmodel-beta | 0.0040 | 1200",
    },
    {
        "name": "rubric",
        "label": "评分项（每行：评分项 | 权重）",
        "type": "textarea",
        "required": True,
        "placeholder": "共情 | 0.4\n清晰 | 0.3\n可执行 | 0.3",
    },
]

ACTIONS = [
    {"value": "score", "label": "保存评分"},
    {"value": "approve", "label": "采用胜出输出"},
    {"value": "archive", "label": "归档评测"},
]

STATUS_LABELS = {
    "awaiting_scores": "待评分",
    "scored": "已评分",
    "approved": "已采用",
    "archived": "已归档",
}

TOOL_SPECS = [
    {"name": "list_unscored", "description": "列出尚未评分的盲评标签", "args": {}},
    {"name": "label_detail", "description": "读取一个盲评标签的文本、成本与评分", "args": {"label": "A-F"}},
    {"name": "cost_compare", "description": "按成本排序盲评标签并给出价差", "args": {}},
    {"name": "finish", "description": "结束观察并给出盲评结论", "args": {}},
]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def digest(value: Any) -> str:
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def snapshot(result: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "task",
        "brief",
        "models",
        "blind",
        "rubric",
        "weight_total",
        "ranking",
        "winner",
        "winner_label",
        "margin",
        "status",
    )
    return {key: result.get(key) for key in keys}


def context_digest(items: list[dict[str, Any]]) -> str:
    return digest(
        [
            {"id": item.get("id", ""), "version": int(item.get("version") or 0), "run": snapshot(item["result"])}
            for item in sorted(items, key=lambda value: value.get("id", ""))
        ]
    )


def public_context(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "count": len(items),
        "runs": [
            {
                "id": item.get("id", ""),
                "version": int(item.get("version") or 0),
                "task": item["result"].get("task", ""),
                "status": item["result"].get("status", ""),
                "summary": item["result"].get("summary", ""),
            }
            for item in items[:50]
        ],
        "truncated": len(items) > 50,
    }


def _text(value: Any, label: str, limit: int, *, required: bool = True) -> str:
    text = str(value or "").strip()
    if required and not text:
        raise ValueError(f"{label}不能为空")
    if len(text) > limit:
        raise ValueError(f"{label}不能超过 {limit} 字")
    return text


def _number(value: Any, label: str, low: float, high: float) -> float:
    try:
        parsed = float(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}必须是数字") from exc
    if not math.isfinite(parsed):
        raise ValueError(f"{label}必须是有限数字，不能为 NaN 或 Infinity")
    if parsed < low or parsed > high:
        raise ValueError(f"{label}必须在 {low:g} 到 {high:g} 之间")
    return parsed


def _score(value: Any, label: str) -> float:
    parsed = _number(value, label, 0, 5)
    if abs(parsed * 2 - round(parsed * 2)) > 1e-9:
        raise ValueError(f"{label}必须是 0 到 5 之间的 0.5 步长")
    return round(parsed, 1)


def _outputs(raw: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for line_no, line in enumerate(str(raw or "").splitlines(), start=1):
        if not line.strip():
            continue
        if "|" not in line:
            raise ValueError(f"输出第 {line_no} 行必须使用 模型 | 输出")
        name, text = (part.strip() for part in line.split("|", 1))
        name = _text(name, f"输出第 {line_no} 行模型名", 80)
        if name in seen:
            raise ValueError(f"模型名重复：{name}")
        text = _text(text, f"输出第 {line_no} 行文本", 8000)
        seen.add(name)
        rows.append({"name": name, "text": text})
    if len(rows) < MIN_OUTPUTS:
        raise ValueError(f"至少需要 {MIN_OUTPUTS} 条模型输出")
    if len(rows) > MAX_OUTPUTS:
        raise ValueError(f"最多支持 {MAX_OUTPUTS} 条模型输出")
    return rows


def _costs(raw: Any, models: list[dict[str, Any]]) -> list[dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for line_no, line in enumerate(str(raw or "").splitlines(), start=1):
        if not line.strip():
            continue
        parts = [part.strip() for part in line.split("|")]
        if len(parts) != 3:
            raise ValueError(f"成本第 {line_no} 行格式必须为 模型 | 成本USD | 延迟ms")
        name = _text(parts[0], f"成本第 {line_no} 行模型名", 80)
        if name in found:
            raise ValueError(f"成本表模型重复：{name}")
        cost = round(_number(parts[1], f"{name} 成本", 0, 100), 6)
        latency = int(_number(parts[2], f"{name} 延迟", 1, 600000))
        found[name] = {"name": name, "cost": cost, "latency": latency}
    known = {model["name"] for model in models}
    missing = [model["name"] for model in models if model["name"] not in found]
    if missing:
        raise ValueError("成本表缺少模型：" + "、".join(missing))
    extra = [name for name in found if name not in known]
    if extra:
        raise ValueError("成本表包含未输出的模型：" + "、".join(extra))
    return [found[model["name"]] for model in models]


def _rubric(raw: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for line_no, line in enumerate(str(raw or "").splitlines(), start=1):
        if not line.strip():
            continue
        parts = [part.strip() for part in line.split("|")]
        if len(parts) != 2:
            raise ValueError(f"评分项第 {line_no} 行必须为 评分项 | 权重")
        name = _text(parts[0], f"评分项第 {line_no} 行名称", 40)
        if name in seen:
            raise ValueError(f"评分项重复：{name}")
        weight = _number(parts[1], f"{name} 权重", 0.0001, 1000)
        seen.add(name)
        rows.append({"name": name, "input_weight": weight})
    if not rows:
        raise ValueError("至少需要一个评分项")
    if len(rows) > 8:
        raise ValueError("最多支持 8 个评分项")
    total = sum(float(row["input_weight"]) for row in rows)
    for row in rows:
        row["weight"] = round(float(row["input_weight"]) / total, 6)
    return rows


def _weight_total(result: dict[str, Any]) -> float:
    return round(sum(float(item.get("weight") or 0) for item in result.get("rubric", [])), 6)


def checks(result: dict[str, Any]) -> list[dict[str, Any]]:
    blind = result.get("blind", [])
    rubric = result.get("rubric", [])
    models = result.get("models", [])
    labels = [item.get("label", "") for item in blind]
    expected = list(LABELS[: len(blind)])
    total = _weight_total(result)
    ranking = result.get("ranking", [])
    ranking_labels = {item.get("label") for item in ranking}
    coverage = bool(ranking) and ranking_labels == set(labels)
    for item in ranking:
        if coverage and set(item.get("criteria", {})) != {row["name"] for row in rubric}:
            coverage = False
            break
    return [
        {
            "id": "outputs",
            "label": "输出数量与标签",
            "ok": MIN_OUTPUTS <= len(blind) <= MAX_OUTPUTS and labels == expected,
            "detail": f"{len(blind)} 条输出，标签 {''.join(labels) or '无'}",
        },
        {
            "id": "models",
            "label": "模型与成本唯一对应",
            "ok": bool(models) and len({row['name'] for row in models}) == len(models),
            "detail": f"{len(models)} 个模型，成本与延迟已绑定",
        },
        {
            "id": "rubric",
            "label": "评分项权重归一化",
            "ok": bool(rubric) and abs(total - 1.0) <= 1e-6,
            "detail": f"{len(rubric)} 个评分项，权重和 {total:.3f}",
        },
        {
            "id": "coverage",
            "label": "全部标签与评分项已评分",
            "ok": coverage,
            "detail": (
                f"{len(ranking)} 条评分，覆盖 {len(labels)} 个标签"
                if coverage
                else "尚未完成评分"
            ),
        },
    ]


def create(p: dict[str, Any], existing: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    del existing
    task = _text(p.get("task"), "业务任务", 160)
    brief = _text(p.get("brief", ""), "业务背景", 1200, required=False)
    models = _outputs(p.get("outputs", ""))
    costs = _costs(p.get("costs", ""), models)
    cost_by_name = {item["name"]: item for item in costs}
    for model in models:
        model["cost"] = cost_by_name[model["name"]]["cost"]
        model["latency"] = cost_by_name[model["name"]]["latency"]
    rubric = _rubric(p.get("rubric", ""))
    blind = [
        {"label": LABELS[index], "text": model["text"]}
        for index, model in enumerate(models)
    ]
    result: dict[str, Any] = {
        "task": task,
        "brief": brief,
        "models": models,
        "blind": blind,
        "rubric": rubric,
        "weight_total": _weight_total({"rubric": rubric}),
        "ranking": [],
        "winner": "",
        "winner_label": "",
        "margin": 0.0,
        "status": "awaiting_scores",
        "summary": f"{task}：{len(blind)} 条输出待盲评",
        "decision_reason": "已建立盲评，模型名在评分前不进入盲评区。",
        "request_id": uuid.uuid4().hex[:12],
        "decided_at": now_iso(),
        "history": [],
    }
    result["checks"] = checks(result)
    return result


def _parse_scores(raw: Any, rubric: list[dict[str, Any]], labels: set[str]) -> dict[str, dict[str, float]]:
    criteria_names = [row["name"] for row in rubric]
    scores: dict[str, dict[str, float]] = {}
    for line_no, line in enumerate(str(raw or "").splitlines(), start=1):
        if not line.strip():
            continue
        if "|" not in line:
            if "=" not in line:
                raise ValueError(f"评分第 {line_no} 行必须使用 标签 | 评分项=分数")
            label, value = line.split("=", 1)
            label = label.strip().upper()
            if label not in labels:
                raise ValueError(f"评分标签不存在：{label}")
            if label in scores:
                raise ValueError(f"评分标签重复：{label}")
            score = _score(value, f"{label} 分数")
            scores[label] = {name: score for name in criteria_names}
            continue
        parts = [part.strip() for part in line.split("|")]
        label = parts[0].upper()
        if label not in labels:
            raise ValueError(f"评分标签不存在：{label}")
        if label in scores:
            raise ValueError(f"评分标签重复：{label}")
        pairs = []
        for part in parts[1:]:
            pairs.extend(piece.strip() for piece in re.split(r"[,，;；]", part) if piece.strip())
        if len(pairs) == 1 and "=" not in pairs[0] and ":" not in pairs[0]:
            score = _score(pairs[0], f"{label} 分数")
            scores[label] = {name: score for name in criteria_names}
            continue
        values: dict[str, float] = {}
        for pair in pairs:
            match = re.match(r"^(.+?)\s*[=:]\s*(.+)$", pair)
            if not match:
                raise ValueError(f"评分第 {line_no} 行格式应为 评分项=分数")
            key, value = match.group(1).strip(), match.group(2).strip()
            if key not in criteria_names:
                raise ValueError(f"评分项不存在：{key}")
            if key in values:
                raise ValueError(f"评分项重复：{key}")
            values[key] = _score(value, f"{label} 的 {key}")
        missing = [name for name in criteria_names if name not in values]
        if missing:
            raise ValueError(f"{label} 缺少评分项：" + "、".join(missing))
        scores[label] = values
    missing_labels = [label for label in LABELS[: len(labels)] if label not in scores]
    if missing_labels:
        raise ValueError("缺少评分标签：" + "、".join(missing_labels))
    return scores


def _commit_scores(
    result: dict[str, Any],
    parsed: dict[str, dict[str, float]],
    *,
    scored_by: str,
    source: str,
    raw: str,
    notes: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Deterministically rank a validated score set. Both model and manual paths call this."""
    if source not in {"model", "manual"}:
        raise ValueError("评分来源无效")
    ranking: list[dict[str, Any]] = []
    for index, model in enumerate(result.get("models", [])):
        label = LABELS[index]
        criteria = parsed[label]
        score = round(sum(criteria[row["name"]] * float(row["weight"]) for row in result["rubric"]), 3)
        ranking.append(
            {
                "label": label,
                "model": model["name"],
                "criteria": criteria,
                "score": score,
                "cost": model["cost"],
                "latency": model["latency"],
            }
        )
    ranking.sort(key=lambda item: (-item["score"], item["cost"], item["latency"], item["label"]))
    winner = ranking[0]
    runner_up = ranking[1] if len(ranking) > 1 else None
    history = list(result.get("history") or [])
    if result.get("ranking"):
        history = history[-9:] + [
            {
                "at": result.get("scored_at", result.get("decided_at", "")),
                "winner": result.get("winner", ""),
                "winner_label": result.get("winner_label", ""),
                "status": result.get("status", ""),
                "score_source": result.get("score_source", ""),
            }
        ]
    result["ranking"] = ranking
    result["winner"] = winner["model"]
    result["winner_label"] = winner["label"]
    result["margin"] = round(winner["score"] - runner_up["score"], 3) if runner_up else 0.0
    result["status"] = "scored"
    result["scored_at"] = now_iso()
    result["scored_by"] = scored_by[:120]
    result["score_source"] = source
    result["scores_raw"] = raw[:8000]
    result["score_notes"] = {key: str(value)[:500] for key, value in (notes or {}).items()}
    source_label = "模型" if source == "model" else "手工"
    result["decision_reason"] = (
        f"{winner['label']} 以 {winner['score']:.3f} 分胜出（{source_label}评分）；同分时先比成本，再比延迟。"
        if runner_up
        else f"只有 {winner['label']} 一条评分（{source_label}）。"
    )
    result["summary"] = f"{result['task']}：{winner['label']} 胜出（{winner['score']:.3f} 分，{source_label}评分）"
    result["history"] = history
    result.pop("approved_by", None)
    result.pop("approved_at", None)
    result["checks"] = checks(result)
    return result


def parse_model_scores(value: Any, rubric: list[dict[str, Any]], labels: set[str]) -> dict[str, dict[str, float]]:
    """Validate the model's structured score object before it can touch the record."""
    rows = value.get("scores") if isinstance(value, dict) else None
    if not isinstance(rows, list):
        raise ValueError("模型评分 scores 必须是数组")
    parsed: dict[str, dict[str, float]] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("模型评分项必须是对象")
        label = str(row.get("label", "")).strip().upper()
        if label not in labels:
            raise ValueError(f"模型评分标签不存在：{label}")
        if label in parsed:
            raise ValueError(f"模型评分标签重复：{label}")
        criteria = row.get("criteria")
        if not isinstance(criteria, dict):
            raise ValueError(f"{label} 的 criteria 必须是对象")
        expected = {item["name"] for item in rubric}
        if set(criteria) != expected:
            raise ValueError(f"{label} 的评分项必须完整且不能多出未知项")
        parsed[label] = {name: _score(criteria[name], f"{label}.{name}") for name in expected}
    missing = labels - set(parsed)
    if missing:
        raise ValueError("模型缺少评分标签：" + "、".join(sorted(missing)))
    return parsed


def apply_model_scores(result: dict[str, Any], value: dict[str, Any], scored_by_model: str) -> dict[str, Any]:
    labels = {item["label"] for item in result.get("blind", [])}
    parsed = parse_model_scores(value, result.get("rubric", []), labels)
    notes = {
        str(row.get("label", "")).upper(): str(row.get("note", ""))
        for row in value.get("scores", [])
        if isinstance(row, dict)
    }
    return _commit_scores(
        result,
        parsed,
        scored_by=scored_by_model or "unknown",
        source="model",
        raw=json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False),
        notes=notes,
    )


def act(record: dict[str, Any], action: str, form: dict[str, Any] | None = None) -> dict[str, Any]:
    form = form or {}
    result = dict(record["result"])
    if action == "score":
        labels = {item["label"] for item in result.get("blind", [])}
        parsed = _parse_scores(form.get("scores", ""), result.get("rubric", []), labels)
        return _commit_scores(
            result,
            parsed,
            scored_by=_text(form.get("note", ""), "评分人", 120, required=False) or "本机评审人",
            source="manual",
            raw=str(form.get("scores", "")),
        )
    if action == "approve":
        if not result.get("ranking") or not result.get("winner"):
            raise ValueError("尚未完成评分，不能采用")
        result["status"] = "approved"
        result["approved_by"] = _text(form.get("note", ""), "采用人", 120, required=False) or "本机评审人"
        result["approved_at"] = now_iso()
        source_label = "模型" if result.get("score_source") == "model" else "手工"
        result["summary"] = f"{result['task']}：已采用 {result['winner_label']}（{result['winner']}，{source_label}评分）"
        result["checks"] = checks(result)
        return result
    if action == "archive":
        result["status"] = "archived"
        result["archived_at"] = now_iso()
        result["summary"] = f"{result['task']}：已归档"
        return result
    raise ValueError("未知操作")


def _label_cost(result: dict[str, Any], label: str) -> dict[str, Any]:
    for index, model in enumerate(result.get("models", [])):
        if LABELS[index] == label:
            return {"label": label, "cost": model["cost"], "latency": model["latency"]}
    raise ValueError(f"标签不存在：{label}")


def _ranked(result: dict[str, Any], label: str) -> dict[str, Any] | None:
    return next((item for item in result.get("ranking", []) if item["label"] == label), None)


def run_tool(item: dict[str, Any], name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    result = item["result"]
    args = args or {}
    ranking_labels = {row["label"] for row in result.get("ranking", [])}
    if name == "list_unscored":
        rows = [
            {"label": row["label"], "chars": len(row.get("text", ""))}
            for row in result.get("blind", [])
            if row["label"] not in ranking_labels
        ]
        return {"summary": f"{len(rows)} 个标签未评分", "labels": rows}
    if name == "label_detail":
        label = str(args.get("label", "")).strip().upper()
        blind = next((row for row in result.get("blind", []) if row["label"] == label), None)
        if not blind:
            raise ValueError(f"标签不存在：{label}")
        ranked = _ranked(result, label)
        detail: dict[str, Any] = {
            "label": label,
            "text": blind["text"],
            "scored": bool(ranked),
            "cost": _label_cost(result, label)["cost"],
            "latency": _label_cost(result, label)["latency"],
        }
        if ranked:
            detail["score"] = ranked["score"]
            detail["criteria"] = ranked["criteria"]
        return {"label": detail}
    if name == "cost_compare":
        rows = sorted(
            [_label_cost(result, row["label"]) for row in result.get("blind", [])],
            key=lambda row: (row["cost"], row["latency"], row["label"]),
        )
        gaps = [
            {"label": row["label"], "gap_to_cheapest": round(row["cost"] - rows[0]["cost"], 6)}
            for row in rows[1:]
        ]
        return {"summary": f"{len(rows)} 个标签按成本排序", "labels": rows, "gaps": gaps}
    if name == "finish":
        return {
            "summary": result.get("summary", ""),
            "status": result.get("status", ""),
            "winner": result.get("winner", "") if result.get("ranking") else "",
            "winner_label": result.get("winner_label", ""),
        }
    raise ValueError(f"未登记工具：{name}")


def local_output(capability: str, item: dict[str, Any]) -> dict[str, Any]:
    if capability == "score":
        raise ValueError("模型评分不可用：未配置 BYOK。请使用手工评分并保留 manual 标记，不能用本地规则冒充模型评分。")
    result = item["result"]
    blind = result.get("blind", [])
    ranking = result.get("ranking", [])
    rubric = result.get("rubric", [])
    winner = ranking[0] if ranking else None
    if capability == "judge":
        scored = bool(ranking)
        verdict = "blocked" if len(blind) < MIN_OUTPUTS else "usable" if scored and float(result.get("margin") or 0) >= 0.3 else "needs_tuning"
        risk = "high" if verdict == "blocked" else "medium" if verdict == "needs_tuning" else "low"
        findings = []
        for row in blind:
            ranked = _ranked(result, row["label"])
            if ranked:
                findings.append(
                    {
                        "qid": row["label"],
                        "finding": f"{row['label']} 得分 {ranked['score']:.3f}，成本 ${ranked['cost']:.6f}，延迟 {ranked['latency']}ms。",
                    }
                )
            else:
                findings.append({"qid": row["label"], "finding": f"{row['label']} 尚未评分，盲评区只展示文本。"})
        missing = [row["label"] for row in blind if not _ranked(result, row["label"])]
        return {
            "verdict": verdict,
            "risk": risk,
            "confidence": 0.9 if scored else 0.7,
            "findings": findings,
            "missing": missing,
            "next_action": "补全全部标签与评分项的分数后，再讨论采用。" if missing else "复核胜出差距与成本，再决定是否采用。",
            "provider": "local",
        }
    if capability == "explain":
        if not winner:
            body = (
                f"当前有 {len(blind)} 条盲评输出，评分项为 "
                + "、".join(f"{row['name']} {float(row['weight']):.2f}" for row in rubric)
                + "。尚未评分，因此不能给出胜出模型。"
            )
            title = f"{result['task']} 的盲评解释"
        else:
            body = (
                f"{result['task']} 中 {winner['label']}（{winner['model']}）以 {winner['score']:.3f} 分胜出，"
                f"成本 ${winner['cost']:.6f}、延迟 {winner['latency']}ms。"
                f"与第二名差距 {float(result.get('margin') or 0):.3f} 分。"
                "评分只覆盖当前评分项与这批输出，不代表模型在其它任务上的稳定质量。"
            )
            title = f"{result['task']}：{winner['label']} 胜出"
        return {
            "title": title,
            "body": body,
            "citations": [row["label"] for row in ranking[:3]],
            "uncertainties": ["评分来自本机评审人，存在主观性。", "成本与延迟为人工输入，不是供应商实时账单。"],
            "provider": "local",
        }
    if capability == "generate":
        if ranking:
            lines = [
                f"# {result['task']} 选型备忘",
                "",
                f"- 胜出：{winner['label']} / {winner['model']}",
                f"- 加权得分：{winner['score']:.3f} / 5",
                f"- 成本：${winner['cost']:.6f}；延迟：{winner['latency']}ms",
                f"- 与第二名差距：{float(result.get('margin') or 0):.3f}",
                "",
                "## 排名",
            ]
            lines += [
                f"{index + 1}. {row['label']} / {row['model']}：{row['score']:.3f} 分，${row['cost']:.6f}，{row['latency']}ms"
                for index, row in enumerate(ranking)
            ]
            lines += ["", "上线前请用真实业务样本复核评分，并保留第二名作为备选。"]
            suggestions = [
                {"qid": row["label"], "suggestion": f"复核 {row['model']} 的 ${row['cost']:.6f} 成本与 {row['latency']}ms 延迟。"}
                for row in ranking[:6]
            ]
            title = f"{result['task']} 选型备忘"
        else:
            lines = [
                f"# {result['task']} 盲评计划",
                "",
                "- 状态：待评分",
                "- 评分项：" + "、".join(f"{row['name']}（{float(row['weight']):.2f}）" for row in rubric),
                "- 下一步：按标签逐项打分，全部标签完成后才揭示模型名。",
            ]
            suggestions = [{"qid": row["label"], "suggestion": f"为 {row['label']} 录入全部评分项。"} for row in blind]
            title = f"{result['task']} 盲评计划"
        return {
            "title": title,
            "body": "\n".join(lines),
            "suggestions": suggestions,
            "editable": True,
            "provider": "local",
        }
    if capability == "observe":
        steps = []
        unscored = run_tool(item, "list_unscored", {})
        if unscored["labels"]:
            steps.append({"tool": "list_unscored", "args": {}, "result": unscored})
        steps.append({"tool": "cost_compare", "args": {}, "result": run_tool(item, "cost_compare", {})})
        steps.append({"tool": "finish", "args": {}, "result": run_tool(item, "finish", {})})
        return {
            "title": "观察结论",
            "summary": steps[-1]["result"]["summary"],
            "status": result.get("status", "awaiting_scores"),
            "steps": steps,
            "provider": "local",
        }
    raise ValueError("未知模型能力")


def demo() -> dict[str, Any]:
    payload = {
        "task": "写一封退款安抚邮件",
        "brief": "客户因延迟发货要求退款；语气真诚，给出处理时限，不承诺额外赔偿。",
        "outputs": (
            "model-alpha | 您好，退款申请已收到，我们会在 3 个工作日内完成处理。\n"
            "model-beta | 非常抱歉这次延误给您带来不便。退款申请已受理，我们会在 3 个工作日内完成，并在处理后短信告知您。\n"
            "model-gamma | 您的退款已进入审核，请耐心等待。"
        ),
        "costs": "model-alpha | 0.0012 | 850\nmodel-beta | 0.0040 | 1200\nmodel-gamma | 0.0008 | 600",
        "rubric": "共情 | 0.4\n清晰 | 0.3\n可执行 | 0.3",
    }
    created = create(payload)
    scored = act(
        {"result": created, "payload": payload},
        "score",
        {
            "scores": (
                "A | 共情=3.5 | 清晰=4.5 | 可执行=4\n"
                "B | 共情=5 | 清晰=4.5 | 可执行=4.5\n"
                "C | 共情=2 | 清晰=3 | 可执行=2.5"
            )
        },
    )
    return {"created": created, "scored": scored}
