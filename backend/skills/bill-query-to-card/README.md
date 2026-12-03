# 查账后建卡 Skill

[SKILL.md](SKILL.md) 是注入到账单 Agent 提示词的流程说明。[示例输入](references/example_input.json)展示用户原话、Supervisor 意图和账单查询参数之间的关系。

| 环节 | 封装前 | 封装后 |
| --- | --- | --- |
| 流程维护 | 单笔、批量和分类规则写在 `graph.py` 的 `skill_create` 字符串中。 | 在 `SKILL.md` 按筛选、选工具、分类和确认四步维护，开发示例放在 `references/`。 |
| 选择与加载 | Supervisor 根据动作拼接 Python 中的多个流程片段。 | `bill/create_reimbursement_cards` 选择 `bill-query-to-card`，并复用已有的通用查询与报销规则。构建图时校验 YAML 元数据，运行时按动作注入 Markdown 正文。旧关键词 `skill_create` 也指向同一文件。 |
| 工具执行 | 账单子图调用查询和建卡工具，经确认后执行写入。 | 同一账单子图继续负责工具选择、审批与恢复。真实的参数校验、数据隔离和重复写入保护由现有代码执行。 |

流程正文缓存在当前进程里，修改后重启后端生效。Docker 构建时会把 `skills/` 复制进镜像。
