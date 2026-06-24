"""
Chart of Accounts (CoA) Configuration
======================================
Maps raw ERP account codes to:
  - Statement line items (Income Statement / Balance Sheet / Cash Flow)
  - Account type (Revenue, Expense, Asset, Liability, Equity)
  - Normal balance (debit / credit)
  - Consolidation grouping for summary reporting

Convention: Debits increase Assets & Expenses; Credits increase Liabilities, Equity & Revenue.
"""

CHART_OF_ACCOUNTS = {
    # ── REVENUE (4xxx) ───────────────────────────────────────────────
    "4001": {"name": "Product Revenue",          "statement": "IS", "group": "Revenue",              "subgroup": "Net Revenue",          "normal": "credit", "type": "Revenue"},
    "4002": {"name": "Service Revenue",          "statement": "IS", "group": "Revenue",              "subgroup": "Net Revenue",          "normal": "credit", "type": "Revenue"},
    "4003": {"name": "Subscription Revenue",     "statement": "IS", "group": "Revenue",              "subgroup": "Net Revenue",          "normal": "credit", "type": "Revenue"},
    "4010": {"name": "Sales Returns & Allowances","statement": "IS","group": "Revenue",              "subgroup": "Net Revenue",          "normal": "debit",  "type": "Revenue"},
    "4020": {"name": "Other Income",             "statement": "IS", "group": "Revenue",              "subgroup": "Other Income",         "normal": "credit", "type": "Revenue"},

    # ── COST OF GOODS SOLD (5xxx) ────────────────────────────────────
    "5001": {"name": "Cost of Goods Sold",       "statement": "IS", "group": "COGS",                "subgroup": "Direct Costs",         "normal": "debit",  "type": "Expense"},
    "5002": {"name": "Direct Labour",            "statement": "IS", "group": "COGS",                "subgroup": "Direct Costs",         "normal": "debit",  "type": "Expense"},
    "5003": {"name": "Manufacturing Overhead",   "statement": "IS", "group": "COGS",                "subgroup": "Direct Costs",         "normal": "debit",  "type": "Expense"},

    # ── OPERATING EXPENSES (6xxx) ────────────────────────────────────
    "6001": {"name": "Salaries & Wages",         "statement": "IS", "group": "Operating Expenses",  "subgroup": "Personnel",            "normal": "debit",  "type": "Expense"},
    "6002": {"name": "Employee Benefits",        "statement": "IS", "group": "Operating Expenses",  "subgroup": "Personnel",            "normal": "debit",  "type": "Expense"},
    "6010": {"name": "Rent & Occupancy",         "statement": "IS", "group": "Operating Expenses",  "subgroup": "Facilities",           "normal": "debit",  "type": "Expense"},
    "6011": {"name": "Utilities",                "statement": "IS", "group": "Operating Expenses",  "subgroup": "Facilities",           "normal": "debit",  "type": "Expense"},
    "6020": {"name": "Marketing & Advertising",  "statement": "IS", "group": "Operating Expenses",  "subgroup": "Sales & Marketing",    "normal": "debit",  "type": "Expense"},
    "6021": {"name": "Travel & Entertainment",   "statement": "IS", "group": "Operating Expenses",  "subgroup": "Sales & Marketing",    "normal": "debit",  "type": "Expense"},
    "6030": {"name": "Depreciation",             "statement": "IS", "group": "Operating Expenses",  "subgroup": "Non-Cash Charges",     "normal": "debit",  "type": "Expense"},
    "6031": {"name": "Amortisation",             "statement": "IS", "group": "Operating Expenses",  "subgroup": "Non-Cash Charges",     "normal": "debit",  "type": "Expense"},
    "6040": {"name": "Professional Fees",        "statement": "IS", "group": "Operating Expenses",  "subgroup": "General & Admin",      "normal": "debit",  "type": "Expense"},
    "6041": {"name": "Software & Subscriptions", "statement": "IS", "group": "Operating Expenses",  "subgroup": "General & Admin",      "normal": "debit",  "type": "Expense"},
    "6042": {"name": "Office Supplies",          "statement": "IS", "group": "Operating Expenses",  "subgroup": "General & Admin",      "normal": "debit",  "type": "Expense"},
    "6050": {"name": "Bad Debt Expense",         "statement": "IS", "group": "Operating Expenses",  "subgroup": "General & Admin",      "normal": "debit",  "type": "Expense"},

    # ── INTEREST & TAX (7xxx) ────────────────────────────────────────
    "7001": {"name": "Interest Income",          "statement": "IS", "group": "Non-Operating",       "subgroup": "Interest",             "normal": "credit", "type": "Revenue"},
    "7002": {"name": "Interest Expense",         "statement": "IS", "group": "Non-Operating",       "subgroup": "Interest",             "normal": "debit",  "type": "Expense"},
    "7010": {"name": "Income Tax Expense",       "statement": "IS", "group": "Tax",                 "subgroup": "Tax",                  "normal": "debit",  "type": "Expense"},

    # ── CURRENT ASSETS (1xxx) ────────────────────────────────────────
    "1001": {"name": "Cash & Cash Equivalents",  "statement": "BS", "group": "Current Assets",      "subgroup": "Cash",                 "normal": "debit",  "type": "Asset"},
    "1002": {"name": "Accounts Receivable",      "statement": "BS", "group": "Current Assets",      "subgroup": "Receivables",          "normal": "debit",  "type": "Asset"},
    "1003": {"name": "Allowance for Doubtful Accts","statement":"BS","group": "Current Assets",     "subgroup": "Receivables",          "normal": "credit", "type": "Asset"},
    "1010": {"name": "Inventory",                "statement": "BS", "group": "Current Assets",      "subgroup": "Inventory",            "normal": "debit",  "type": "Asset"},
    "1020": {"name": "Prepaid Expenses",         "statement": "BS", "group": "Current Assets",      "subgroup": "Other Current Assets", "normal": "debit",  "type": "Asset"},
    "1030": {"name": "Short-Term Investments",   "statement": "BS", "group": "Current Assets",      "subgroup": "Other Current Assets", "normal": "debit",  "type": "Asset"},

    # ── NON-CURRENT ASSETS (1xxx continued) ─────────────────────────
    "1100": {"name": "Property, Plant & Equipment","statement":"BS","group": "Non-Current Assets",  "subgroup": "Fixed Assets",         "normal": "debit",  "type": "Asset"},
    "1101": {"name": "Accumulated Depreciation", "statement": "BS", "group": "Non-Current Assets",  "subgroup": "Fixed Assets",         "normal": "credit", "type": "Asset"},
    "1110": {"name": "Intangible Assets",        "statement": "BS", "group": "Non-Current Assets",  "subgroup": "Intangibles",          "normal": "debit",  "type": "Asset"},
    "1111": {"name": "Accumulated Amortisation", "statement": "BS", "group": "Non-Current Assets",  "subgroup": "Intangibles",          "normal": "credit", "type": "Asset"},
    "1120": {"name": "Long-Term Investments",    "statement": "BS", "group": "Non-Current Assets",  "subgroup": "Investments",          "normal": "debit",  "type": "Asset"},

    # ── CURRENT LIABILITIES (2xxx) ───────────────────────────────────
    "2001": {"name": "Accounts Payable",         "statement": "BS", "group": "Current Liabilities", "subgroup": "Payables",             "normal": "credit", "type": "Liability"},
    "2002": {"name": "Accrued Liabilities",      "statement": "BS", "group": "Current Liabilities", "subgroup": "Accruals",             "normal": "credit", "type": "Liability"},
    "2003": {"name": "Deferred Revenue",         "statement": "BS", "group": "Current Liabilities", "subgroup": "Accruals",             "normal": "credit", "type": "Liability"},
    "2010": {"name": "Short-Term Debt",          "statement": "BS", "group": "Current Liabilities", "subgroup": "Debt",                 "normal": "credit", "type": "Liability"},
    "2011": {"name": "Current Portion of LT Debt","statement":"BS", "group": "Current Liabilities", "subgroup": "Debt",                 "normal": "credit", "type": "Liability"},
    "2020": {"name": "Income Taxes Payable",     "statement": "BS", "group": "Current Liabilities", "subgroup": "Tax Payable",          "normal": "credit", "type": "Liability"},

    # ── NON-CURRENT LIABILITIES (2xxx continued) ─────────────────────
    "2100": {"name": "Long-Term Debt",           "statement": "BS", "group": "Non-Current Liabilities","subgroup": "Long-Term Debt",    "normal": "credit", "type": "Liability"},
    "2101": {"name": "Deferred Tax Liability",   "statement": "BS", "group": "Non-Current Liabilities","subgroup": "Deferred Tax",      "normal": "credit", "type": "Liability"},

    # ── EQUITY (3xxx) ────────────────────────────────────────────────
    "3001": {"name": "Common Stock",             "statement": "BS", "group": "Equity",              "subgroup": "Paid-In Capital",      "normal": "credit", "type": "Equity"},
    "3002": {"name": "Additional Paid-In Capital","statement":"BS", "group": "Equity",              "subgroup": "Paid-In Capital",      "normal": "credit", "type": "Equity"},
    "3010": {"name": "Retained Earnings",        "statement": "BS", "group": "Equity",              "subgroup": "Retained Earnings",    "normal": "credit", "type": "Equity"},
    "3011": {"name": "Dividends Paid",           "statement": "BS", "group": "Equity",              "subgroup": "Retained Earnings",    "normal": "debit",  "type": "Equity"},
    "3020": {"name": "Treasury Stock",           "statement": "BS", "group": "Equity",              "subgroup": "Treasury Stock",       "normal": "debit",  "type": "Equity"},
}

# Lookup helpers
def get_account(code: str) -> dict:
    return CHART_OF_ACCOUNTS.get(code, {})

def accounts_by_type(acct_type: str) -> dict:
    return {k: v for k, v in CHART_OF_ACCOUNTS.items() if v["type"] == acct_type}

def accounts_by_statement(stmt: str) -> dict:
    return {k: v for k, v in CHART_OF_ACCOUNTS.items() if v["statement"] == stmt}
