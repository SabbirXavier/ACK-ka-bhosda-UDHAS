import uvicorn

from config import settings, logger


def main():

    logger.info("=" * 50)
    logger.info("STARTING MARKET BRAIN")
    logger.info("Trading mode: %s", settings.trading_mode)
    logger.info(
        "Live execution authorized: %s",
        settings.is_live_execution_authorized
    )
    logger.info("=" * 50)

    uvicorn.run(
        "web.server:app",
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
        reload=False
    )


if __name__ == "__main__":
    main()
