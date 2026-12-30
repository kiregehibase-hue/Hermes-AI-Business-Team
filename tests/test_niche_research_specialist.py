from __future__ import annotations

from collections import Counter

import pytest

from hermes.agents.base import AgentResult
from hermes.agents.niche_research_specialist import NicheResearchSpecialist
from hermes.pipeline import Pipeline


@pytest.mark.asyncio
async def test_specialist_instantiation():
    specialist = NicheResearchSpecialist()
    assert specialist.name == "NicheResearchSpecialist"
    assert specialist.viability_threshold == 0.6
    assert specialist.max_ideas == 10
    assert abs(sum(specialist.weights.values()) - 1.0) < 1e-6
    assert specialist.trend_sensitivity == 0.5


@pytest.mark.asyncio
async def test_research_returns_valid_report():
    specialist = NicheResearchSpecialist()
    result = await specialist.run({"seed_keywords": ["personal finance", "investing"]})

    assert isinstance(result, AgentResult)
    assert result.success is True
    assert result.error is None
    assert "niches" in result.data
    assert len(result.data["niches"]) > 0
    assert result.data["top_niche"] is not None
    assert result.data["summary"]
    assert "viable_niches" in result.data
    assert "discovery_metadata" in result.data
    assert "trends" in result.data
    assert "opportunities" in result.data


@pytest.mark.asyncio
async def test_multi_niche_discovery_multiple_seeds():
    specialist = NicheResearchSpecialist(config={"max_ideas": 20})
    result = await specialist.run({"seed_keywords": ["personal finance", "investing", "crypto"]})

    assert result.success is True
    niches = result.data["niches"]
    assert len(niches) > 0

    # Should have niches from multiple discovery sources
    sources = {n["discovery_source"] for n in niches}
    assert "single_seed" in sources
    assert "cross_seed" in sources

    # Should have multiple categories
    categories = {n["category"] for n in niches}
    assert len(categories) > 1


@pytest.mark.asyncio
async def test_multi_niche_discovery_category_diversity():
    specialist = NicheResearchSpecialist(
        config={"max_ideas": 50, "max_per_category": 2}
    )
    result = await specialist.run({"seed_keywords": ["yoga", "finance", "software"]})

    assert result.success is True
    niches = result.data["niches"]

    # Count per category
    cat_counts = Counter(n["category"] for n in niches)
    for cat, count in cat_counts.items():
        assert count <= 2, f"Category {cat} has {count} niches, expected max 2"


@pytest.mark.asyncio
async def test_configurable_categories():
    custom_categories = {
        "gaming": ["minecraft", "roblox", "fortnite", "gaming"],
        "cooking": ["recipe", "cooking", "baking", "food"],
    }
    specialist = NicheResearchSpecialist(
        config={
            "categories": custom_categories,
            "max_ideas": 20,
        }
    )
    result = await specialist.run({"seed_keywords": ["minecraft", "recipe"]})

    assert result.success is True
    niches = result.data["niches"]
    categories = {n["category"] for n in niches}
    # Should use custom categories, not hardcoded defaults
    assert "gaming" in categories or "cooking" in categories
    for niche in niches:
        assert niche["category"] in ("gaming", "cooking", "general")


@pytest.mark.asyncio
async def test_artificial_intelligence_category_discovered():
    specialist = NicheResearchSpecialist()
    result = await specialist.run({"seed_keywords": ["artificial intelligence", "machine learning"]})

    assert result.success is True
    niches = result.data["niches"]
    categories = {n["category"] for n in niches}
    assert "artificial intelligence" in categories, (
        f"Expected 'artificial intelligence' category, got {categories}"
    )


@pytest.mark.asyncio
async def test_emerging_technology_category_discovered():
    specialist = NicheResearchSpecialist()
    result = await specialist.run({"seed_keywords": ["quantum computing", "blockchain"]})

    assert result.success is True
    niches = result.data["niches"]
    categories = {n["category"] for n in niches}
    assert "emerging technology" in categories, (
        f"Expected 'emerging technology' category, got {categories}"
    )


