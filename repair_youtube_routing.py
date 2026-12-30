"""Repair YouTube workflow routing and research result validation."""
from connect_youtube_stages import update, once

def coordinator(text, n):
    a = '        return youtube_validate_research(parsed_result, topic)'
    b = n.join([
        '        if isinstance(parsed_result, dict) and parsed_result.get("status") == "plan_created":',
        '            if (parsed_result.get("workflow") != "youtube_content"',
        '                    or parsed_result.get("topic") != topic',
        '                    or "research_brief" not in parsed_result.get("completed_stages", [])):',
        '                raise ValueError("YouTube research plan identity is invalid.")',
        '            parsed_result = parsed_result.get("research_brief")',
        a,
    ])
    text = once(text, a, b)
    a = '        payload = workflow.get("request_payload")'
    # Restrict the replacement to the task-description method.
    start = text.index("    def _build_task_description(")
    prefix, tail = text[:start], text[start:]
    b = n.join([
        '        if spec.get("required_capabilities") == ["youtube:production"]:',
        '            payload = workflow.get("request_payload")',
        '            if (not isinstance(payload, dict) or type(payload.get("schema_version")) is not int',
        '                    or payload.get("schema_version") != 1 or payload.get("workflow") != "youtube_production"',
        '                    or not isinstance(payload.get("topic"), str) or not payload["topic"].strip()):',
        '                raise YouTubeRequestError("Invalid YouTube production request.")',
        '            return spec["instructions"]',
        '',
        a,
    ])
    return prefix + once(tail, a, b)

def cli(text, n):
    start = text.index("def _register_workflow_handlers(")
    end = text.index("\ndef ", start + 5)
    prefix, body, suffix = text[:start], text[start:end], text[end:]
    a = '    for stage in workflow["stages"]:'
    body = once(body, a, '    registered = {}' + n + a)
    a = '        master.register_agent_handler(expected_agent_id, handler)'
    b = n.join([
        '        if expected_agent_id in registered:',
        '            if registered[expected_agent_id] != capabilities:',
        '                raise ValueError("A specialist cannot serve conflicting capability contracts.")',
        '            continue',
        '        master.register_agent_handler(expected_agent_id, handler)',
        '        registered[expected_agent_id] = capabilities',
    ])
    return prefix + once(body, a, b) + suffix

if __name__ == "__main__":
    update("src/master/business_coordinator.py", coordinator)
    update("src/master/cli.py", cli)
    print("YouTube routing and research validation repaired. Originals backed up.")
