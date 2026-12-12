# backend/api/valuations.py
from __future__ import annotations

import logging
import re

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, status

from application.services.valuation_service import ValuationService
from dependencies import (
    get_current_user_dep,
    get_user_repository,
    get_valuation_service,
    limiter,
)
from domain.models.valuation_dcf import DcfRequestOverrides, DcfResponse  # ✅ NEW
from domain.models.valuation_ddm import DdmRequestOverrides, DdmResponse
from domain.models.valuation_owner_earnings import (
    OwnerEarningsRequestOverrides,
    OwnerEarningsResponse,
)
from domain.models.valuation_residual_income import (
    ResidualIncomeRequestOverrides,
    ResidualIncomeResponse,
)
from domain.models.valuation_rule1 import Rule1RequestOverrides, Rule1Response
from infrastructure.repositories.supabase_repository import SupabaseUserRepository

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/valuations", tags=["Valuations"])

_SYMBOL_RE = re.compile(r"^[A-Z0-9.\-]{1,10}$")


@router.get(
    "/{symbol}/overview",
    summary="Cross-method valuation overview with AI recommendation.",
)
@limiter.limit("30/minute")
async def get_valuation_overview(
    request: Request,
    symbol: str,
    user=Depends(get_current_user_dep),
    valuation_service: ValuationService = Depends(get_valuation_service),
) -> dict:
    try:
        sym = _normalize_symbol(symbol)
        result = await valuation_service.get_valuation_overview(sym)
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error("get_valuation_overview failed for %s: %s", symbol, e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Overview fetch failed.",
        )

def _extract_auth_id(user_payload: dict) -> str | None:
    if not isinstance(user_payload, dict):
        return None
    return user_payload.get("uid") or user_payload.get("user_id") or user_payload.get("sub")


def _resolve_internal_user_id(user_payload: dict, user_repo: SupabaseUserRepository) -> int | None:
    auth_id = _extract_auth_id(user_payload)
    if not auth_id:
        return None
    row = user_repo.find_by_firebase_uid(auth_id)
    try:
        return int(row["user_id"]) if row and row.get("user_id") is not None else None
    except Exception:
        return None


def _normalize_symbol(symbol: str) -> str:
    s = (symbol or "").strip().upper()
    if not _SYMBOL_RE.match(s):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid symbol format.")
    return s

# ── Rule #1 ───────────────────────────────────────────────────────────────────
@router.get(
    "/{symbol}/rule1",
    response_model=Rule1Response,
    summary="Return last cached Rule #1 valuation. 404 if never computed.",
)
@limiter.limit("60/minute")
async def get_rule1_cached(
    request: Request,
    symbol: str,
    user=Depends(get_current_user_dep),
    valuation_service: ValuationService = Depends(get_valuation_service),
) -> Rule1Response:
    try:
        sym = _normalize_symbol(symbol)
        result = await valuation_service.get_rule1_cached(sym)
        if result is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No Rule #1 valuation computed yet. POST to trigger computation.",
            )
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error("get_rule1_cached failed for %s: %s", symbol, e, exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Cache read failed.")

@router.post(
    "/{symbol}/rule1",
    response_model=Rule1Response,
    summary="Compute or return cached Phil Town Rule #1 valuation with diagnostics",
)
@limiter.limit("10/minute")
async def compute_rule1_valuation(
    request: Request,
    symbol: str,
    overrides: Rule1RequestOverrides = Body(default_factory=Rule1RequestOverrides),
    force: bool = Query(default=False, description="If true, recompute even when cached result is fresh."),
    user=Depends(get_current_user_dep),
    user_repo: SupabaseUserRepository = Depends(get_user_repository),
    valuation_service: ValuationService = Depends(get_valuation_service),
) -> Rule1Response:
    try:
        sym = _normalize_symbol(symbol)
        internal_user_id = _resolve_internal_user_id(user, user_repo)
        return await valuation_service.compute_rule1_if_stale(sym, internal_user_id, overrides, force=force)
    except HTTPException:
        raise
    except ValueError as ve:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(ve)) from ve
    except Exception as e:
        logger.error("Rule #1 valuation failed for %s: %s", symbol, e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Valuation unavailable due to missing market data or financials.",
        ) from e

