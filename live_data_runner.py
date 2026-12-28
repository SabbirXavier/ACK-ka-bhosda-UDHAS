import getpass
import uvicorn

from config import settings, logger
from core.authentication import KotakAuthenticator
from core.api_client import KotakAPIClient
from core.data_fetcher import KotakDataFetcher
from core.market_data_service import MarketDataService
from core.market_clock import MarketClock
from core.polling_worker import PollingWorker
from core.live_research_engine import LiveResearchEngine
from web.server import app


def main():
    if settings.trading_mode != "PAPER":
        raise RuntimeError("Runner requires TRADING_MODE=PAPER.")

    if settings.is_live_execution_authorized:
        raise RuntimeError("Live execution must remain disabled.")

    required = (
        settings.neo_consumer_key,
        settings.neo_mobile_number,
        settings.neo_ucc,
    )

    if not all(required):
        raise RuntimeError("Required Kotak credentials are missing from .env.")

    mpin = getpass.getpass("Enter Kotak MPIN: ")
    totp = getpass.getpass("Enter current 6-digit TOTP: ")

    authenticator = KotakAuthenticator(
        consumer_key=settings.neo_consumer_key,
        mobile_number=settings.neo_mobile_number,
        ucc=settings.neo_ucc,
        mpin=mpin,
    )

    api = None
    worker = None

    try:
        logger.info("Starting Kotak read-only authentication.")

        session = authenticator.authenticate(totp)

        logger.info("Kotak authentication successful.")

        api = KotakAPIClient(
            access_token=settings.neo_consumer_key,
            session=session,
            access_base_url=session.base_url,
        )

        fetcher = KotakDataFetcher(
            api_client=api,
            endpoints={
                "quotes": (
                    "script-details/1.0/quotes/neosymbol/"
                    "nse_cm|Nifty 50/all"
                ),
                "option_chain": (
                    "market-data/1.0/watchlist/option-chain"
                ),
                "positions": "quick/user/positions",
            },
            enabled_datasets=(
                "quotes",
                "option_chain",
                "positions",
            ),
        )

        service = MarketDataService(
            fetcher=fetcher,
            snapshot_underlying="NIFTY",
            api_poll_interval_seconds=settings.market_poll_interval,
        )

        research_engine = LiveResearchEngine(
            api_poll_interval_seconds=settings.market_poll_interval,
            canonical_spot_symbol=settings.nifty_canonical_symbol,
            spot_symbol_aliases=settings.nifty_symbol_aliases,
        )

        market_clock = MarketClock()

        worker = PollingWorker(
            market_data_service=service,
            interval=settings.market_poll_interval,
            snapshot_callback=research_engine.process_snapshot,
            market_clock=market_clock,
            pause_when_closed=True,
            closed_poll_interval=10.0,
            fetch_kwargs={
                "option_params": {
                    "exchange": "nse_fo",
                    "underlying": "NIFTY",
                    "instrument_type": "option",
                    "count": 40,
                }
            },
        )

        app.state.market_data_service = service
        app.state.polling_worker = worker
        app.state.live_research_engine = research_engine

        logger.info("NIFTY-only live market-data runner starting.")
        logger.info(
            "Target polling interval: %.2f seconds",
            settings.market_poll_interval,
        )
        logger.info("Live order execution: DISABLED.")
        logger.info("Post-market auto-pause guard: ENABLED (09:15-15:30 IST).")

        uvicorn.run(
            app,
            host=settings.host,
            port=settings.port,
            log_level=settings.log_level.lower(),
            reload=False,
        )

    finally:
        if worker is not None:
            worker.stop(timeout=10.0)

        if api is not None:
            api.http.close()

        authenticator.clear_session()
        authenticator.mpin = ""

        authenticator.http.close()

        app.state.polling_worker = None
        app.state.market_data_service = None
        app.state.live_research_engine = None

        logger.info("Kotak session and local HTTP resources cleaned up.")


if __name__ == "__main__":
    main()
