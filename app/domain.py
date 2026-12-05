TITLE = "Response Bench"
TAGLINE = "把业务任务输出做盲评，结合评分、成本与延迟给出可解释的模型选型。"
KIND = "eval_run"
FIELDS = [
    {"name": "task", "label": "业务任务", "type": "text", "required": True, "placeholder": "写一封退款安抚邮件"},
    {"name": "models", "label": "输出（每行：模型 | 输出）", "type": "textarea", "required": True, "placeholder": "A | 您好...\nB | 尊敬的..."},
    {"name": "costs", "label": "成本（每行：模型 | 成本 | 延迟ms）", "type": "textarea", "required": True, "placeholder": "A | 0.001 | 900"},
    {"name": "rubric", "label": "评分项（每行：项 | 权重）", "type": "textarea", "required": True, "placeholder": "共情 | 0.6\n清晰 | 0.4"},
]
ACTIONS = [{"value": "score", "label": "按盲评结果排名"}]


def _lines(raw, count, label):
    rows = []
    for line in str(raw).splitlines():
        if not line.strip():
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) != count:
            raise ValueError(f"{label}格式错误")
        rows.append(parts)
    if not rows:
        raise ValueError(f"{label}不能为空")
    return rows


def create(p, existing=None):
    outputs = _lines(p.get("models", ""), 2, "输出")
    costs = {row[0]: {"cost": float(row[1]), "latency": int(row[2])} for row in _lines(p.get("costs", ""), 3, "成本")}
    rubric = {row[0]: float(row[1]) for row in _lines(p.get("rubric", ""), 2, "评分项")}
    labels = [chr(65 + i) for i in range(len(outputs))]
    return {
        "task": p.get("task", ""),
        "rubric": rubric,
        "blind": [{"label": labels[i], "text": outputs[i][1], "model": outputs[i][0]} for i in range(len(outputs))],
        "costs": costs,
        "status": "awaiting_scores",
        "summary": f"{p.get('task', '')}: {len(outputs)} 个盲评输出",
    }


def act(record, action, form):
    if action != "score":
        raise ValueError("未知操作")
    scores = {}
    for line in str(form.get("note", "")).splitlines():
        if "=" in line:
            label, value = line.split("=", 1)
            scores[label.strip()] = float(value)
    if not scores:
        raise ValueError("请提供 A=4,B=3 形式的评分")
    result = dict(record["result"])
    ranking = []
    for item in result["blind"]:
        score = scores.get(item["label"], 0)
        weighted = score * sum(result["rubric"].values())
        ranking.append({"model": item["model"], "label": item["label"], "score": score, "weighted": round(weighted, 2), **result["costs"].get(item["model"], {})})
    ranking.sort(key=lambda x: (-x["weighted"], x.get("cost", 0)))
    result["ranking"] = ranking
    result["winner"] = ranking[0]["model"]
    result["status"] = "scored"
    result["summary"] = f"{result['task']}: 胜出 {result['winner']}"
    return result


def demo():
    created = create({"task": "退款安抚邮件", "models": "A | 您好，我们已收到退款申请\nB | 尊敬的客户，非常抱歉", "costs": "A | 0.001 | 900\nB | 0.002 | 1200", "rubric": "共情 | 0.6\n清晰 | 0.4"})
    return {"created": created, "action": act({"result": created}, "score", {"note": "A=4\nB=5"})}