@router.get(
    "/{symbol}/rule1/history",
    summary="Recent Rule #1 valuation runs. Returns empty list when none exist.",
)
@limiter.limit("30/minute")
async def get_rule1_history(
    request: Request,
    symbol: str,
    user=Depends(get_current_user_dep),
    valuation_service: ValuationService = Depends(get_valuation_service),
):
    try:
        sym = _normalize_symbol(symbol)
        items = await valuation_service.repo.get_rule1_history(sym)
        return {"symbol": sym, "items": items or []}
    except HTTPException:
        raise
    except Exception as e:
        # BE-06: a repository failure is NOT an empty history. Surface it so
        # outages are visible; empty arrays mean "genuinely no history".
        logger.error("Rule #1 history read failed for %s: %s", symbol, e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="History read failed.",
        ) from e


# ── DDM ───────────────────────────────────────────────────────────────────────
@router.get(
    "/{symbol}/ddm",
    response_model=DdmResponse,
    summary="Return last cached DDM valuation. 404 if never computed.",
)
@limiter.limit("60/minute")
async def get_ddm_cached(
    request: Request,
    symbol: str,
    variant: str = Query(default="gordon", description="gordon | two_stage"),
    user=Depends(get_current_user_dep),
    valuation_service: ValuationService = Depends(get_valuation_service),
) -> DdmResponse:
    try:
        sym = _normalize_symbol(symbol)
        v = (variant or "gordon").strip().lower()
        if v not in {"gordon", "two_stage"}:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid variant.")
        result = await valuation_service.get_ddm_cached(sym, variant=v)
        if result is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No DDM valuation computed yet. POST to trigger computation.",
            )
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error("get_ddm_cached failed for %s: %s", symbol, e, exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Cache read failed.")


@router.post(
    "/{symbol}/ddm",
    response_model=DdmResponse,
    summary="Compute or return cached Dividend Discount Model (DDM) valuation (Gordon or Two-Stage)",
)
@limiter.limit("10/minute")
async def compute_ddm_valuation(
    request: Request,
    symbol: str,
    variant: str = Query(default="gordon", description="DDM variant: gordon | two_stage"),
    overrides: DdmRequestOverrides = Body(default_factory=DdmRequestOverrides),
    force: bool = Query(default=False, description="If true, recompute even when cached result is fresh."),
    user=Depends(get_current_user_dep),
    user_repo: SupabaseUserRepository = Depends(get_user_repository),
    valuation_service: ValuationService = Depends(get_valuation_service),
) -> DdmResponse:
    try:
        sym = _normalize_symbol(symbol)
        v = (variant or "gordon").strip().lower()
        if v not in {"gordon", "two_stage"}:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid variant. Use gordon|two_stage.")
        internal_user_id = _resolve_internal_user_id(user, user_repo)
        return await valuation_service.compute_ddm_if_stale(sym, internal_user_id, variant=v, overrides=overrides, force=force)
    except HTTPException:
        raise
    except ValueError as ve:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(ve)) from ve
    except Exception as e:
        logger.error("DDM valuation failed for %s: %s", symbol, e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="DDM valuation unavailable due to missing dividend or financial data.",
        ) from e


@router.get(
    "/{symbol}/ddm/history",
    summary="Recent DDM valuation runs (method-specific). Returns empty list when none exist.",
)
@limiter.limit("30/minute")
async def get_ddm_history(
    request: Request,
    symbol: str,
    variant: str = Query(default="gordon", description="gordon | two_stage"),
    user=Depends(get_current_user_dep),
    valuation_service: ValuationService = Depends(get_valuation_service),
):
    try:
        sym = _normalize_symbol(symbol)
        v = (variant or "gordon").strip().lower()
        if v not in {"gordon", "two_stage"}:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid variant. Use gordon|two_stage.")
        method = "ddm_gordon" if v == "gordon" else "ddm_two_stage"
        items = await valuation_service.repo.get_ddm_history(sym, method=method)
        return {"symbol": sym, "items": items or []}
    except HTTPException:
        raise
    except Exception as e:
        # BE-06: distinguish a failed read from a genuinely empty history.
        logger.error("DDM history read failed for %s: %s", symbol, e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="History read failed.",
        ) from e


