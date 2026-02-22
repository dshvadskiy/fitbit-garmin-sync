#!/usr/bin/env python3
"""
Fitbit to Garmin Connect Weight Sync
Fetches weight data from Fitbit API and uploads to Garmin Connect
"""

import argparse
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
from dotenv import load_dotenv

try:
    from fitbit_client import FitbitClient, FitbitAuthError, FitbitAPIError
    from garminconnect import Garmin
except ImportError:
    print(
        "ERROR: Required packages not installed. Run: pip install -r requirements.txt"
    )
    sys.exit(1)


class FitbitGarminSync:
    """Syncs weight data from Fitbit to Garmin Connect"""

    def __init__(self, history_days: int = 7, max_entries: Optional[int] = None):
        """Initialize the sync service with credentials from environment

        Args:
            history_days: Number of days to look back in history for weight entries
            max_entries: Maximum number of entries to import (None for unlimited)
        """
        self.history_days = history_days
        self.max_entries = max_entries

        dotenv_path = Path(__file__).resolve().with_name(".env")
        load_dotenv(dotenv_path=dotenv_path)

        # Setup logging
        import logging

        log_level = os.getenv("LOG_LEVEL", "INFO")
        logging.basicConfig(
            level=getattr(logging, log_level),
            format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        )
        self.logger = logging.getLogger(__name__)

        # Fitbit credentials
        self.fitbit_client_id = os.getenv("FITBIT_CLIENT_ID")
        self.fitbit_client_secret = os.getenv("FITBIT_CLIENT_SECRET")
        self.fitbit_redirect_uri = os.getenv(
            "FITBIT_REDIRECT_URI", "http://localhost:8080/callback"
        )

        # Garmin credentials
        self.garmin_email = os.getenv("GARMIN_EMAIL")
        self.garmin_password = os.getenv("GARMIN_PASSWORD")

        # Validate credentials
        self._validate_credentials()

        # Initialize clients
        self.fitbit_client: Optional[FitbitClient] = None
        self.garmin_client: Optional[Garmin] = None

    def _validate_credentials(self):
        """Validate that all required credentials are present"""
        required = {
            "FITBIT_CLIENT_ID": self.fitbit_client_id,
            "FITBIT_CLIENT_SECRET": self.fitbit_client_secret,
            "GARMIN_EMAIL": self.garmin_email,
            "GARMIN_PASSWORD": self.garmin_password,
        }

        missing = [k for k, v in required.items() if not v]
        if missing:
            raise ValueError(f"Missing required credentials: {', '.join(missing)}")

    def connect_fitbit(self) -> bool:
        """Connect to Fitbit API"""
        try:
            self.logger.info("Connecting to Fitbit...")
            assert self.fitbit_client_id is not None
            assert self.fitbit_client_secret is not None
            self.fitbit_client = FitbitClient(
                self.fitbit_client_id,
                self.fitbit_client_secret,
                self.fitbit_redirect_uri,
            )

            if not self.fitbit_client.is_authenticated():
                self.logger.error(
                    "Not authenticated with Fitbit. Run: python fitbit_auth.py"
                )
                return False

            self.logger.info("Fitbit connection successful")
            return True

        except Exception as e:
            self.logger.error(f"Error connecting to Fitbit: {e}")
            return False

    def connect_garmin(self) -> bool:
        """Connect to Garmin Connect with token persistence and MFA support"""
        try:
            self.logger.info("Connecting to Garmin Connect...")
            assert self.garmin_email is not None
            assert self.garmin_password is not None

            # Set up token storage path
            tokenstore = os.getenv("GARMINTOKENS", "~/.garminconnect")
            tokenstore_path = Path(tokenstore).expanduser()
            tokenstore_path.parent.mkdir(parents=True, exist_ok=True)

            self.garmin_client = Garmin(
                self.garmin_email, self.garmin_password, return_on_mfa=True
            )

            # Try to login with stored tokens first
            try:
                self.garmin_client.login(str(tokenstore_path))
                self.logger.info("Garmin Connect login successful (using saved tokens)")
                return True
            except Exception:
                self.logger.info("No valid saved tokens, attempting fresh login...")

            # Fresh login with potential MFA
            result1, result2 = self.garmin_client.login()

            if result1 == "needs_mfa":
                self.logger.warning("MFA (Multi-Factor Authentication) required!")
                mfa_code = input("Enter MFA code from your email/phone: ").strip()
                assert isinstance(result2, dict)
                assert self.garmin_client is not None
                self.garmin_client.resume_login(result2, mfa_code)
                # Save tokens after successful MFA login
                self.logger.info("Saving tokens for future use...")
                self.garmin_client.garth.dump(str(tokenstore_path))

            self.logger.info("Garmin Connect login successful")
            return True

        except Exception as e:
            self.logger.error(f"Error connecting to Garmin Connect: {e}")
            return False

    def get_weight_data_range(self) -> List[Dict[str, Any]]:
        """Retrieve all weight measurements from Fitbit API within the history window"""
        try:
            assert self.fitbit_client is not None

            # Calculate date range
            end_date = datetime.now()
            start_date = end_date - timedelta(days=self.history_days)

            end_date_str = end_date.strftime("%Y-%m-%d")
            start_date_str = start_date.strftime("%Y-%m-%d")

            max_info = f" (max {self.max_entries} entries)" if self.max_entries else ""
            self.logger.info(
                f"Fetching weight data from Fitbit for {start_date_str} to {end_date_str} "
                f"({self.history_days} days lookback){max_info}..."
            )

            weight_logs = self.fitbit_client.get_weight_logs_range(
                start_date_str, end_date_str
            )

            if not weight_logs:
                self.logger.warning(
                    "No weight data found in Fitbit for the specified period"
                )
                return []

            # Convert all entries to the standard format
            weight_data_list = []
            for entry in weight_logs:
                weight_data = {
                    "timestamp": datetime.fromisoformat(
                        entry["date"].replace("Z", "+00:00")
                    )
                    if "Z" in entry.get("date", "")
                    else datetime.strptime(entry["date"], "%Y-%m-%d"),
                    "weight": entry.get("weight"),  # Already in kg from Fitbit
                    "body_fat": entry.get("fat"),
                    "bmi": entry.get("bmi"),
                    "log_id": entry.get("logId"),
                    "source": entry.get("source"),
                }

                # Remove None values but keep the entry
                weight_data = {k: v for k, v in weight_data.items() if v is not None}
                weight_data_list.append(weight_data)

            # Keep only the latest entry per date (Garmin only stores one per day)
            # Sort by log_id (which is a timestamp) and keep the last one for each date
            date_groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
            for entry in weight_data_list:
                date_str = entry["timestamp"].strftime("%Y-%m-%d")
                date_groups[date_str].append(entry)

            # Keep only the latest entry per date (highest log_id = most recent)
            weight_data_list = []
            for date_str, entries in date_groups.items():
                # Sort by log_id (timestamp) descending and take the first
                latest = max(entries, key=lambda x: x.get("log_id", 0))
                weight_data_list.append(latest)
                if len(entries) > 1:
                    self.logger.debug(
                        f"Date {date_str}: {len(entries)} entries, keeping latest (log_id={latest.get('log_id')})"
                    )

            # Limit entries if max_entries is specified
            if self.max_entries and len(weight_data_list) > self.max_entries:
                self.logger.info(
                    f"Limiting entries from {len(weight_data_list)} to {self.max_entries}"
                )
                weight_data_list = weight_data_list[: self.max_entries]

            self.logger.info(
                f"Retrieved {len(weight_data_list)} weight entries from Fitbit"
            )

            # Debug: show what Fitbit has
            for entry in weight_data_list:
                date_str = entry["timestamp"].strftime("%Y-%m-%d")
                weight = entry.get("weight")
                self.logger.debug(f"  Fitbit {date_str}: {weight}kg")

            return weight_data_list

        except FitbitAPIError as e:
            self.logger.error(f"Fitbit API error: {e}")
            return []
        except Exception as e:
            self.logger.error(f"Error getting weight data: {e}")
            return []

    def get_garmin_existing_records(
        self, start_date: datetime, end_date: datetime
    ) -> Dict[str, List[Tuple[datetime, float]]]:
        """Fetch existing body composition records from Garmin for the date range

        Returns a dict mapping date strings to lists of (timestamp, weight) tuples
        """
        existing_records: Dict[str, List[Tuple[datetime, float]]] = defaultdict(list)

        if not self.garmin_client:
            self.logger.error("Garmin client not connected")
            return existing_records

        try:
            self.logger.info("Fetching existing body composition data from Garmin...")

            # Iterate through each day in the range
            current_date = start_date
            while current_date <= end_date:
                date_str = current_date.strftime("%Y-%m-%d")

                try:
                    body_comp = self.garmin_client.get_body_composition(date_str)

                    if body_comp and isinstance(body_comp, dict):
                        # Garmin returns dict with dateWeightList containing records
                        # Weight is in grams, need to convert to kg
                        records = body_comp.get("dateWeightList", [])

                        for record in records:
                            if isinstance(record, dict):
                                # timestampGMT is in milliseconds since epoch
                                timestamp_ms = record.get("timestampGMT")
                                weight_g = record.get("weight")

                                if timestamp_ms is not None and weight_g is not None:
                                    try:
                                        # Convert milliseconds to datetime
                                        timestamp = datetime.fromtimestamp(
                                            timestamp_ms / 1000
                                        )
                                        # Convert grams to kg
                                        weight_kg = weight_g / 1000.0
                                        existing_records[date_str].append(
                                            (timestamp, weight_kg)
                                        )
                                    except (ValueError, TypeError):
                                        continue
                except Exception as e:
                    # Log but continue if a specific day fails
                    self.logger.warning(f"Could not fetch data for {date_str}: {e}")

                current_date += timedelta(days=1)

            total_records = sum(len(recs) for recs in existing_records.values())
            self.logger.info(f"Found {total_records} existing records in Garmin")

            # Debug: show what Garmin has
            for date_str, recs in sorted(existing_records.items()):
                for ts, weight in recs:
                    self.logger.debug(f"  Garmin {date_str}: {weight}kg")

        except Exception as e:
            self.logger.error(f"Error fetching Garmin body composition data: {e}")

        return existing_records

    def record_exists_in_garmin(
        self,
        weight_data: Dict[str, Any],
        existing_records: Dict[str, List[Tuple[datetime, float]]],
    ) -> bool:
        """Check if a weight record already exists in Garmin based on timestamp and weight

        Args:
            weight_data: The Fitbit weight entry to check
            existing_records: Dict of existing Garmin records by date

        Returns:
            True if the record exists, False otherwise
        """
        timestamp = weight_data.get("timestamp")
        weight = weight_data.get("weight")

        if not timestamp or weight is None:
            return False

        date_str = timestamp.strftime("%Y-%m-%d")

        if date_str not in existing_records:
            return False

        # Check if there's a record with the same weight on the same date
        # Note: Fitbit only provides date precision (no time), so we compare
        # by date + weight only, ignoring the time component
        for existing_ts, existing_weight in existing_records[date_str]:
            # Check if weights match (with small tolerance for floating point)
            if abs(existing_weight - weight) < 0.01:
                return True

        return False

    def upload_to_garmin(self, weight_data: Dict[str, Any]) -> bool:
        """Upload weight data to Garmin Connect using FIT file"""
        try:
            timestamp_raw = weight_data.get("timestamp", datetime.now())
            # Convert timestamp to string format Garmin expects
            if isinstance(timestamp_raw, datetime):
                timestamp = timestamp_raw.strftime("%Y-%m-%d %H:%M:%S")
            else:
                timestamp = str(timestamp_raw)

            # Prepare data for Garmin (convert to proper units)
            # Weight should be in kg, percentages as floats
            garmin_data = {
                "weight": weight_data.get("weight"),  # Assuming already in kg
                "percent_fat": weight_data.get("body_fat"),
                "bmi": weight_data.get("bmi"),
            }

            # Remove None values
            garmin_data = {k: v for k, v in garmin_data.items() if v is not None}

            self.logger.info(f"Uploading weight data to Garmin Connect...")
            assert self.garmin_client is not None
            # Upload using the add_body_composition method
            # This creates a FIT file and uploads it automatically
            result = self.garmin_client.add_body_composition(timestamp, **garmin_data)

            self.logger.info(f"Upload successful: {result}")
            return True

        except Exception as e:
            self.logger.error(f"Error uploading to Garmin: {e}")
            return False

    def sync(self) -> bool:
        """Perform a sync operation for the specified history window

        Returns:
            True if sync completed successfully, False otherwise
        """
        self.logger.info("=" * 50)
        self.logger.info("Starting Fitbit to Garmin sync")
        self.logger.info("=" * 50)

        # Connect to Fitbit
        if not self.connect_fitbit():
            return False

        # Get all weight data from the history window
        weight_data_list = self.get_weight_data_range()
        if not weight_data_list:
            self.logger.warning("No weight data to sync")
            return False

        # Connect to Garmin
        if not self.connect_garmin():
            return False

        # Calculate date range for checking existing records
        end_date = datetime.now()
        start_date = end_date - timedelta(days=self.history_days)

        # Fetch existing records from Garmin
        existing_records = self.get_garmin_existing_records(start_date, end_date)

        # Track which log_ids have been processed in this sync run
        # to avoid uploading the same Fitbit entry multiple times
        processed_log_ids: Set[int] = set()

        # Track statistics
        original_count = len(weight_data_list)
        imported_count = 0
        skipped_count = 0

        # Process each weight entry
        for weight_data in weight_data_list:
            timestamp = weight_data.get("timestamp")
            log_id = weight_data.get("log_id")

            if not timestamp:
                self.logger.warning("Skipping entry with no timestamp")
                skipped_count += 1
                continue

            # Check if we've already processed this exact Fitbit entry
            if log_id and log_id in processed_log_ids:
                self.logger.debug(f"Skipping already processed entry: log_id={log_id}")
                skipped_count += 1
                continue

            # Check if record already exists in Garmin
            if self.record_exists_in_garmin(weight_data, existing_records):
                self.logger.info(
                    f"Skipping duplicate record: {timestamp.strftime('%Y-%m-%d %H:%M:%S')}"
                )
                if log_id:
                    processed_log_ids.add(log_id)
                skipped_count += 1
                continue

            # Upload to Garmin
            timestamp_str = timestamp.strftime("%Y-%m-%d %H:%M:%S")
            self.logger.info(f"Uploading weight data for {timestamp_str}...")

            success = self.upload_to_garmin(weight_data)

            if success:
                imported_count += 1
                if log_id:
                    processed_log_ids.add(log_id)
                # Add to existing_records cache to prevent duplicate uploads
                # of the same date+weight within this sync run
                date_str = timestamp.strftime("%Y-%m-%d")
                weight = weight_data.get("weight")
                if weight is not None:
                    existing_records[date_str].append((timestamp, weight))
                self.logger.info(f"Successfully uploaded record for {timestamp_str}")
            else:
                self.logger.warning(f"Failed to upload record for {timestamp_str}")
                skipped_count += 1

        # Display summary statistics
        self.logger.info("=" * 50)
        self.logger.info("Sync Summary:")
        self.logger.info(f"  Total records from Fitbit: {original_count}")
        self.logger.info(f"  Records imported to Garmin: {imported_count}")
        self.logger.info(f"  Records skipped (duplicates): {skipped_count}")
        self.logger.info("=" * 50)

        return True


def main():
    """Main entry point"""
    parser = argparse.ArgumentParser(
        description="Sync weight data from Fitbit to Garmin Connect"
    )
    parser.add_argument(
        "--history-days",
        type=int,
        default=7,
        help="Number of days to look back in history for weight entries (default: 7)",
    )
    args = parser.parse_args()

    try:
        syncer = FitbitGarminSync(history_days=args.history_days)
        success = syncer.sync()
        sys.exit(0 if success else 1)

    except KeyboardInterrupt:
        print("\nSync cancelled by user")
        sys.exit(1)
    except Exception as e:
        import logging

        logging.error(f"Unexpected error: {e}", exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