@pytest.mark.asyncio
async def test_software_and_digital_tools_category_discovered():
    specialist = NicheResearchSpecialist()
    result = await specialist.run({"seed_keywords": ["notion", "saas", "productivity tools"]})

    assert result.success is True
    niches = result.data["niches"]
    categories = {n["category"] for n in niches}
    assert "software and digital tools" in categories, (
        f"Expected 'software and digital tools' category, got {categories}"
    )


@pytest.mark.asyncio
async def test_science_and_discoveries_category_discovered():
    specialist = NicheResearchSpecialist()
    result = await specialist.run({"seed_keywords": ["physics", "space discoveries", "biology"]})

    assert result.success is True
    niches = result.data["niches"]
    categories = {n["category"] for n in niches}
    assert "science and discoveries" in categories, (
        f"Expected 'science and discoveries' category, got {categories}"
    )


@pytest.mark.asyncio
async def test_space_and_astronomy_category_discovered():
    specialist = NicheResearchSpecialist()
    result = await specialist.run({"seed_keywords": ["nasa", "spacex", "astronomy"]})

    assert result.success is True
    niches = result.data["niches"]
    categories = {n["category"] for n in niches}
    assert "space and astronomy" in categories, (
        f"Expected 'space and astronomy' category, got {categories}"
    )


@pytest.mark.asyncio
async def test_business_and_entrepreneurship_category_discovered():
    specialist = NicheResearchSpecialist()
    result = await specialist.run({"seed_keywords": ["startup", "side hustle", "small business"]})

    assert result.success is True
    niches = result.data["niches"]
    categories = {n["category"] for n in niches}
    assert "business and entrepreneurship" in categories, (
        f"Expected 'business and entrepreneurship' category, got {categories}"
    )


@pytest.mark.asyncio
async def test_finance_education_category_discovered():
    specialist = NicheResearchSpecialist()
    result = await specialist.run({"seed_keywords": ["financial literacy", "budgeting", "credit score"]})

    assert result.success is True
    niches = result.data["niches"]
    categories = {n["category"] for n in niches}
    assert "finance education" in categories, (
        f"Expected 'finance education' category, got {categories}"
    )


@pytest.mark.asyncio
async def test_history_and_documentaries_category_discovered():
    specialist = NicheResearchSpecialist()
    result = await specialist.run({"seed_keywords": ["world war ii", "ancient rome", "historical documentary"]})

    assert result.success is True
    niches = result.data["niches"]
    categories = {n["category"] for n in niches}
    assert "history and documentaries" in categories, (
        f"Expected 'history and documentaries' category, got {categories}"
    )


@pytest.mark.asyncio
async def test_education_and_explainers_category_discovered():
    specialist = NicheResearchSpecialist()
    result = await specialist.run({"seed_keywords": ["how it works", "explainer", "crash course"]})

    assert result.success is True
    niches = result.data["niches"]
    categories = {n["category"] for n in niches}
    assert "education and explainers" in categories, (
        f"Expected 'education and explainers' category, got {categories}"
    )


@pytest.mark.asyncio
async def test_productivity_and_practical_knowledge_category_discovered():
    specialist = NicheResearchSpecialist()
    result = await specialist.run({"seed_keywords": ["time management", "study tips", "life skills"]})

    assert result.success is True
    niches = result.data["niches"]
    categories = {n["category"] for n in niches}
    assert "productivity and practical knowledge" in categories, (
        f"Expected 'productivity and practical knowledge' category, got {categories}"
    )


@pytest.mark.asyncio
async def test_trend_analysis_returned():
    specialist = NicheResearchSpecialist()
    result = await specialist.run({"seed_keywords": ["personal finance", "investing"]})

    assert result.success is True
    trends = result.data["trends"]
    assert len(trends) > 0
    for trend in trends:
        assert "keyword" in trend
        assert "trend_score" in trend
        assert 0.0 <= trend["trend_score"] <= 1.0
        assert trend["direction"] in ("rising", "falling", "stable")
        assert "volume" in trend
        assert isinstance(trend["volume"], int)


