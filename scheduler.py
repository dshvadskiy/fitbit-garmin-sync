#!/usr/bin/env python3
"""
Scheduler for Fitbit to Garmin Connect sync
Runs sync at specified intervals
"""

import os
import time
import logging
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv
from sync import FitbitGarminSync


def main():
    """Run sync on a schedule"""
    dotenv_path = Path(__file__).resolve().with_name(".env")
    load_dotenv(dotenv_path=dotenv_path)

    # Setup logging
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    logger = logging.getLogger(__name__)

    # Get sync interval from environment (default: 1 hour)
    interval_hours = float(os.getenv("SYNC_INTERVAL_HOURS", "1"))
    interval_seconds = interval_hours * 3600

    logger.info(
        f"Starting Fitbit→Garmin scheduler - sync interval: {interval_hours} hour(s)"
    )
    logger.info("Press Ctrl+C to stop")

    syncer = FitbitGarminSync()

    while True:
        try:
            logger.info(f"\n{'=' * 60}")
            logger.info(f"Scheduled sync at {datetime.now()}")
            logger.info(f"{'=' * 60}")

            syncer.sync()

            logger.info(f"\nNext sync in {interval_hours} hour(s)")
            logger.info(
                f"Sleeping until {datetime.fromtimestamp(time.time() + interval_seconds)}"
            )

            time.sleep(interval_seconds)

        except KeyboardInterrupt:
            logger.info("\nScheduler stopped by user")
            break
        except Exception as e:
            logger.error(f"Error in scheduler: {e}")
            logger.info(f"Retrying in {interval_hours} hour(s)")
            time.sleep(interval_seconds)


if __name__ == "__main__":
    main()
