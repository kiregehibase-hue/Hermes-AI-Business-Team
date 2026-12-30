# Architecture overview

## Orchestration model

The MasterAgent acts as the Chief Business Orchestrator. It coordinates specialist teams and business workflows, while task execution and state transitions are handled by dedicated orchestration components.

## Specialist teams

| Team ID | Responsibility |
|---|---|
| `business_research` | Market, customer, competitor, and opportunity research |
| `product_development` | Product concepts and development workflows |
| `youtube_content` | YouTube content workflow coordination |
| `marketing_and_sales` | Marketing and sales workflow support |
| `automation_and_delivery` | Automation and delivery workflows |
| `finance_and_analytics` | Financial analysis and business metrics |
| `quality_assurance` | Quality checks and acceptance criteria |

## Task and workflow state

The project uses SQLite-backed persistence for orchestration data, including tasks, leases, checkpoints, approvals, events, teams, agents, blueprints, and business workflows.

Task leases are used to coordinate ownership of assigned work. Lease-fenced completion and failure operations help prevent stale workers from changing task state after their lease has expired. Recovery logic supports expired leases and workflow-stage tasks.

Business workflow stages are represented as task-bound work. Workflow contracts and checkpoints help make progress inspectable and recoverable.

## Planning

Business planning uses an injected plan generator. The NVIDIA-backed generator is one configured implementation. Generated plans and specialist deliverables are treated as AI-generated and unverified until independently checked against suitable evidence.

## Skill lifecycle

The skill system separates discovery from trust and execution:

1. Discover skills from configured roots.
2. Evaluate metadata, provenance, licensing, platform compatibility, dependencies, security, duplication, capability fit, and business value.
3. Recommend skills or flag them for review.
4. Require explicit approval and integrity checks before eligible skills can be loaded.

A discovered skill is not automatically trusted, approved, or executable. Evaluation results can change as evidence and review become available.

## Approval boundaries

Sensitive external actions remain controlled by approval policies. The project configuration includes approval gates for spending, external messages, deleting files, production changes, and publishing. A narrow authorization for publishing qualifying finished videos to the connected YouTube channel must not be generalized to other platforms or action types.

## Design principles

- Persist task state and checkpoints.
- Make execution status inspectable.
- Treat generated output as unverified until validated.
- Separate skill discovery, evaluation, approval, and loading.
- Keep sensitive actions behind explicit authorization.
- Prefer recoverable workflows over opaque long-running execution.