# ── DCF ───────────────────────────────────────────────────────────────────────
@router.get(
    "/{symbol}/dcf",
    response_model=DcfResponse,
    summary="Return last cached DCF valuation. 404 if never computed.",
)
@limiter.limit("60/minute")
async def get_dcf_cached(
    request: Request,
    symbol: str,
    user=Depends(get_current_user_dep),
    valuation_service: ValuationService = Depends(get_valuation_service),
) -> DcfResponse:
    try:
        sym = _normalize_symbol(symbol)
        result = await valuation_service.get_dcf_cached(sym)
        if result is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No DCF valuation computed yet. POST to trigger computation.",
            )
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error("get_dcf_cached failed for %s: %s", symbol, e, exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Cache read failed.")

@router.post(
    "/{symbol}/dcf",
    response_model=DcfResponse,
    summary="Compute or return cached Discounted Cash Flow (DCF) valuation (Perpetuity Growth or Exit Multiple terminal value)",
)
@limiter.limit("10/minute")
async def compute_dcf_valuation(
    request: Request,
    symbol: str,
    overrides: DcfRequestOverrides = Body(default_factory=DcfRequestOverrides),
    force: bool = Query(default=False, description="If true, recompute even when cached result is fresh."),
    user=Depends(get_current_user_dep),
    user_repo: SupabaseUserRepository = Depends(get_user_repository),
    valuation_service: ValuationService = Depends(get_valuation_service),
) -> DcfResponse:
    try:
        sym = _normalize_symbol(symbol)
        internal_user_id = _resolve_internal_user_id(user, user_repo)
        return await valuation_service.compute_dcf_if_stale(sym, internal_user_id, overrides=overrides, force=force)
    except HTTPException:
        raise
    except ValueError as ve:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(ve)) from ve
    except Exception as e:
        logger.error("DCF valuation failed for %s: %s", symbol, e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="DCF valuation unavailable due to missing cash flow, financials, or assumptions.",
        ) from e

@router.get(
    "/{symbol}/dcf/history",
    summary="Recent DCF valuation runs. Returns empty list when none exist.",
)
@limiter.limit("30/minute")
async def get_dcf_history(
    request: Request,
    symbol: str,
    user=Depends(get_current_user_dep),
    valuation_service: ValuationService = Depends(get_valuation_service),
):
    try:
        sym = _normalize_symbol(symbol)
        items = await valuation_service.repo.get_dcf_history(sym, method="dcf")
        return {"symbol": sym, "items": items or []}
    except HTTPException:
        raise
    except Exception as e:
        # BE-06: distinguish a failed read from a genuinely empty history.
        logger.error("DCF history read failed for %s: %s", symbol, e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="History read failed.",
        ) from e



# ── Owner Earnings ────────────────────────────────────────────────────────────
@router.get(
    "/{symbol}/owner_earnings",
    response_model=OwnerEarningsResponse,
    summary="Return last cached Owner Earnings valuation. 404 if never computed.",
)
@limiter.limit("60/minute")
async def get_owner_earnings_cached(
    request: Request,
    symbol: str,
    user=Depends(get_current_user_dep),
    valuation_service: ValuationService = Depends(get_valuation_service),
) -> OwnerEarningsResponse:
    try:
        sym = _normalize_symbol(symbol)
        result = await valuation_service.get_owner_earnings_cached(sym)
        if result is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No Owner Earnings valuation computed yet. POST to trigger computation.",
            )
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error("get_owner_earnings_cached failed for %s: %s", symbol, e, exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Cache read failed.")

@router.post(
    "/{symbol}/owner_earnings",
    response_model=OwnerEarningsResponse,
    summary=(
        "Compute or return cached Owner Earnings (Buffett Method) valuation. "
        "OE = Net Income + D&A − Maintenance Capex, discounted to enterprise value."
    ),
)
@limiter.limit("10/minute")
async def compute_owner_earnings_valuation(
    request: Request,
    symbol: str,
    overrides: OwnerEarningsRequestOverrides = Body(
        default_factory=OwnerEarningsRequestOverrides
    ),
    force: bool = Query(
        default=False,
        description="If true, recompute even when cached result is fresh.",
    ),
    user=Depends(get_current_user_dep),
    user_repo: SupabaseUserRepository = Depends(get_user_repository),
    valuation_service: ValuationService = Depends(get_valuation_service),
) -> OwnerEarningsResponse:
    try:
        sym = _normalize_symbol(symbol)
        internal_user_id = _resolve_internal_user_id(user, user_repo)
        return await valuation_service.compute_owner_earnings_if_stale(
            sym, internal_user_id, overrides=overrides, force=force
        )
    except HTTPException:
        raise
    except ValueError as ve:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(ve)
        ) from ve
    except Exception as e:
        logger.error(
            "Owner Earnings valuation failed for %s: %s", symbol, e, exc_info=True
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Owner Earnings valuation unavailable due to missing income, "
                "cash flow, or financial data."
            ),
        ) from e


