# 长期目标进度 Skill

Supervisor 识别到 `personal/record_goal_progress` 时加载 [SKILL.md](SKILL.md)。规则命中的口语输入和由模型识别的更新请求使用同一套流程。

[示例输入](references/example_input.json)中的目标 ID 和版本来自该用例的查询结果。运行时由 `find_personal_goals` 返回真实记录，`record_goal_progress` 执行已确认的更新。现有代码核对目标版本、单位、模式及进度变化，并为写入提供幂等保护。

修改流程正文后，重启后端生效。
