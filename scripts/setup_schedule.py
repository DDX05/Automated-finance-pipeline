"""
setup_schedule.py
=================
SCHEDULING SCRIPT — sets up automated month-end scheduling.

On Mac/Linux: writes a crontab entry that runs the full pipeline
              at 6:00 AM on the 1st of every month.

On Windows:   creates a .bat file you can import into Task Scheduler.

Usage:
    python scripts/setup_schedule.py

    Preview only (don't actually write):
    python scripts/setup_schedule.py --dry-run
"""

import sys
import os
import platform
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def setup_cron(dry_run: bool):
    """Write a crontab entry on Mac/Linux."""
    python_path = sys.executable
    pipeline_path = ROOT / "scripts" / "run_full_pipeline.py"
    log_path = ROOT / "cron_pipeline.log"

    cron_line = (
        f"0 6 1 * * cd {ROOT} && "
        f"{python_path} {pipeline_path} "
        f"--skip-datagen >> {log_path} 2>&1"
    )

    print("\n  Generated cron entry:")
    print(f"  {'─'*56}")
    print(f"  {cron_line}")
    print(f"  {'─'*56}")
    print("")
    print("  This will run the pipeline at 06:00 on the 1st of every month.")
    print("  Note: --skip-datagen is included because in production you provide")
    print("  real ERP files rather than generating simulated ones.")
    print("")

    if dry_run:
        print("  DRY RUN — crontab not modified.")
        return

    try:
        # Read existing crontab
        result = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
        existing = result.stdout if result.returncode == 0 else ""

        # Check if already there
        if "finance-pipeline" in existing or str(pipeline_path) in existing:
            print("  ⚠ A finance-pipeline cron entry already exists. Not duplicating.")
            print("    Edit with: crontab -e")
            return

        # Append new line
        new_crontab = existing.rstrip() + "\n" + cron_line + "\n"
        proc = subprocess.run(["crontab", "-"], input=new_crontab, text=True)
        if proc.returncode == 0:
            print("  ✓ Cron entry written successfully.")
            print("  Verify with: crontab -l")
        else:
            print("  ✗ Failed to write crontab. Try manually:")
            print("    crontab -e")
            print(f"    Then add: {cron_line}")
    except FileNotFoundError:
        print("  ✗ 'crontab' command not found.")
        print("    Add this line manually to your crontab (crontab -e):")
        print(f"    {cron_line}")


def setup_windows(dry_run: bool):
    """Create a .bat file for Windows Task Scheduler."""
    python_path = sys.executable
    pipeline_path = ROOT / "scripts" / "run_full_pipeline.py"
    bat_path = ROOT / "scripts" / "run_pipeline_scheduled.bat"
    log_path = ROOT / "cron_pipeline.log"

    bat_content = f"""@echo off
REM Finance Automation Pipeline — Scheduled Run
REM Run by Windows Task Scheduler on the 1st of every month at 06:00

cd /d "{ROOT}"
"{python_path}" "{pipeline_path}" --skip-datagen >> "{log_path}" 2>&1

echo Pipeline completed at %DATE% %TIME% >> "{log_path}"
"""

    print(f"\n  Batch file will be written to: {bat_path}")
    print("")
    print("  Contents:")
    print(f"  {'─'*56}")
    for line in bat_content.strip().split('\n'):
        print(f"  {line}")
    print(f"  {'─'*56}")
    print("")

    if dry_run:
        print("  DRY RUN — file not written.")
        return

    with open(bat_path, "w") as f:
        f.write(bat_content)
    print(f"  ✓ Batch file written: {bat_path}")
    print("")
    print("  To schedule in Windows Task Scheduler:")
    print("  1. Open Task Scheduler (search in Start menu)")
    print("  2. Click 'Create Basic Task'")
    print("  3. Name: 'Finance Pipeline Month-End Close'")
    print("  4. Trigger: Monthly, Day 1, at 06:00 AM")
    print("  5. Action: Start a Program")
    print(f"  6. Program: {bat_path}")
    print("  7. Click Finish")


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Set up automated scheduling for the Finance Pipeline")
    parser.add_argument("--dry-run", action="store_true", help="Preview only — don't write anything")
    args = parser.parse_args()

    print("")
    print("╔══════════════════════════════════════════════════════╗")
    print("║     FINANCE PIPELINE — SCHEDULING SETUP              ║")
    print("╚══════════════════════════════════════════════════════╝")

    os_name = platform.system()
    print(f"\n  Detected OS: {os_name}")

    if os_name in ("Linux", "Darwin"):
        setup_cron(args.dry_run)
    elif os_name == "Windows":
        setup_windows(args.dry_run)
    else:
        print(f"\n  ✗ Unsupported OS: {os_name}")
        print("  Set up scheduling manually using the cron or Task Scheduler.")

    print("")
    print("  IMPORTANT: In production, replace Phase 1 (data generation)")
    print("  with real ERP exports placed in data/raw/ before each run.")
    print("")


if __name__ == "__main__":
    main()
