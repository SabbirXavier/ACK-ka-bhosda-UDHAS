from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from config import settings, logger
from database.db import check_database, init_database
from core.market_clock import MarketClock
from core.exchange_calendar import get_calendar_data
from intelligence.research_api import build_combined_research
from intelligence.at_time import evaluate_at_time, list_available_dates
from intelligence.sprint2_api import build_sprint2_intelligence
from intelligence.master_dashboard import (
    black_scholes_greeks,
    calculate_indian_fno_charges,
    get_master_overview,
    list_indices,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    tables = init_database()

    app.state.database_tables = len(tables)

    if not hasattr(app.state, "market_data_service"):
        app.state.market_data_service = None

    app.state.market_clock = MarketClock()
    app.state.market_clock_timezone = __import__(
        "zoneinfo"
    ).ZoneInfo("Asia/Kolkata")

    worker = getattr(app.state, "polling_worker", None)
    worker_started = False

    if worker is not None:
        worker_started = worker.start()
        logger.info(
            "Market-data polling worker startup requested | Started: %s",
            worker_started,
        )

    logger.info(
        "MARKET BRAIN API started | Tables: %s",
        len(tables),
    )

    try:
        yield
    finally:
        if worker is not None and worker_started:
            stopped = worker.stop(timeout=10.0)
            logger.info(
                "Market-data polling worker stopped | Confirmed: %s",
                stopped,
            )

        logger.info("MARKET BRAIN API shutdown complete")

app = FastAPI(
    title=settings.app_name,
    description="MARKET BRAIN Trading Intelligence API",
    version="0.2.0",
    lifespan=lifespan
)

app.mount(
    "/static",
    StaticFiles(directory="web/static"),
    name="static",
)


@app.get("/")
def home():
    return FileResponse("web/templates/dashboard.html")


@app.get("/guide")
def mobile_guide():
    return FileResponse("mobile_setup_guide.html")


@app.get("/VERSION.json")
def app_version():
    return FileResponse("VERSION.json")


@app.get("/health")
def health():
    database_status = check_database()

    return {
        "status": "ok",
        "phase": "02_MARKET_DATA_INTEGRATION",
        "app": settings.app_name,
        "trading_mode": settings.trading_mode,
        "live_execution_authorized": (
            settings.is_live_execution_authorized
        ),
        "database_connected": database_status["connected"],
        "database_journal_mode": database_status["journal_mode"],
        "database_tables": app.state.database_tables,
        "timestamp": datetime.now(timezone.utc).isoformat()
    }


@app.get("/api/status")
def api_status():
    return {
        "app": settings.app_name,
        "trading_mode": settings.trading_mode,
        "live_execution_authorized": (
            settings.is_live_execution_authorized
        ),
        "paper_capital": settings.paper_initial_capital,
        "market_data_configured": (
            app.state.market_data_service is not None
        )
    }


@app.get("/api/market-data")
def market_data():
    service = app.state.market_data_service

    if service is None:
        raise HTTPException(
            status_code=503,
            detail="Market-data service is not configured."
        )

    snapshot = service.get_latest_snapshot()

    if snapshot is None:
        raise HTTPException(
            status_code=503,
            detail="No market-data snapshot is available."
        )

    return {
        "snapshot_id": snapshot.snapshot_id,
        "created_at": snapshot.created_at,
        "all_successful": snapshot.all_successful,
        "quotes": snapshot.quotes,
        "option_chain": snapshot.option_chain,
        "positions": snapshot.positions,
        "datasets": {
            name: asdict(status)
            for name, status in snapshot.dataset_status.items()
        }
    }


@app.get("/api/market-health")
def market_health():
    service = app.state.market_data_service

    if service is None:
        return {
            "configured": False,
            "state": "OFFLINE",
            "message": "Market-data service is not configured."
        }

    status = service.get_service_status()

    return {
        "configured": True,
        "health": asdict(status["health"]),
        "latest_snapshot_id": status["latest_snapshot_id"],
        "datasets": status["datasets"],
        "position_monitor": service.get_position_monitor_status(),
        "persistence": {
            "enabled": bool(
                getattr(service, "snapshot_underlying", None)
            ),
            "latest_record_id": getattr(
                service, "_latest_persisted_id", None
            ),
            "latest_error": getattr(
                service, "_latest_persistence_error", None
            )
        }
    }



@app.get("/api/polling-status")
def polling_status():
    worker = getattr(app.state, "polling_worker", None)

    if worker is None:
        return {
            "configured": False,
            "running": False,
            "message": "Polling worker is not configured.",
        }

    return {
        "configured": True,
        **worker.get_status(),
    }


@app.get("/api/market-session")
def market_session():
    status = app.state.market_clock.get_status()
    return asdict(status)



@app.get("/api/market-calendar")
def market_calendar(year: int = None):
    selected_year = year or datetime.now(
        app.state.market_clock_timezone
    ).year

    if selected_year < 2020 or selected_year > 2100:
        raise HTTPException(
            status_code=400,
            detail="Year must be between 2020 and 2100."
        )

    return get_calendar_data(selected_year)


@app.get("/api/live-research")
def live_research():
    engine = getattr(app.state, "live_research_engine", None)

    if engine is None:
        return {
            "configured": False,
            "status": "WAITING_FOR_DATA",
            "message": "Live research engine is not configured.",
            "execution_enabled": False,
        }

    return {
        "configured": True,
        **engine.get_status(),
    }

@app.get("/api/combined-research")
def combined_research(limit: int = 1200):
    if limit < 1 or limit > 1200:
        raise HTTPException(
            status_code=400,
            detail="Limit must be between 1 and 1200.",
        )
    try:
        return build_combined_research(
            underlying="NIFTY",
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        logger.exception("Combined research endpoint failed.")
        raise HTTPException(
            status_code=500,
            detail="Combined research data is temporarily unavailable.",
        )


@app.get("/api/sprint2-intelligence")
def sprint2_intelligence(
    limit: int = 1200,
    delta_basis: str = "bar",
    allow_stale: bool = False,
):
    if limit < 1 or limit > 1200:
        raise HTTPException(
            status_code=400,
            detail="Limit must be between 1 and 1200.",
        )
    if delta_basis not in ("bar", "prev_close"):
        raise HTTPException(
            status_code=400,
            detail="delta_basis must be 'bar' or 'prev_close'.",
        )
    try:
        return build_sprint2_intelligence(
            underlying="NIFTY",
            limit=limit,
            delta_basis=delta_basis,
            allow_stale=allow_stale,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        logger.exception("Sprint 2 intelligence endpoint failed.")
        raise HTTPException(
            status_code=500,
            detail="Sprint 2 intelligence data is temporarily unavailable.",
        )


@app.get("/api/available-dates")
def api_available_dates(underlying: str = "NIFTY"):
    return {
        "status": "OK",
        "underlying": underlying,
        "dates": list_available_dates(underlying=underlying),
    }


@app.get("/api/sprint2-at-time")
def api_sprint2_at_time(
    date: str,
    time: str,
    underlying: str = "NIFTY",
):
    try:
        return evaluate_at_time(
            trade_date=date,
            ist_time=time,
            underlying=underlying,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid date or IST time format (use YYYY-MM-DD and HH:MM): {exc}",
        )


@app.get("/api/indices")
def api_indices(exchange: str = "ALL"):
    return {
        "status": "OK",
        "exchange": exchange.upper(),
        "indices": list_indices(exchange=exchange),
    }


@app.get("/api/master-overview")
def api_master_overview(index: str = "NIFTY"):
    try:
        return get_master_overview(index_id=index)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/greeks")
def api_greeks(
    spot: float,
    strike: float,
    dte: float = 3.0,
    iv: float = 14.0,
    option_type: str = "CE",
):
    if option_type.upper() not in ("CE", "PE"):
        raise HTTPException(status_code=400, detail="option_type must be CE or PE")
    return black_scholes_greeks(
        spot=spot,
        strike=strike,
        dte_days=dte,
        iv_pct=iv,
        option_type=option_type,
    )


@app.get("/api/charges")
def api_charges(
    buy: float,
    sell: float,
    qty: int,
    exchange: str = "NSE",
):
    return calculate_indian_fno_charges(
        buy_price=buy,
        sell_price=sell,
        quantity=qty,
        exchange=exchange,
    )
