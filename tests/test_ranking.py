from botanical_mcp.config import load_ranking_config
from botanical_mcp.core.models import NameResolution, ProviderCandidate, TaxonomicStatus, Verdict
from botanical_mcp.core.ranking import CandidateGroup, calibrate, geo_evidence, rank_groups, taxonomy_score

CFG = load_ranking_config()


def res(name: str, key: int, status=TaxonomicStatus.ACCEPTED, match="EXACT") -> NameResolution:
    return NameResolution(
        input_name=name,
        resolved=True,
        canonical_name=name,
        scientific_name=name,
        accepted_name=name,
        accepted_gbif_key=key,
        rank="SPECIES",
        status=status,
        match_type=match,
    )


def cand(provider: str, name: str, score: float | None, rank: int) -> ProviderCandidate:
    return ProviderCandidate(provider=provider, scientific_name=name, provider_score=score, provider_rank=rank)


def group(name, key, *cands):
    return CandidateGroup(key=f"gbif:{key}", resolution=res(name, key), candidates=list(cands))


def test_calibration_is_provider_specific():
    # 0.65 is 'strong' on Pl@ntNet's scale but only 'moderate' on Plant.id's scale
    assert calibrate("plantnet", 0.65, CFG) == 1.0
    assert calibrate("plantid", 0.65, CFG) == 0.6
    assert calibrate("claude_visual", 0.95, CFG) == CFG["calibration"]["claude_visual"]["weight"]


def test_scores_are_not_averaged():
    g = group("A a", 1, cand("plantid", "A a", 0.95, 1), cand("plantnet", "A a", 0.10, 1))
    ranked = rank_groups([g], responding_providers=["plantid", "plantnet"], cfg=CFG)
    # engine support is the best calibrated support (1.0), not a mean of 0.95 and 0.10
    assert ranked[0].evidence.engine_support == 1.0
    assert ranked[0].provider_scores == {"plantid": 0.95, "plantnet": 0.10}


def test_two_agreeing_engines_can_be_confident():
    top = group("A a", 1, cand("plantid", "A a", 0.9, 1), cand("plantnet", "A a", 0.7, 1))
    other = group("B b", 2, cand("plantid", "B b", 0.05, 2), cand("plantnet", "B b", 0.1, 2))
    geo = {"gbif:1": geo_evidence(20, 200, CFG), "gbif:2": geo_evidence(0, 0, CFG)}
    ranked = rank_groups([other, top], responding_providers=["plantid", "plantnet"], cfg=CFG, image_quality=0.9, geo=geo)
    assert ranked[0].scientific_name == "A a"
    assert ranked[0].verdict == Verdict.CONFIDENT
    assert ranked[1].verdict in {Verdict.POSSIBLE, Verdict.UNCERTAIN}


def test_single_engine_never_confident():
    g = group("A a", 1, cand("plantid", "A a", 0.99, 1))
    ranked = rank_groups(
        [g], responding_providers=["plantid"], cfg=CFG, image_quality=1.0, geo={"gbif:1": geo_evidence(50, 500, CFG)}
    )
    assert ranked[0].verdict != Verdict.CONFIDENT
    assert any("only one independent" in e for e in ranked[0].explanation)


def test_claude_visual_does_not_count_as_independent_engine():
    g = group("A a", 1, cand("plantid", "A a", 0.95, 1), cand("claude_visual", "A a", 0.95, 1))
    ranked = rank_groups(
        [g],
        responding_providers=["plantid", "claude_visual"],
        cfg=CFG,
        image_quality=1.0,
        geo={"gbif:1": geo_evidence(50, 500, CFG)},
    )
    assert ranked[0].verdict == Verdict.PROBABLE


def test_disagreement_lowers_verdict():
    a = group("A a", 1, cand("plantid", "A a", 0.6, 1), cand("plantnet", "A a", 0.05, 7))
    b = group("B b", 2, cand("plantnet", "B b", 0.5, 1), cand("plantid", "B b", 0.3, 2))
    ranked = rank_groups([a, b], responding_providers=["plantid", "plantnet"], cfg=CFG, image_quality=0.8)
    assert ranked[0].verdict != Verdict.CONFIDENT


def test_geo_evidence_never_claims_absence():
    ev = geo_evidence(0, 0, CFG)
    assert ev.score is not None and ev.score > 0
    assert "NOT proof of absence" in ev.note
    assert geo_evidence(None, None, CFG).score is None
    assert geo_evidence(10, 50, CFG).score == 1.0
    assert geo_evidence(2, 50, CFG).score == 0.75


def test_taxonomy_score_levels():
    assert taxonomy_score(res("A a", 1))[0] == 1.0
    assert taxonomy_score(res("A a", 1, status=TaxonomicStatus.SYNONYM))[0] < 1.0
    assert taxonomy_score(res("A a", 1, match="FUZZY"))[0] == 0.6
    assert taxonomy_score(None)[0] == 0.3