@router.get(
    "/{symbol}/owner_earnings/history",
    summary=(
        "Recent Owner Earnings valuation runs. "
        "Returns empty list when none exist."
    ),
)
@limiter.limit("30/minute")
async def get_owner_earnings_history(
    request: Request,
    symbol: str,
    user=Depends(get_current_user_dep),
    valuation_service: ValuationService = Depends(get_valuation_service),
):
    try:
        sym = _normalize_symbol(symbol)
        items = await valuation_service.repo.get_owner_earnings_history(sym)
        return {"symbol": sym, "items": items or []}
    except HTTPException:
        raise
    except Exception as e:
        # BE-06: distinguish a failed read from a genuinely empty history.
        logger.error("Owner Earnings history read failed for %s: %s", symbol, e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="History read failed.",
        ) from e


# ── Residual Income ───────────────────────────────────────────────────────────
@router.get(
    "/{symbol}/residual_income",
    response_model=ResidualIncomeResponse,
    summary="Return last cached Residual Income valuation. 404 if never computed.",
)
@limiter.limit("60/minute")
async def get_residual_income_cached(
    request: Request,
    symbol: str,
    user=Depends(get_current_user_dep),
    valuation_service: ValuationService = Depends(get_valuation_service),
) -> ResidualIncomeResponse:
    try:
        sym = _normalize_symbol(symbol)
        result = await valuation_service.get_residual_income_cached(sym)
        if result is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No Residual Income valuation computed yet. POST to trigger computation.",
            )
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error("get_residual_income_cached failed for %s: %s", symbol, e, exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Cache read failed.")

@router.post(
    "/{symbol}/residual_income",
    response_model=ResidualIncomeResponse,
    summary=(
        "Compute or return cached Residual Income (Economic Profit / Ohlson Model) valuation. "
        "Intrinsic/Share = BV₀/share + PV(EPS − k_e × BV per share)."
    ),
)
@limiter.limit("10/minute")
async def compute_residual_income_valuation(
    request: Request,
    symbol: str,
    overrides: ResidualIncomeRequestOverrides = Body(
        default_factory=ResidualIncomeRequestOverrides
    ),
    force: bool = Query(
        default=False,
        description="If true, recompute even when cached result is fresh.",
    ),
    user=Depends(get_current_user_dep),
    user_repo: SupabaseUserRepository = Depends(get_user_repository),
    valuation_service: ValuationService = Depends(get_valuation_service),
) -> ResidualIncomeResponse:
    try:
        sym = _normalize_symbol(symbol)
        internal_user_id = _resolve_internal_user_id(user, user_repo)
        return await valuation_service.compute_residual_income_if_stale(
            sym, internal_user_id, overrides=overrides, force=force
        )
    except HTTPException:
        raise
    except ValueError as ve:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(ve)
        ) from ve
    except Exception as e:
        logger.error(
            "Residual Income valuation failed for %s: %s", symbol, e, exc_info=True
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Residual Income valuation unavailable due to missing income statement, "
                "balance sheet, or cost of equity inputs."
            ),
        ) from e


@router.get(
    "/{symbol}/residual_income/history",
    summary=(
        "Recent Residual Income valuation runs. "
        "Returns empty list when none exist."
    ),
)
@limiter.limit("30/minute")
async def get_residual_income_history(
    request: Request,
    symbol: str,
    user=Depends(get_current_user_dep),
    valuation_service: ValuationService = Depends(get_valuation_service),
):
    try:
        sym = _normalize_symbol(symbol)
        items = await valuation_service.repo.get_residual_income_history(sym)
        return {"symbol": sym, "items": items or []}
    except HTTPException:
        raise
    except Exception as e:
        # BE-06: distinguish a failed read from a genuinely empty history.
        logger.error("Residual Income history read failed for %s: %s", symbol, e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="History read failed.",
        ) from e
