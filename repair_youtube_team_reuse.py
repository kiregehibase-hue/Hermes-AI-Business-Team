"""Reuse an existing identical team blueprint when registering another workflow."""
from connect_youtube_stages import update, once

def repair(text, n):
    old = '        agents, progress = self.master.create_business_from_blueprint('
    addition = [
        '        existing = self.master.store.get_team_blueprint(blueprint.team_id)',
        '        if existing is not None:',
        '            if existing != blueprint:',
        '                raise ValueError("Existing team blueprint differs; refusing replacement.")',
        '            agents = blueprint.to_agent_definitions()',
        '            registered = {agent.agent_id: agent for agent in self.master.registry.all()}',
        '            for expected in agents:',
        '                actual = registered.get(expected.agent_id)',
        '                if actual != expected or not actual.enabled:',
        '                    raise ValueError("Existing specialist differs or is disabled: " + expected.agent_id)',
        '            progress = self.master.store.create_business_workflow(',
        '                workflow_id, blueprint.team_id, objective, normalized_stages,',
        '                normalized_specs, request_payload,',
        '            )',
        '        else:',
        '    ' + old.lstrip(),
    ]
    text = once(text, old, n.join(addition))
    start = text.index('            agents, progress = self.master.create_business_from_blueprint(')
    end = text.index(n + n + '        return {', start)
    block = text[start:end].split(n)
    return text[:start] + n.join([block[0]] + ['    ' + line for line in block[1:]]) + text[end:]

if __name__ == "__main__":
    # Use a separate backup because the coordinator has already been repaired.
    from pathlib import Path
    p = Path(__file__).resolve().parent / "src/master/business_coordinator.py"
    raw = p.read_bytes()
    text = raw.decode("utf-8")
    n = "\r\n" if "\r\n" in text else "\n"
    result = repair(text, n)
    backup = p.with_name(p.name + ".before-team-reuse-20261227.bak")
    with backup.open("xb") as f:
        f.write(raw)
    p.write_bytes(result.encode("utf-8"))
    print("Existing team reuse enabled. Original backed up.")
