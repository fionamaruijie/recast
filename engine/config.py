"""Immutable engine constants."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "cache"
DATA_DIR = ROOT / "data"
EVAL_DIR = ROOT / "eval"
SITE_DIR = ROOT / "website"
DIST_DIR = ROOT / "dist"
DB_PATH = ROOT / "facts.db"

AS_OF = "2026-12-25"
MIN_FILED = "2020-06-01"
RECENT_10K_CUTOFF = "2025-09-25"  # 15 months prior to AS_OF

FLOAT_FRAMES = [
    "CY2024Q4I",
    "CY2025Q1I",
    "CY2025Q2I",
    "CY2025Q3I",
    "CY2025Q4I",
    "CY2026Q1I",
    "CY2026Q2I",
]
ASSET_FRAMES = [
    "CY2025Q3I",
    "CY2025Q4I",
    "CY2026Q1I",
    "CY2026Q2I",
    "CY2026Q3I",
]
N_CANDIDATES = 850
N_POOL = 500
SCALE_LIMIT = 40

ALLOWED_FORMS = (
    "10-K",
    "10-K/A",
    "10-KT",
    "10-Q",
    "10-Q/A",
    "8-K",
    "8-K/A",
)

CANDIDATES = (
    "Revenues",
    "RevenuesNetOfInterestExpense",
    "RegulatedAndUnregulatedOperatingRevenue",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "SalesRevenueNet",
)

PRETAX = (
    "IncomeLossFromContinuingOperationsBeforeIncomeTaxes"
    "ExtraordinaryItemsNoncontrollingInterest"
)

RULES = (
    ("CostsAndExpenses", "OperatingIncomeLoss"),
    ("GrossProfit", "CostOfRevenue"),
    ("GrossProfit", "CostOfGoodsAndServicesSold"),
    ("CostOfRevenue", "OperatingExpenses", "OperatingIncomeLoss"),
    ("CostOfGoodsAndServicesSold", "OperatingExpenses", "OperatingIncomeLoss"),
    ("CostOfRevenue", "SellingGeneralAndAdministrativeExpense", "OperatingIncomeLoss"),
    (
        "CostOfGoodsAndServicesSold",
        "SellingGeneralAndAdministrativeExpense",
        "OperatingIncomeLoss",
    ),
    ("OperatingExpenses", "OperatingIncomeLoss"),
    ("BenefitsLossesAndExpenses", PRETAX),
    ("CostsAndExpenses", PRETAX),
    ("InterestIncomeExpenseNet", "NoninterestIncome"),
)

COST_LINES = {"CostOfRevenue", "CostOfGoodsAndServicesSold", "GrossProfit"}

# A nonzero result here says a business left the continuing totals for that year.
DISCONTINUED_TAGS = (
    "IncomeLossFromDiscontinuedOperationsNetOfTax",
    "IncomeLossFromDiscontinuedOperationsNetOfTaxAttributableToReportingEntity",
)

# Sorted, so two builds from one cache write rows in the same order.
KEEP_TAGS = tuple(sorted(set(CANDIDATES) | {t for rule in RULES for t in rule} | {"NetIncomeLoss"}))