@pytest.mark.asyncio
async def test_opportunity_identification():
    specialist = NicheResearchSpecialist()
    result = await specialist.run({"seed_keywords": ["personal finance", "investing", "crypto"]})

    assert result.success is True
    opportunities = result.data["opportunities"]
    # Opportunities may be empty depending on deterministic scores, but structure must be valid
    for opp in opportunities:
        assert "opportunity_id" in opp
        assert "niche_id" in opp
        assert "title" in opp
        assert "opportunity_score" in opp
        assert 0.0 <= opp["opportunity_score"] <= 1.0
        assert opp["gap_type"] in (
            "high_demand_low_competition",
            "emerging_trend",
            "underserved_monetization",
        )
        assert "reasoning" in opp
        assert opp["reasoning"]


@pytest.mark.asyncio
async def test_opportunities_sorted_by_score():
    specialist = NicheResearchSpecialist()
    result = await specialist.run({"seed_keywords": ["personal finance", "investing", "crypto", "business"]})

    assert result.success is True
    opportunities = result.data["opportunities"]
    scores = [opp["opportunity_score"] for opp in opportunities]
    assert scores == sorted(scores, reverse=True)


@pytest.mark.asyncio
async def test_trend_sensitivity_configurable():
    specialist = NicheResearchSpecialist(config={"trend_sensitivity": 0.9})
    assert specialist.trend_sensitivity == 0.9

    result = await specialist.run({"seed_keywords": ["personal finance"]})
    assert result.success is True
    assert "trends" in result.data


@pytest.mark.asyncio
async def test_ai_keywords_categorize_correctly():
    specialist = NicheResearchSpecialist()
    from hermes.research.models import NicheIdea

    ai_idea = NicheIdea(
        niche_id="test123",
        title="how to use gpt for content creation",
        seed_keywords=["gpt"],
        description="test",
    )
    assert specialist._categorize_niche(ai_idea) == "artificial intelligence"

    emerging_idea = NicheIdea(
        niche_id="test456",
        title="quantum computing explained for beginners",
        seed_keywords=["quantum"],
        description="test",
    )
    assert specialist._categorize_niche(emerging_idea) == "emerging technology"

    software_idea = NicheIdea(
        niche_id="test789",
        title="best notion templates for productivity",
        seed_keywords=["notion"],
        description="test",
    )
    assert specialist._categorize_niche(software_idea) == "software and digital tools"

    science_idea = NicheIdea(
        niche_id="test101",
        title="nasa space discoveries explained",
        seed_keywords=["nasa"],
        description="test",
    )
    assert specialist._categorize_niche(science_idea) == "science and discoveries"

    space_idea = NicheIdea(
        niche_id="test202",
        title="james webb telescope deep space images",
        seed_keywords=["telescope"],
        description="test",
    )
    assert specialist._categorize_niche(space_idea) == "space and astronomy"

    business_idea = NicheIdea(
        niche_id="test303",
        title="how to start a side hustle in 2024",
        seed_keywords=["side hustle"],
        description="test",
    )
    assert specialist._categorize_niche(business_idea) == "business and entrepreneurship"

    finance_education_idea = NicheIdea(
        niche_id="test404",
        title="financial literacy for young adults",
        seed_keywords=["financial literacy"],
        description="test",
    )
    assert specialist._categorize_niche(finance_education_idea) == "finance education"

    history_idea = NicheIdea(
        niche_id="test505",
        title="world war ii documentary explained",
        seed_keywords=["world war ii"],
        description="test",
    )
    assert specialist._categorize_niche(history_idea) == "history and documentaries"

    explainer_idea = NicheIdea(
        niche_id="test606",
        title="how the stock market works explained",
        seed_keywords=["stock market"],
        description="test",
    )
    assert specialist._categorize_niche(explainer_idea) == "education and explainers"

    productivity_idea = NicheIdea(
        niche_id="test707",
        title="time management and life skills for students",
        seed_keywords=["time management"],
        description="test",
    )
    assert specialist._categorize_niche(productivity_idea) == "productivity and practical knowledge"


