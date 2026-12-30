"""Read-only, evidence-based matching of skills to specialist roles."""

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re

from integrations.skill_catalog import SkillRecord


@dataclass(frozen=True, slots=True)
class RoleSkillMatch:
    skill_id: str
    role_id: str
    relevance_score: float
    matched_terms: tuple[str, ...]
    unmatched_role_terms: tuple[str, ...]
    evidence: tuple[str, ...]
    assessment_type: str = "heuristic_text_match"
    capability_verified: bool = False


class SkillRoleMatcher:
    """Compare skill text with dynamic role requirements without execution."""

    _STOPWORDS = frozenset({
        "a", "an", "and", "are", "as", "at", "be", "by", "for",
        "from", "in", "into", "is", "it", "of", "on", "or", "that",
        "the", "this", "to", "use", "using", "with", "when", "will",
        "your", "their", "they", "them", "which", "what", "how",
        "can", "could", "should", "must", "may", "not", "all",
        "any", "each", "other", "more", "than", "such", "these",
        "those", "its", "has", "have", "been", "being", "also",
        "prepare", "conduct", "create", "build", "develop", "manage",
        "provide", "support", "perform", "make", "work", "help",
    })

    _TOKEN_PATTERN = re.compile(r"[a-z][a-z0-9+#.-]{1,}")

    @classmethod
    def _tokens(cls, value: str) -> set[str]:
        return {
            token for token in cls._TOKEN_PATTERN.findall(value.casefold())
            if token not in cls._STOPWORDS
        }

    def match(self, skill: SkillRecord, role) -> RoleSkillMatch:
        if not isinstance(skill, SkillRecord):
            raise TypeError("skill must be a SkillRecord")

        role_id = getattr(role, "role_id", None)
        role_name = getattr(role, "name", None)
        responsibilities = getattr(role, "responsibilities", None)
        capabilities = getattr(role, "capabilities", None)

        if not isinstance(role_id, str) or not role_id.strip():
            raise ValueError("Role must have a valid role_id")
        if not isinstance(role_name, str) or not role_name.strip():
            raise ValueError("Role must have a valid name")
        if not isinstance(responsibilities, tuple) or not isinstance(
            capabilities, tuple
        ):
            raise TypeError("Role responsibilities and capabilities must be tuples")
        if any(
            not isinstance(item, str) or not item.strip()
            for item in (*responsibilities, *capabilities)
        ):
            raise ValueError(
                "Role responsibilities and capabilities must contain non-empty strings"
            )

        role_text = " ".join(
            (role_name, *responsibilities, *capabilities)
        )
        role_terms = self._tokens(role_text)

        if not role_terms:
            raise ValueError("Role contains no usable matching terms")

        try:
            root = Path(skill.source_root).resolve(strict=True)
            path = Path(skill.path).resolve(strict=True)
            path.relative_to(root)

            if not path.is_file():
                raise ValueError("Skill path is not a regular file")

            content_bytes = path.read_bytes()
            actual_hash = hashlib.sha256(content_bytes).hexdigest()

            if actual_hash != skill.sha256.lower():
                raise ValueError("Skill content changed since cataloguing")

            content = content_bytes.decode("utf-8-sig")
        except (OSError, UnicodeError, ValueError, TypeError) as exc:
            raise ValueError(
                f"Cannot assess skill {skill.skill_id}: {exc}"
            ) from exc

        sources = {
            "name": skill.name,
            "description": skill.description,
            "tags": " ".join(skill.tags),
            "related_skills": " ".join(skill.related_skills),
            "skill_text": content,
        }

        evidence_by_term = {}
        for source_name, source_text in sources.items():
            for term in self._tokens(source_text):
                if term in role_terms:
                    evidence_by_term.setdefault(term, set()).add(source_name)

        matched = tuple(sorted(evidence_by_term))
        unmatched = tuple(sorted(role_terms - set(matched)))
        score = round(len(matched) / len(role_terms) * 100, 2)

        evidence = tuple(
            f"{term}: {', '.join(sorted(evidence_by_term[term]))}"
            for term in matched
        )

        return RoleSkillMatch(
            skill_id=skill.skill_id,
            role_id=role_id,
            relevance_score=score,
            matched_terms=matched,
            unmatched_role_terms=unmatched,
            evidence=evidence,
        )


