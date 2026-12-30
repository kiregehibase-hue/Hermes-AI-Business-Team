from pathlib import Path
p = Path(__file__).resolve().parent / "src/master/business_coordinator.py"
raw = p.read_bytes()
text = raw.decode("utf-8")
n = "\r\n" if "\r\n" in text else "\n"
start = text.index("        agents, progress = self.master.create_business_from_blueprint(")
end = text.index("        return {", start)
replacement = n.join([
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
'            agents, progress = self.master.create_business_from_blueprint(',
'                blueprint=blueprint,',
'                workflow_id=workflow_id,',
'                objective=objective,',
'                stages=normalized_stages,',
'                stage_specs=normalized_specs,',
'                request_payload=request_payload,',
'            )', '', ''
])
result = text[:start] + replacement + text[end:]
compile(result.lstrip("\ufeff"), str(p), "exec")
backup = p.with_name(p.name + ".before-team-reuse-20261227.bak")
with backup.open("xb") as f:
    f.write(raw)
p.write_bytes(result.encode("utf-8"))
print("Existing identical teams can now be reused. Original backed up.")
