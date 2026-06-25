# Scripts Folder

This folder contains utility and automation scripts for running, monitoring, and scheduling the Finance Automation Pipeline. These are separate from the core pipeline modules in `src/` — those do the actual accounting work; these scripts are the operational tools that call them.

---

## Scripts at a Glance

| Script | Who uses it | What it does |
|--------|-------------|--------------|
| `run_full_pipeline.py` | Developer / Analyst | Runs all 5 phases in sequence with timing and error handling |
| `month_end_close.py` | FP&A Analyst | Interactive month-end close — asks for period, updates config, runs pipeline |
| `check_health.py` | Developer / IT | Verifies Python version, dependencies, folders, and DB integrity |
| `reset_pipeline.py` | Developer | Wipes all generated data for a clean-slate demo |
| `review_exceptions.py` | FP&A Analyst | Prints formatted exception log with severity and required actions |
| `pipeline_status.py` | Anyone | Live dashboard — shows current DB state, latest financials, report files |
| `setup_schedule.py` | IT Administrator | Writes cron job (Mac/Linux) or .bat file (Windows) for month-end automation |

---

## Typical Workflow

### First-time setup (once per machine)
```bash
python scripts/check_health.py          # verify environment
python scripts/run_full_pipeline.py     # run everything from scratch
python scripts/pipeline_status.py      # confirm results
```

### Every month-end close
```bash
# Place real ERP CSV files in data/raw/ first, then:
python scripts/month_end_close.py       # interactive — asks for period
# OR:
python scripts/month_end_close.py --period 2025-01 --skip-datagen

# Then review any exceptions:
python scripts/review_exceptions.py --period 2025-01
```

### Demo / reset
```bash
python scripts/reset_pipeline.py        # wipe everything
python scripts/run_full_pipeline.py     # run fresh from Phase 1
```

### Set up automatic scheduling
```bash
python scripts/setup_schedule.py        # writes cron (Mac/Linux) or .bat (Windows)
```

---

## Note on `--skip-datagen`

The `--skip-datagen` flag skips Phase 1 (the simulated data generator). Use it in two situations:
1. **Production use** — you're supplying real ERP CSV files instead of generated ones
2. **Re-running** — you want to re-run Phases 2-5 without regenerating the source data

Without the flag, Phase 1 always runs first and overwrites `data/raw/` with fresh simulated data.
