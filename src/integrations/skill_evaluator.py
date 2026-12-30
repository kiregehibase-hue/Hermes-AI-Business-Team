from dataclasses import dataclass
from typing import Literal

from integrations.skill_catalog import SkillRecord


EvaluationStatus = Literal[
    "verified",
    "declared_unverified",
    "not_declared",
    "not_assessed",
    "needs_review",
    "unreviewed",
]


@dataclass(frozen=True)
class EvaluationFinding:
    category: str
    status: EvaluationStatus
    detail: str


@dataclass(frozen=True)
class SkillEvaluation:
    skill_id: str
    sha256: str
    findings: tuple[EvaluationFinding, ...]
    approval_required: bool = True
    load_eligible: bool = False

    def finding(self, category: str) -> EvaluationFinding | None:
        return next(
            (item for item in self.findings if item.category == category),
            None,
        )


class SkillEvaluator:
    """Conservative, read-only evaluation of catalog metadata."""

    def evaluate(self, skill: SkillRecord) -> SkillEvaluation:
        findings = []

        findings.append(EvaluationFinding(
            "metadata",
            "verified" if skill.metadata_valid else "needs_review",
            (
                "Required catalog metadata passed validation."
                if skill.metadata_valid
                else skill.metadata_error or "Metadata requires review."
            ),
        ))

        if skill.source_kind == "local":
            provenance_status = "verified"
            provenance_detail = (
                "Skill was discovered under a configured local root."
            )
        else:
            provenance_status = "declared_unverified"
            provenance_detail = (
                "External source is declared but has not been authenticated."
            )

        findings.append(EvaluationFinding(
            "provenance", provenance_status, provenance_detail
        ))

        findings.append(EvaluationFinding(
            "license",
            "declared_unverified" if skill.license else "not_declared",
            (
                f"Declared license: {skill.license}; compatibility not verified."
                if skill.license
                else "No license was declared in the skill metadata."
            ),
        ))

        findings.append(EvaluationFinding(
            "platform_compatibility",
            "declared_unverified" if skill.platforms else "not_declared",
            (
                "Declared platforms: " + ", ".join(skill.platforms)
                + "; actual compatibility has not been tested."
                if skill.platforms
                else "No supported platforms were declared."
            ),
        ))

        findings.append(EvaluationFinding(
            "maintenance",
            "not_assessed",
            "Repository or update history has not been examined.",
        ))

        if not skill.dependencies_declared:
            dependency_status = "not_declared"
            dependency_detail = (
                "No dependency declaration was found; actual dependencies "
                "have not been independently assessed."
            )
        elif skill.dependencies:
            dependency_status = "declared_unverified"
            dependency_detail = (
                "Declared dependencies: " + ", ".join(skill.dependencies)
                + "; installation, availability and compatibility "
                "have not been verified."
            )
        else:
            dependency_status = "declared_unverified"
            dependency_detail = (
                "An explicit dependency declaration is empty; undeclared, "
                "transitive and runtime dependencies have not been ruled out."
            )

        findings.append(EvaluationFinding(
            "dependencies",
            dependency_status,
            dependency_detail,
        ))

        findings.append(EvaluationFinding(
            "security",
            "not_assessed",
            "No security review or isolated execution test has been performed.",
        ))

        findings.append(EvaluationFinding(
            "duplication",
            "not_assessed",
            "Comparison against other skills has not been performed.",
        ))

        findings.append(EvaluationFinding(
            "capability_fit",
            "not_assessed",
            "Specialist capability relevance has not been evaluated.",
        ))

        findings.append(EvaluationFinding(
            "business_value",
            "not_assessed",
            "Business usefulness and revenue contribution have not been evaluated.",
        ))

        findings.append(EvaluationFinding(
            "trust",
            "unreviewed",
            f"Current catalog trust status: {skill.trust_status}.",
        ))

        return SkillEvaluation(
            skill_id=skill.skill_id,
            sha256=skill.sha256,
            findings=tuple(findings),
            approval_required=True,
            load_eligible=False,
        )
