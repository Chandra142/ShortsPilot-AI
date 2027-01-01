"""Tests for strict zero-budget cost guard and honest pricing estimation."""

from __future__ import annotations

from core.cost_guard import CostGuard, estimate_cost_usd


def test_zero_budget_blocks_unconfirmed_gemini(tmp_settings, tmp_db):
    guard = CostGuard(tmp_settings, tmp_db)
    decision = guard.check_request("gemini", "gemini-helium")
    assert decision.allowed is False
    assert "billing" in decision.reason.lower()


def test_zero_budget_allows_confirmed_free_tier_model(tmp_settings, tmp_db):
    guard = CostGuard(tmp_settings, tmp_db)
    guard.set_gemini_free_tier_confirmed(True)
    assert guard.check_request("gemini", "gemini-helium").allowed is True
    assert guard.check_request("gemini", "gemini-4-hydrogen").allowed is True
    # Paid-only model still strictly blocked!
    assert guard.check_request("gemini", "gemini-nano-banana-3").allowed is False
    assert guard.check_request("gemini", "lyria-4").allowed is False
    # Unverified model strictly blocked in zero-budget mode!
    assert guard.check_request("gemini", "gemini-mystery-future-pro").allowed is False


def test_template_and_ollama_always_zero_local(tmp_settings, tmp_db):
    guard = CostGuard(tmp_settings, tmp_db)
    dec = guard.check_request("template", "offline-template-v1")
    assert dec.allowed is True
    assert dec.estimated_cost_usd == 0.0


def test_pricing_never_fabricated_for_unverified_models():
    cost, basis = estimate_cost_usd("gemini", "gemini-unknown-x", 1000, 1000, free_tier_confirmed=False)
    assert cost is None
    assert basis == "unknown"

    # Verified rate for gemini-4-hydrogen ($1.50/1M in, $7.50/1M out)
    cost2, basis2 = estimate_cost_usd("gemini", "gemini-4-hydrogen", 1_000_000, 1_000_000, free_tier_confirmed=False)
    assert basis2 == "verified_paid_rate"
    assert cost2 == 9.0
