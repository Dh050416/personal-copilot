# Agent tools

- `registry.py`: domain factories, registered names, result schemas, approval/cache/permission policies.
- `definitions.py`: immutable `ToolDefinition` metadata contract.
- `context.py`: request-local user identity and idempotency keys shared by graph and tools.
- `builtin/`: packages for billing, cards, schedule, web search, knowledge, memory and personal planning.
- `builtin/web_search/`: reference layout with a tool adapter, local schemas and a service isolated from the agent.

Public construction entry: `from app.tools import build_tools`.
The graph consumes policy collections derived from the same registry definitions. Tool factories and
metadata must match; duplicate names and missing contracts fail during construction, before model execution.

To add a tool, define it in its package with `@tool`, a strict input schema and
`content_and_artifact` output. Return it from the domain factory and include its `ToolDefinition` in `registry.py`.
For a new package, also register its factory in `build_tools`. Keep capability-specific schemas
with the tool and reuse shared schemas from the application. Shared business services live in
`app/services` and graph orchestration lives in `app/agent`.
Frontend renderer registration is separate in `frontend/src/tools/registry.ts`.

This is startup-time registration, not a network service or runtime plugin installation mechanism.

For new tool packages and MCP integrations, see the [directory and contract design](../../../docs/tool-plugin-architecture.md).