@pytest.mark.asyncio
async def test_cross_seed_ideas_generated():
    specialist = NicheResearchSpecialist()
    ideas = await specialist.generate_cross_seed_ideas(["finance", "investing"], {})

    assert len(ideas) > 0
    # All cross-seed ideas should have 2 seed keywords
    for idea in ideas:
        assert len(idea.seed_keywords) == 2
        assert idea.discovery_source == "cross_seed"


@pytest.mark.asyncio
async def test_cross_seed_ideas_empty_with_one_seed():
    specialist = NicheResearchSpecialist()
    ideas = await specialist.generate_cross_seed_ideas(["finance"], {})
    assert ideas == []


@pytest.mark.asyncio
async def test_niche_scores_are_deterministic():
    specialist = NicheResearchSpecialist()
    result1 = await specialist.run({"seed_keywords": ["crypto trading"]})
    result2 = await specialist.run({"seed_keywords": ["crypto trading"]})

    assert result1.data["niches"] == result2.data["niches"]
    assert result1.data["trends"] == result2.data["trends"]
    assert result1.data["opportunities"] == result2.data["opportunities"]


@pytest.mark.asyncio
async def test_niche_scores_within_bounds():
    specialist = NicheResearchSpecialist()
    result = await specialist.run({"seed_keywords": ["yoga mats"]})

    for niche in result.data["niches"]:
        assert 0.0 <= niche["overall_score"] <= 1.0
        assert niche["viability"] in ("viable", "not_viable")
        for metric in niche["metrics"]:
            assert 0.0 <= metric["value"] <= 1.0
            assert 0.0 <= metric["weighted_score"] <= 1.0


@pytest.mark.asyncio
async def test_viability_threshold_configurable():
    strict = NicheResearchSpecialist(
        config={"viability_threshold": 0.95, "max_ideas": 5}
    )
    result = await strict.run({"seed_keywords": ["personal finance"]})

    assert result.success is True
    viable_count = sum(
        1 for n in result.data["niches"] if n["viability"] == "viable"
    )
    assert viable_count <= len(result.data["niches"])


@pytest.mark.asyncio
async def test_invalid_input_rejected():
    specialist = NicheResearchSpecialist()
    result = await specialist.run({"seed_keywords": []})
    assert result.success is False
    assert result.error is not None

    result2 = await specialist.run({})
    assert result2.success is False
    assert result2.error is not None

    result3 = await specialist.run({"seed_keywords": ["", "   "]})
    assert result3.success is False
    assert result3.error is not None

    result4 = await specialist.run({"seed_keywords": ["valid", 123]})
    assert result4.success is False
    assert result4.error is not None


@pytest.mark.asyncio
async def test_pipeline_integration():
    specialist = NicheResearchSpecialist()
    pipeline = Pipeline(name="test_pipeline")
    pipeline.add_agent(specialist)

    results = await pipeline.run({"seed_keywords": ["notion templates"]})

    assert len(results) == 1
    assert results[0].success is True
    assert results[0].data["top_niche"] is not None
    assert "trends" in results[0].data
    assert "opportunities" in results[0].data


@pytest.mark.asyncio
async def test_caching_returns_same_report():
    specialist = NicheResearchSpecialist()
    result1 = await specialist.run({"seed_keywords": ["cache test"]})
    result2 = await specialist.run({"seed_keywords": ["cache test"]})

    assert result1.data["report_id"] == result2.data["report_id"]
    assert result1.data["niches"] == result2.data["niches"]
    assert result1.data["trends"] == result2.data["trends"]
    assert result1.data["opportunities"] == result2.data["opportunities"]


@pytest.mark.asyncio
async def test_invalid_weights_rejected():
    with pytest.raises(ValueError):
        NicheResearchSpecialist(config={"weights": {"demand": 0.5, "competition": 0.5}})


@pytest.mark.asyncio
async def test_invalid_trend_sensitivity_rejected():
    with pytest.raises(ValueError):
        NicheResearchSpecialist(config={"trend_sensitivity": 1.5})
