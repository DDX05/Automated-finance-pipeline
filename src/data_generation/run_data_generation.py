"""
run_data_generation.py
======================
Master script that runs all three data generators in the correct
dependency order and writes outputs to data/raw/.

Usage:
    python src/data_generation/run_data_generation.py

Outputs:
    data/raw/general_ledger.csv
    data/raw/bank_statement.csv
    data/raw/trial_balance.csv
    data/raw/opening_balances.csv
    data/raw/generation_manifest.json
"""

import sys
import json
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src" / "data_generation"))

from config.pipeline_config import DATA_RAW, SIMULATION

DATA_RAW.mkdir(parents=True, exist_ok=True)


def main():
    start = datetime.now()
    print("=" * 60)
    print("  FINANCE PIPELINE — DATA GENERATION")
    print(f"  Started: {start.strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)

    # ── 1. General Ledger ─────────────────────────────────────────────
    print("\n[1/4] Generating General Ledger...")
    from generate_gl import generate_general_ledger
    gl = generate_general_ledger()
    gl.to_csv(DATA_RAW / "general_ledger.csv", index=False)
    print(f"      ✓ general_ledger.csv  ({len(gl):,} rows)")

    # ── 2. Bank Statement ─────────────────────────────────────────────
    print("\n[2/4] Generating Bank Statement...")
    from generate_bank_statement import generate_bank_statement
    bank = generate_bank_statement(gl)
    bank.to_csv(DATA_RAW / "bank_statement.csv", index=False)
    print(f"      ✓ bank_statement.csv  ({len(bank):,} rows)")

    # ── 3. Trial Balance ─────────────────────────────────────────────
    print("\n[3/4] Generating Trial Balance...")
    from generate_trial_balance import build_trial_balance
    tb = build_trial_balance(gl)
    tb.to_csv(DATA_RAW / "trial_balance.csv", index=False)
    print(f"      ✓ trial_balance.csv   ({len(tb):,} rows)")

    # ── 4. Opening Balances ───────────────────────────────────────────
    print("\n[4/4] Generating Opening Balances...")
    from generate_trial_balance import generate_opening_balances
    ob = generate_opening_balances()
    ob.to_csv(DATA_RAW / "opening_balances.csv", index=False)
    print(f"      ✓ opening_balances.csv ({len(ob):,} rows)")

    # ── Manifest ──────────────────────────────────────────────────────
    elapsed = (datetime.now() - start).total_seconds()
    manifest = {
        "generated_at":   start.isoformat(),
        "elapsed_seconds": round(elapsed, 2),
        "periods":        SIMULATION["periods"],
        "current_period": SIMULATION["current_period"],
        "random_seed":    SIMULATION["random_seed"],
        "anomalies_injected": SIMULATION["inject_anomalies"],
        "anomaly_config": SIMULATION["anomaly_config"],
        "file_summary": {
            "general_ledger.csv":   len(gl),
            "bank_statement.csv":   len(bank),
            "trial_balance.csv":    len(tb),
            "opening_balances.csv": len(ob),
        },
    }
    manifest_path = DATA_RAW / "generation_manifest.json"
    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=2)

    print(f"\n{'=' * 60}")
    print(f"  DATA GENERATION COMPLETE  ({elapsed:.1f}s)")
    print(f"  Files written to: {DATA_RAW}")
    print(f"  Anomaly rows in GL: {(gl['_anomaly_flag'] != '').sum()}")
    print(f"{'=' * 60}\n")

    return gl, bank, tb, ob


if __name__ == "__main__":
    main()
