#!/usr/bin/env python3
"""Test script to verify Garmin Connect weight upload works"""

import os
import sys
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv

# Load environment variables
dotenv_path = Path(__file__).resolve().with_name(".env")
load_dotenv(dotenv_path=dotenv_path)

try:
    from garminconnect import Garmin
except ImportError:
    print("❌ garminconnect library not installed. Run: uv sync")
    sys.exit(1)


def test_garmin_upload():
    """Test uploading weight data to Garmin Connect"""
    email = os.getenv("GARMIN_EMAIL")
    password = os.getenv("GARMIN_PASSWORD")

    if not email or not password:
        print("❌ Missing GARMIN_EMAIL or GARMIN_PASSWORD in .env file")
        return False

    print(f"Connecting to Garmin Connect as {email}...")

    try:
        # Connect to Garmin with return_on_mfa to handle MFA if needed
        client = Garmin(email, password, return_on_mfa=True)
        result1, result2 = client.login()

        if result1 == "needs_mfa":
            print("\n⚠️  MFA (Multi-Factor Authentication) required!")
            print("Check your email/phone for the MFA code...")
            mfa_code = input("Enter MFA code: ").strip()
            client.resume_login(result2, mfa_code)

        print("✅ Successfully connected to Garmin Connect")

        # Prepare test weight data (using a test weight of 70kg)
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        test_weight = 70.0  # kg
        test_bmi = 22.5

        print(f"\nUploading test weight data:")
        print(f"  - Weight: {test_weight} kg")
        print(f"  - BMI: {test_bmi}")
        print(f"  - Timestamp: {timestamp}")

        # Upload using add_body_composition
        result = client.add_body_composition(
            timestamp, weight=test_weight, bmi=test_bmi
        )

        print(f"\n✅ Upload successful!")
        print(f"Response: {result}")
        return True

    except Exception as e:
        print(f"\n❌ Upload failed: {e}")
        return False


if __name__ == "__main__":
    print("=" * 60)
    print("Garmin Connect Weight Upload Test")
    print("=" * 60)

    success = test_garmin_upload()

    print("\n" + "=" * 60)
    if success:
        print("✅ TEST PASSED - You can upload weight to Garmin Connect!")
    else:
        print("❌ TEST FAILED - Check the error above")
    print("=" * 60)

    sys.exit(0 if success else 1)
