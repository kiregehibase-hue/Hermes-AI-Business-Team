# Hermes AI Business Team Maker

**AI-assisted business orchestration through coordinated specialist teams.**

## Mission

Build and operate AI-assisted businesses that generate measurable revenue and cash flow, using structured workflows, evidence-aware decisions, and controlled execution.

## Overview

Hermes AI Business Team Maker is an actively developed Python project for coordinating specialist agents and business workflows. A central **MasterAgent (Chief Business Orchestrator)** coordinates work, tracks tasks, and supports recovery through checkpoints.

## Specialist teams

- Business Research
- Product Development
- YouTube Content
- Marketing and Sales
- Automation and Delivery
- Finance and Analytics
- Quality Assurance

## Business units

The current project configuration includes workstreams for:

- YouTube
- Digital products
- AI services

## Architecture capabilities

The codebase includes development of:

- Master-agent orchestration and specialist team definitions
- Task decomposition, assignment, and execution tracking
- SQLite-backed task, event, checkpoint, approval, and workflow state
- Task leases and recovery of expired work
- Business planning with an injected plan generator
- Skill cataloguing, evaluation, recommendations, and approval-controlled loading
- Workflow-stage contracts and quality checkpoints

See [Architecture](docs/architecture.md) for a concise overview and [Development status](docs/development-status.md) for implementation boundaries.

## Safety and trust

Sensitive operations are approval-gated. The configured approval categories include spending, external messages, file deletion, production changes, and publishing. A specific YouTube publishing authorization does not grant permission for other platforms or unrelated external actions.

AI-generated plans and deliverables are not automatically verified evidence. Skills discovered from external sources are treated as untrusted until reviewed and approved. Discovery does not imply permission to load or execute a skill.

## Technology

- Python
- SQLite
- NVIDIA API integration for AI-assisted business planning
- Windows / PowerShell development workflow

The project aims to use free and open-source resources where possible. Any external dependency or integration should be reviewed for licence, security, maintenance, dependencies, and hardware requirements before adoption.

## Development status

**Under active development — not represented as production-ready.**

The repository documents the project and its intended architecture. Actual capabilities, integrations, and test coverage should be confirmed against the current source before deployment. No revenue, business outcome, or autonomous operation is guaranteed.

## Local project

The original Windows development workspace is maintained separately from this GitHub documentation repository.

## Contributions and security

Do not submit API keys, tokens, passwords, private configuration, personal data, or production credentials. Report suspected security issues privately to the repository owner rather than publishing exploit details.
