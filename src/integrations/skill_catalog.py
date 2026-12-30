from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re


@dataclass(frozen=True, slots=True)
class SkillRecord:
    skill_id: str
    name: str
    description: str
    path: Path
    source_root: Path
    sha256: str
    version: str | None = None
    author: str | None = None
    license: str | None = None
    platforms: tuple[str, ...] = ()
    dependencies: tuple[str, ...] = ()
    dependencies_declared: bool = False
    tags: tuple[str, ...] = ()
    related_skills: tuple[str, ...] = ()
    origin: str | None = None
    homepage: str | None = None
    upstream_skill: str | None = None
    metadata_valid: bool = True
    metadata_error: str | None = None
    source_kind: str = "local"
    source_uri: str | None = None
    provenance_status: str = "local_path"
    trust_status: str = "unreviewed"
    approval_required: bool = True


@dataclass(frozen=True, slots=True)
class SkillCatalogSnapshot:
    skills: tuple[SkillRecord, ...]
    errors: tuple[str, ...]

    @property
    def duplicates(self) -> dict[str, tuple[SkillRecord, ...]]:
        grouped: dict[str, list[SkillRecord]] = {}
        for skill in self.skills:
            grouped.setdefault(skill.skill_id, []).append(skill)

        return {
            skill_id: tuple(records)
            for skill_id, records in grouped.items()
            if len(records) > 1
        }

    def get(self, skill_id: str) -> tuple[SkillRecord, ...]:
        return tuple(
            skill for skill in self.skills
            if skill.skill_id == skill_id
        )


def _scalar(value: str) -> str | None:
    value = value.strip()
    if not value:
        return None

    if (
        len(value) >= 2
        and value[0] == value[-1]
        and value[0] in ("'", '"')
    ):
        value = value[1:-1]

    return value.strip() or None


def _inline_list(value: str) -> tuple[str, ...]:
    value = value.strip()
    if not (value.startswith("[") and value.endswith("]")):
        return ()

    contents = value[1:-1]
    items = []
    for item in contents.split(","):
        parsed = _scalar(item)
        if parsed:
            items.append(parsed)

    return tuple(items)


def _parse_frontmatter(content: str) -> dict:
    lines = content.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("Missing YAML frontmatter opening delimiter")

    closing = next(
        (
            index for index in range(1, len(lines))
            if lines[index].strip() in ("---", "...")
        ),
        None,
    )
    if closing is None:
        raise ValueError("Missing YAML frontmatter closing delimiter")

    metadata = {}
    root_section = None
    nested_section = None
    list_target = None

    for line in lines[1:closing]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue

        indent = len(line) - len(line.lstrip())
        stripped = line.strip()

        if stripped.startswith("- "):
            item = _scalar(stripped[2:])
            if item and list_target is not None:
                list_target.append(item)
            continue

        match = re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$", stripped)
        if not match:
            continue

        key, value = match.groups()
        value = value.strip()

        if indent == 0:
            root_section = key
            nested_section = None
            list_target = None

            if value:
                metadata[key] = _scalar(value)
            else:
                metadata[key] = {}
                if key in ("platforms", "dependencies"):
                    metadata[key] = []
                    list_target = metadata[key]
            continue

        if root_section == "metadata" and indent == 2:
            nested_section = key
            list_target = None

            if value:
                metadata["metadata"][key] = _scalar(value)
            else:
                metadata["metadata"][key] = {}
            continue

        if root_section == "metadata" and indent >= 4:
            hermes = metadata["metadata"].get("hermes")

            if nested_section == "hermes" and isinstance(hermes, dict):
                if value.startswith("[") and value.endswith("]"):
                    hermes[key] = list(_inline_list(value))
                elif value:
                    hermes[key] = _scalar(value)
                else:
                    hermes[key] = []
                    list_target = hermes[key]
            elif indent == 4:
                metadata["metadata"][key] = (
                    _inline_list(value) if value.startswith("[")
                    else _scalar(value)
                )
            continue

        if root_section == "platforms" and indent >= 2:
            if value.startswith("[") and value.endswith("]"):
                metadata["platforms"] = list(_inline_list(value))
                list_target = None
            elif value:
                metadata["platforms"] = [_scalar(value)]
                list_target = metadata["platforms"]

    nested = metadata.get("metadata", {})
    hermes = nested.get("hermes", {}) if isinstance(nested, dict) else {}

    tags = hermes.get("tags", ()) if isinstance(hermes, dict) else ()

    top_level_declared = "dependencies" in metadata
    nested_declared = (
        isinstance(hermes, dict) and "dependencies" in hermes
    )

    if top_level_declared and nested_declared:
        raise ValueError(
            "Conflicting dependency declarations: "
            "both top-level and metadata.hermes.dependencies are present"
        )

    dependencies_declared = top_level_declared or nested_declared

    raw_dependencies = (
        metadata["dependencies"]
        if top_level_declared
        else hermes.get("dependencies", ())
    )

    dependencies = ()

    if dependencies_declared:
        if isinstance(raw_dependencies, (list, tuple)):
            if any(
                not isinstance(item, str) or not item.strip()
                for item in raw_dependencies
            ):
                raise ValueError(
                    "Dependency declaration contains an invalid entry"
                )
            dependencies = tuple(item.strip() for item in raw_dependencies)

        elif isinstance(raw_dependencies, str):
            value = raw_dependencies.strip()

            if value.startswith("[") or value.endswith("]"):
                if not (
                    value.startswith("[") and value.endswith("]")
                ):
                    raise ValueError("Malformed inline dependency list")

                dependencies = _inline_list(value)
                contents = value[1:-1].strip()

                if contents and (
                    not dependencies
                    or any(not item.strip() for item in contents.split(","))
                ):
                    raise ValueError("Malformed inline dependency list")
            elif value:
                dependencies = (value,)
        else:
            raise ValueError(
                "Dependency declaration must be a string or list of strings"
            )
    related = (
        hermes.get("related_skills", ())
        if isinstance(hermes, dict) else ()
    )

    metadata["dependencies"] = dependencies
    metadata["dependencies_declared"] = dependencies_declared

    metadata["tags"] = tuple(
        item for item in tags if isinstance(item, str)
    ) if isinstance(tags, (list, tuple)) else _inline_list(tags or "")

    metadata["related_skills"] = tuple(
        item for item in related if isinstance(item, str)
    ) if isinstance(related, (list, tuple)) else _inline_list(related or "")

    platforms = metadata.get("platforms", ())
    metadata["platforms"] = tuple(
        item for item in platforms if isinstance(item, str)
    ) if isinstance(platforms, (list, tuple)) else _inline_list(
        platforms or ""
    )

    return metadata


