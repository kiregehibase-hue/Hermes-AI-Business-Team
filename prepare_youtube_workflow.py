"""Prepare a new YouTube workflow spec from an existing request without changing state."""
import argparse
import json
import sqlite3
from pathlib import Path

from teams.youtube_content import parse_request, validate_research_result

ROOT = Path(__file__).resolve().parent
DB = ROOT / "state" / "tasks.db"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=("research", "production"))
    parser.add_argument("--source-workflow", required=True)
    parser.add_argument("--workflow-id", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--source-video")
    parser.add_argument("--longform-video")
    parser.add_argument("--subtitles")
    args = parser.parse_args()
    with sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True) as c:
        if c.execute("SELECT 1 FROM business_workflows WHERE workflow_id=?", (args.workflow_id,)).fetchone():
            raise ValueError("Workflow ID already exists.")
        row = c.execute("SELECT team_id,stage_task_ids_json,stage_progress_json,request_payload_json FROM business_workflows WHERE workflow_id=?",
                        (args.source_workflow,)).fetchone()
        if not row or row[0] != "youtube_content":
            raise ValueError("Source must be a YouTube research workflow.")
        ids, progress, original = map(json.loads, row[1:])
        task_id = ids.get("research_brief")
        task = c.execute("SELECT description,status FROM tasks WHERE task_id=?", (task_id,)).fetchone()
        if not task:
            raise ValueError("Source research task is missing.")
        request = parse_request(task[0])
        if request["topic"] != original.get("topic"):
            raise ValueError("Source task topic does not match workflow.")
        blueprint = json.loads(c.execute("SELECT blueprint_json FROM team_blueprints WHERE team_id='youtube_content'").fetchone()[0])
        if args.kind == "research":
            stages = ["research_brief"]
            specs = {"research_brief": {"role_id": "research", "title": "Research video topic",
                     "instructions": "Collect bounded source evidence for the requested topic.",
                     "required_capabilities": ["team:youtube_content"], "max_retries": 1}}
            payload = request
        else:
            if task[1] != "completed" or progress.get("research_brief") != "completed":
                raise ValueError("Source research must be completed and reconciled.")
            checkpoint = c.execute("SELECT payload FROM task_checkpoints WHERE task_id=? ORDER BY checkpoint_number DESC LIMIT 1",
                                   (task_id,)).fetchone()
            p = json.loads(checkpoint[0]) if checkpoint else {}
            if p.get("task_id") != task_id or "research_brief" not in p.get("completed_stages", []):
                raise ValueError("Research checkpoint identity is invalid.")
            validate_research_result(p.get("research_result"), request["topic"])
            stages = ["script", "script_analysis", "script_revision", "script_reanalysis", "seo"]
            payload = {"schema_version": 1, "workflow": "youtube_production", "topic": request["topic"],
                       "target_duration_minutes": request["target_duration_minutes"],
                       "output_language": request["output_language"],
                       "research_handoff": {"source_workflow_id": args.source_workflow, "source_task_id": task_id}}
            if args.source_video:
                stages += ["source_video_validation", "highlight_analysis", "shorts_production"]
                payload["source_video"] = {"path": args.source_video}
            if bool(args.longform_video) != bool(args.subtitles):
                raise ValueError("Long-form video and subtitles must be supplied together.")
            if args.longform_video:
                import hashlib
                project = (Path.home() / "HermesResearch" / "youtube-viral-bot").resolve(strict=True)
                assets = {}
                for key, relative, suffix in (("video", args.longform_video, ".mp4"), ("subtitle", args.subtitles, ".srt")):
                    rel = Path(relative)
                    if rel.is_absolute() or ".." in rel.parts or rel.parts[:2] != ("exports", "final"):
                        raise ValueError("Long-form assets must be under exports/final.")
                    p = project / rel
                    if any(x.is_symlink() for x in (p, *p.parents) if x != project.parent):
                        raise ValueError("Symlink assets are not accepted.")
                    p = p.resolve(strict=True)
                    if not p.is_relative_to(project) or not p.is_file() or p.suffix.lower() != suffix:
                        raise ValueError("Invalid long-form asset.")
                    h = hashlib.sha256()
                    with p.open("rb") as stream:
                        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                            h.update(chunk)
                    assets[key + "_path"] = rel.as_posix()
                    assets[key + "_sha256"] = h.hexdigest()
                payload["longform_assets"] = assets
                stages += ["longform_production", "thumbnail_plan"]
            if args.source_video or args.longform_video:
                stages.append("quality_assurance")
            specs = {stage: {"role_id": "production", "title": stage.replace("_", " ").title(),
                     "instructions": "Execute the verified local " + stage.replace("_", " ") + " stage. Never publish or spend.",
                     "required_capabilities": ["youtube:production"], "max_retries": 1} for stage in stages}
        spec = {"workflow_id": args.workflow_id, "objective": "Create a YouTube video about " + request["topic"],
                "team": blueprint, "stages": stages, "stage_specs": specs, "request_payload": payload}
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(spec, output, ensure_ascii=False, indent=2)
    print(json.dumps({"status": "spec_prepared", "workflow_id": args.workflow_id,
                      "topic": request["topic"], "stages": stages, "output": str(args.output)}))


if __name__ == "__main__":
    main()
