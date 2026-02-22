#!/usr/bin/env python3
"""
Test script to verify setup and dependencies
"""

import sys
import asyncio
from pathlib import Path
from dotenv import load_dotenv

print("Checking Python version...")
print(f"Python {sys.version}")


print("\nChecking dependencies...")

try:
    import pyvesync
    print("✅ pyvesync installed")
    has_pyvesync = True
except ImportError:
    print("❌ pyvesync not installed - run: uv sync")
    has_pyvesync = False

try:
    import garminconnect
    print("✅ garminconnect installed")
    has_garminconnect = True
except ImportError:
    print("❌ garminconnect not installed - run: uv sync")
    has_garminconnect = False

try:
    import dotenv
    print("✅ python-dotenv installed")
    has_dotenv = True
except ImportError:
    print("❌ python-dotenv not installed - run: uv sync")
    has_dotenv = False

try:
    import requests
    print("✅ requests installed")
    has_requests = True
except ImportError:
    print("❌ requests not installed - run: uv sync")
    has_requests = False

print("\nChecking configuration...")

import os

dotenv_path = Path(__file__).resolve().with_name(".env")
load_dotenv(dotenv_path=dotenv_path)

env_file = Path(".env")
if env_file.exists():
    print("✅ .env file exists")
    
    # Load and check for required variables
    from dotenv import dotenv_values
    config = dotenv_values(".env")
    
    required = ['VESYNC_EMAIL', 'VESYNC_PASSWORD', 'GARMIN_EMAIL', 'GARMIN_PASSWORD']
    missing = [key for key in required if not config.get(key) or config.get(key).startswith('your_')]
    
    if missing:
        print(f"⚠️  Configuration incomplete - update these in .env: {', '.join(missing)}")
    else:
        print("✅ All credentials configured")
else:
    print("❌ .env file not found - copy .env.example to .env and configure it")

print("\nChecking API connections...")

def check_vesync_connection(email: str, password: str) -> bool:
    async def _run_check() -> bool:
        from pyvesync import VeSync

        async with VeSync(email, password, time_zone="America/New_York") as manager:
            if not await manager.login():
                print("❌ VeSync login failed")
                return False

            await manager.get_devices()

            device_count = None
            devices = getattr(manager, "devices", None)
            if isinstance(devices, dict):
                device_count = sum(len(v) for v in devices.values())
            elif isinstance(devices, (list, tuple, set)):
                device_count = len(devices)
            else:
                device_list = getattr(manager, "_device_list", None)
                if isinstance(device_list, dict):
                    device_count = sum(len(v) for v in device_list.values())

            if device_count is None:
                print("✅ VeSync login OK")
            else:
                print(f"✅ VeSync login OK (devices: {device_count})")
            return True

    try:
        return asyncio.run(_run_check())
    except Exception as exc:
        print(f"❌ VeSync connection error: {exc}")
        return False


def check_garmin_connection() -> bool:
    try:
        from garminconnect import Garmin
        tokenstore = os.getenv("GARMINTOKENS", "~/.garminconnect")
        tokenstore_path = Path(tokenstore).expanduser()
        client = Garmin()
        client.login(str(tokenstore_path))
        print(f"✅ Garmin Connect login OK (tokenstore: {tokenstore_path})")
        return True
    except Exception as exc:
        print(f"❌ Garmin Connect error: {exc}")
        return False


can_check_api = (
    env_file.exists()
    and not missing
    and has_pyvesync
    and has_garminconnect
)

if can_check_api:
    vesync_email = os.getenv("VESYNC_EMAIL")
    vesync_password = os.getenv("VESYNC_PASSWORD")
    check_vesync_connection(vesync_email, vesync_password)
    check_garmin_connection()
else:
    print("⚠️  Skipping API checks (missing config or dependencies)")

print("\n" + "="*50)
print("Setup check complete!")
print("="*50)
