"""Daily Agent 定时任务：用 DeepSeek 完成一件可配置的任务并输出 Markdown 报告。

由 GitHub Actions 的 schedule 触发，密钥从环境变量读取（不要写进代码）。

环境变量：
    MODEL_API_KEY   DeepSeek API Key（必填）
    MODEL_BASE_URL  默认 https://api.deepseek.com
    MODEL_NAME      默认 deepseek-v4-flash
    AGENT_TASK      要 Agent 完成的任务描述（可选，默认给一个示例任务）
"""
import os
import sys
from datetime import datetime, timezone, timedelta

from openai import OpenAI

BASE_URL = os.getenv("MODEL_BASE_URL", "https://api.deepseek.com")
MODEL_NAME = os.getenv("MODEL_NAME", "deepseek-v4-flash")
API_KEY = os.getenv("MODEL_API_KEY")

DEFAULT_TASK = (
    "你是 PersonalCopilot 的日常运维助手。"
    "请基于你对个人记账 Agent 项目的理解，输出一份简短的《每日运维简报》，包含：\n"
    "1. 今天值得关注的 3 个工程改进点\n"
    "2. 一条对 Prompt 或工具链的优化建议\n"
    "要求用 Markdown 格式，简洁、可执行。"
)


def main() -> int:
    if not API_KEY:
        print("::error:: 缺少 MODEL_API_KEY 环境变量", file=sys.stderr)
        return 1

    task = os.getenv("AGENT_TASK", DEFAULT_TASK)
    client = OpenAI(api_key=API_KEY, base_url=BASE_URL)

    print(f"[Agent] 模型={MODEL_NAME} 任务长度={len(task)} 字符")
    resp = client.chat.completions.create(
        model=MODEL_NAME,
        messages=[{"role": "user", "content": task}],
        temperature=0,
    )
    content = resp.choices[0].message.content or ""

    beijing = timezone(timedelta(hours=8))
    now = datetime.now(beijing).strftime("%Y-%m-%d %H:%M")
    report = f"# 每日简报（{now} 北京时间）\n\n> 模型：{MODEL_NAME}\n\n{content}\n"

    out_dir = os.getenv("REPORT_DIR", "reports")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "daily.md")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(report)

    print(f"[Agent] 报告已写入 {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
