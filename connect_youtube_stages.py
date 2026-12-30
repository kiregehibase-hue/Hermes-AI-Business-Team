"""Connect the local YouTube QA and original artwork stages with backups."""
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parent

def update(name, transform):
    path = ROOT / name
    raw = path.read_bytes()
    original = raw.decode("utf-8")
    newline = "\r\n" if "\r\n" in original else "\n"
    changed = transform(original, newline)
    if changed == original:
        raise RuntimeError("No change: " + name)
    backup = path.with_name(path.name + ".before-youtube-qa-20261227.bak")
    if backup.exists():
        if backup.read_bytes() != raw:
            raise RuntimeError("Existing backup differs: " + str(backup))
    else:
        with backup.open("xb") as stream:
            stream.write(raw)
    path.write_bytes(changed.encode("utf-8"))

def once(text, anchor, replacement):
    if text.count(anchor) != 1:
        raise RuntimeError("Unexpected anchor: " + anchor)
    return text.replace(anchor, replacement, 1)

def worker(text, n):
    anchor = "    def workflow_stage_checkpoint(self, stage_name):"
    addition = [
        "    def workflow_stage_names(self):",
        '        """Return persisted stage order under the current task lease."""',
        "        binding = self.workflow_binding()",
        "        if not isinstance(binding, dict):",
        "            return None",
        "        self.renew()",
        '        workflow = self._store.get_business_workflow(binding.get("workflow_id"))',
        "        if not isinstance(workflow, dict):",
        "            return None",
        '        stages = workflow.get("stages")',
        '        mappings = workflow.get("stage_task_ids")',
        '        if (workflow.get("workflow_id") != binding.get("workflow_id")',
        "                or not isinstance(stages, list) or not all(isinstance(s, str) for s in stages)",
        "                or not isinstance(mappings, dict)",
        '                or mappings.get(binding.get("stage")) != self.task_id):',
        "            return None",
        "        return tuple(stages)", "", "",
    ]
    return once(text, anchor, n.join(addition) + anchor)

def production(text, n):
    anchor = '        if stage == "thumbnail_plan":'
    addition = [
        '        if stage == "quality_assurance":',
        "            from integrations.youtube_quality_assurance import execute_quality_assurance",
        "            return execute_quality_assurance(task, context, expected_workflow_id)",
        "", "",
    ]
    return once(text, anchor, n.join(addition) + anchor)

def thumbnail(text, n):
    anchor = "def execute_thumbnail_stage(task, context, workflow_id):"
    if text.count(anchor) != 1:
        raise RuntimeError("Thumbnail entry point missing.")
    return text[:text.index(anchor)] + n.join([
        anchor,
        '    if not callable(getattr(context, "workflow_stage_checkpoint", None)):',
        "        raise production.YouTubeProductionError(",
        '            "Thumbnail production requires workflow-specific original artwork and originality verification."',
        "        )",
        "    from integrations.youtube_thumbnail_original import execute_original_thumbnail",
        "    return execute_original_thumbnail(task, context, workflow_id)", "", "",
    ])

if __name__ == "__main__":
    update("src/orchestration/worker_runner.py", worker)
    update("src/integrations/youtube_production.py", production)
    update("src/integrations/youtube_thumbnail.py", thumbnail)
    print("Connected YouTube production stages. Original files backed up.")
