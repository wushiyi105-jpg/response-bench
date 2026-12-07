# Response Bench

退款安抚邮件盲评：把同一业务任务的多条模型输出放到同一张盲评表上，评分前隐藏模型名，评分后结合评分、成本与延迟给出可解释的选型。

## 当前切片（0.2.1）

- 完整多页工作台：落地页、工作台、盲评列表、新建、详情、AI 记录、运行详情、待确认、设置、帮助、导出。
- 领域流程：录入多模型输出/成本/评分项 → 盲评标签 A/B/C → 逐评分项打分 → 加权排名 → 采用/归档/重评。
- 评分前盲评区只展示标签与文本；模型名、成本、延迟在评分提交后揭示。
- 五项模型能力：模型评分、判断、解释、生成、工具观察（`list_unscored → cost_compare → finish`，最多 4 步）。
- BYOK：AES-GCM 保存 Key，预览后逐次确认；请求/配置/发送/评测集摘要与记录版本绑定；配置漂移返回 409。
- 迁移：schema 3，`records` 增加版本与更新时间，新增 `settings`、`ai_runs`、`ai_pending`。
- 预算：按 UTC 日期统计 BYOK 尝试次数，达到每日上限后拒绝新确认。
- 导出：JSON 包含评测、排名、运行记录与边界说明；未评分时导出不包含模型名。
- 证据：合成 OpenAI 兼容 HTTP、Playwright 多页截图、manifest、JUnit、wheel。

## 运行

```bash
python -m app.cli demo
python -m app.cli serve --port 8080
```

存储默认 `data/app.db`，可用 `--db` 或 `APP_DB` 指定。

## 测试

```bash
python -m pytest tests -q
```

CI 还包含 Ruff、双 Python 版本测试、wheel 构建与 Playwright 证据 job。

## 边界

当前是单机单用户工作台，不做多租户认证、权限隔离、真实账单对账、供应商 SLA 保证或屏幕阅读器全量验收。评分与成本/延迟均来自人工输入；排名只对当前这批输出与这套评分项成立，不代表模型整体能力。BYOK 只允许合成 HTTP 证据与用户显式配置的端点，不附带真实 Key。

作者：大钊 · GitHub @wushiyi105-jpg · 17382987315
