from dataclasses import dataclass
from typing import Literal

from business.team_blueprint import SpecialistRole
from integrations.skill_catalog import SkillCatalogSnapshot, SkillRecord
from integrations.skill_evaluator import SkillEvaluation, SkillEvaluator
from integrations.skill_role_matcher import SkillRoleMatcher


RecommendationStatus = Literal[
    "recommended",
    "review_required",
    "not_recommended",
]


@dataclass(frozen=True, slots=True)
class RecommendationIssue:
    skill_id: str
    detail: str


@dataclass(frozen=True, slots=True)
class SkillRecommendation:
    skill_id: str
    role_id: str
    sha256: str
    source_kind: str
    source_uri: str | None
    relevance_score: int
    matched_terms: tuple[str, ...]
    unmatched_role_terms: tuple[str, ...]
    evidence: tuple[str, ...]
    evaluation: SkillEvaluation
    status: RecommendationStatus
    reasons: tuple[str, ...]
    review_flags: tuple[str, ...]
    approval_required: bool = True


@dataclass(frozen=True, slots=True)
class SkillRecommendationReport:
    role_id: str
    recommendations: tuple[SkillRecommendation, ...]
    issues: tuple[RecommendationIssue, ...]
    catalog_errors: tuple[str, ...]
    approval_required: bool = True


class SkillRecommendationEngine:
    def __init__(
        self,
        evaluator: SkillEvaluator,
        matcher: SkillRoleMatcher,
        *,
        recommended_threshold: int = 50,
    ):
        if not isinstance(recommended_threshold, int) or isinstance(
            recommended_threshold, bool
        ):
            raise ValueError("recommended_threshold must be an integer")
        if not 1 <= recommended_threshold <= 100:
            raise ValueError("recommended_threshold must be between 1 and 100")

        self.evaluator = evaluator
        self.matcher = matcher
        self.recommended_threshold = recommended_threshold

    def recommend(
        self,
        snapshot: SkillCatalogSnapshot,
        role: SpecialistRole,
    ) -> SkillRecommendationReport:
        if not isinstance(snapshot, SkillCatalogSnapshot):
            raise ValueError("snapshot must be a SkillCatalogSnapshot")
        if not isinstance(role, SpecialistRole):
            raise ValueError("role must be a SpecialistRole")

        duplicate_ids = set(snapshot.duplicates)
        recommendations = []
        issues = []

        for skill in snapshot.skills:
            try:
                match = self.matcher.match(skill, role)
                evaluation = self.evaluator.evaluate(skill)

                if (
                    evaluation.skill_id != skill.skill_id
                    or evaluation.sha256 != skill.sha256
                ):
                    raise ValueError(
                        "Evaluator returned an identity that does not match "
                        "the catalogued skill"
                    )

                if evaluation.approval_required is not True:
                    raise ValueError(
                        "Evaluator did not require human approval"
                    )
                if evaluation.load_eligible is not False:
                    raise ValueError(
                        "Evaluator unexpectedly marked the skill load-eligible"
                    )

                flags = tuple(
                    f"{finding.category}:{finding.status}"
                    for finding in evaluation.findings
                    if finding.status != "verified"
                )

                reasons = []
                if match.relevance_score >= self.recommended_threshold:
                    status = "recommended"
                    reasons.append(
                        "Heuristic relevance meets the recommendation "
                        "threshold; capability is not verified."
                    )
                elif match.relevance_score > 0:
                    status = "review_required"
                    reasons.append(
                        "Some role terms match, but relevance is below "
                        "the recommendation threshold."
                    )
                else:
                    status = "not_recommended"
                    reasons.append("No role terms matched.")

                if skill.skill_id in duplicate_ids:
                    if status == "recommended":
                        status = "review_required"
                    reasons.append(
                        "Duplicate skill ID found; inspect exact source "
                        "and content identity."
                    )

                if flags:
                    reasons.append(
                        "Evaluation contains findings that are unverified, "
                        "undeclared, unassessed, or unreviewed."
                    )

                recommendations.append(
                    SkillRecommendation(
                        skill_id=skill.skill_id,
                        role_id=role.role_id,
                        sha256=skill.sha256,
                        source_kind=skill.source_kind,
                        source_uri=skill.source_uri,
                        relevance_score=match.relevance_score,
                        matched_terms=match.matched_terms,
                        unmatched_role_terms=match.unmatched_role_terms,
                        evidence=match.evidence,
                        evaluation=evaluation,
                        status=status,
                        reasons=tuple(reasons),
                        review_flags=flags,
                    )
                )

            except ValueError as exc:
                issues.append(
                    RecommendationIssue(
                        skill_id=skill.skill_id,
                        detail=str(exc),
                    )
                )

        priority = {
            "recommended": 0,
            "review_required": 1,
            "not_recommended": 2,
        }
        recommendations.sort(
            key=lambda item: (
                priority[item.status],
                -item.relevance_score,
                item.skill_id,
                item.source_kind,
                item.source_uri or "",
                item.sha256,
            )
        )

        return SkillRecommendationReport(
            role_id=role.role_id,
            recommendations=tuple(recommendations),
            issues=tuple(issues),
            catalog_errors=snapshot.errors,
        )
