"""Read-only loader for explicitly approved skill instructions."""

import hashlib
from dataclasses import dataclass
from pathlib import Path

from integrations.skill_catalog import SkillRecord


class SkillLoadError(RuntimeError):
    """Raised when a skill cannot safely be loaded."""


@dataclass(frozen=True)
class LoadedSkill:
    skill_id: str
    name: str
    description: str
    instructions: str
    sha256: str
    source_kind: str
    source_uri: str | None
    path: str


class ApprovedSkillLoader:
    """Load skill instructions only when their exact content is approved."""

    def __init__(self, task_store):
        if task_store is None or not callable(
            getattr(task_store, "is_skill_approved", None)
        ):
            raise TypeError("task_store must support is_skill_approved")
        self._store = task_store

    def load(self, skill: SkillRecord) -> LoadedSkill:
        if not isinstance(skill, SkillRecord):
            raise TypeError("skill must be a SkillRecord")

        try:
            root = Path(skill.source_root).resolve(strict=True)
            path = Path(skill.path).resolve(strict=True)
            path.relative_to(root)

            if not path.is_file():
                raise SkillLoadError("Skill path is not a regular file")

            content = path.read_bytes()
            actual_hash = hashlib.sha256(content).hexdigest()

            if not isinstance(skill.sha256, str):
                raise SkillLoadError("Skill record has an invalid hash")
            if actual_hash != skill.sha256.lower():
                raise SkillLoadError("Skill content changed since cataloguing")

            instructions = content.decode("utf-8")

            approved = self._store.is_skill_approved(
                skill.skill_id,
                actual_hash,
                source_kind=skill.source_kind,
                source_uri=skill.source_uri,
            )
            if not approved:
                raise SkillLoadError("Exact skill version is not approved")

            return LoadedSkill(
                skill_id=skill.skill_id,
                name=skill.name,
                description=skill.description,
                instructions=instructions,
                sha256=actual_hash,
                source_kind=skill.source_kind,
                source_uri=skill.source_uri,
                path=str(path),
            )
        except SkillLoadError:
            raise
        except (OSError, UnicodeError, ValueError, TypeError) as exc:
            raise SkillLoadError(
                f"Could not load skill {getattr(skill, 'skill_id', '<unknown>')}: "
                f"{type(exc).__name__}: {exc}"
            ) from exc

    def load_many(self, skills) -> tuple[LoadedSkill, ...]:
        skills = tuple(skills)
        ids = [skill.skill_id for skill in skills]

        if len(ids) != len(set(ids)):
            raise SkillLoadError("Duplicate skill IDs are not allowed")

        # Build the result locally; nothing is returned if any load fails.
        return tuple(self.load(skill) for skill in skills)