class SkillCatalog:
    """Read-only discovery and indexing of local SKILL.md files."""

    def __init__(self, roots, *, source_kind="local", source_uri=None):
        allowed_sources = {"local", "hermes", "github", "nvidia", "vendor", "community"}
        if source_kind not in allowed_sources:
            raise ValueError(f"Unsupported skill source kind: {source_kind}")
        if source_uri is not None and (
            not isinstance(source_uri, str) or not source_uri.strip()
        ):
            raise ValueError("source_uri must be a non-empty string or None")

        self.roots = tuple(Path(root).expanduser() for root in roots)
        self.source_kind = source_kind
        self.source_uri = source_uri.strip() if source_uri else None

    @staticmethod
    def _record(
        path: Path, root: Path, source_kind: str = "local",
        source_uri: str | None = None,
    ) -> SkillRecord:
        resolved_path = path.resolve(strict=True)
        resolved_root = root.resolve(strict=True)

        if not resolved_path.is_relative_to(resolved_root):
            raise ValueError("Skill path escapes its discovery root")

        content_bytes = resolved_path.read_bytes()
        fingerprint = hashlib.sha256(content_bytes).hexdigest()
        content = content_bytes.decode("utf-8-sig")

        metadata = _parse_frontmatter(content)
        name = metadata.get("name")
        description = metadata.get("description")

        if not isinstance(name, str) or not name.strip():
            raise ValueError("Skill metadata has no valid name")

        if not isinstance(description, str) or not description.strip():
            raise ValueError("Skill metadata has no valid description")

        skill_id = name.strip()
        nested_metadata = metadata.get("metadata", {})
        if not isinstance(nested_metadata, dict):
            nested_metadata = {}
        hermes_metadata = nested_metadata.get("hermes", {})
        if not isinstance(hermes_metadata, dict):
            hermes_metadata = {}
        origin = nested_metadata.get("origin")
        homepage = hermes_metadata.get("homepage")
        upstream_skill = hermes_metadata.get("upstream_skill")

        return SkillRecord(
            skill_id=skill_id,
            name=skill_id,
            description=description.strip(),
            path=resolved_path,
            source_root=resolved_root,
            sha256=fingerprint,
            version=metadata.get("version"),
            author=metadata.get("author"),
            license=metadata.get("license"),
            platforms=metadata.get("platforms", ()),
            dependencies=metadata.get("dependencies", ()),
            dependencies_declared=metadata.get(
                "dependencies_declared", False
            ),
            tags=metadata.get("tags", ()),
            related_skills=metadata.get("related_skills", ()),
            origin=origin if isinstance(origin, str) else None,
            homepage=homepage if isinstance(homepage, str) else None,
            upstream_skill=upstream_skill if isinstance(upstream_skill, str) else None,
            source_kind=source_kind,
            source_uri=source_uri,
            provenance_status=(
                "local_path" if source_kind == "local"
                else "declared_unverified"
            ),
            trust_status="unreviewed",
            approval_required=True,
        )

    def discover(self) -> SkillCatalogSnapshot:
        records = []
        errors = []

        for root in self.roots:
            try:
                resolved_root = root.resolve(strict=True)
            except OSError:
                errors.append(f"Discovery root unavailable: {root}")
                continue

            if not resolved_root.is_dir():
                errors.append(f"Discovery root is not a directory: {root}")
                continue

            try:
                paths = sorted(
                    resolved_root.rglob("SKILL.md"),
                    key=lambda item: str(item).casefold(),
                )
            except OSError:
                errors.append(f"Could not enumerate discovery root: {root}")
                continue

            for path in paths:
                try:
                    records.append(
                        self._record(
                            path, resolved_root,
                            source_kind=self.source_kind,
                            source_uri=self.source_uri,
                        )
                    )
                except (OSError, UnicodeError, ValueError) as exc:
                    errors.append(
                        f"Could not index {path}: {type(exc).__name__}: {exc}"
                    )

        records.sort(
            key=lambda item: (
                item.skill_id.casefold(),
                str(item.path).casefold(),
            )
        )

        return SkillCatalogSnapshot(
            skills=tuple(records),
            errors=tuple(errors),
        )

