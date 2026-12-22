"""Asset class of an instrument (D-040, crypto D-118), its US twin (D-113) and its model class (D-116): rules on the
export's category, symbol and name, plus user overrides.

`data/config/instruments.yaml` (optional, private) overrides single symbols, any of the three:

    instruments:
      GOLD.DE: {asset_class: precious_metals, twin: GLD}
      COIN.DE: {asset_class: crypto}
      ABCD.UK: {twin: none, model_class: equity_developed}

Pure functions of their inputs; `sync` stores the results in `instruments.asset_class`, `instruments.twin` and
`instruments.model_class`.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from finance_analytics.portfolio.model_portfolios import MODEL_CLASSES, NO_CLASS
from finance_analytics.sources.xtb.parser import CATEGORY_TO_ASSET_CLASS

# Funds and notes whose value follows a precious metal (physically backed ETC/ETN, gold ETFs).
METAL_CATEGORIES = {"ETC", "ETN", "ETF"}
METAL_RE = re.compile(
    r"\b(gold|silver|platinum|palladium|precious|bullion|xau|xag|z[łl]ot[oa]|srebr[oa]|platyn[ay]|palladu?)\b",
    re.IGNORECASE,
)
# Mining companies follow equity markets as much as the metal: they stay ETFs/stocks.
MINERS_RE = re.compile(r"\b(miner|mining|producer|explorer|górnic|wydobyw)", re.IGNORECASE)

# Funds and notes whose value follows a cryptocurrency (D-118): by the coin in the name, and a few European notes on
# bitcoin known by their symbol, whatever name the export gives them (CoinShares Physical Bitcoin, BTCetc, VanEck
# Bitcoin ETN). A fund of companies of the trade (miners, blockchain) follows equity markets: it stays a fund.
CRYPTO_RE = re.compile(r"\b(bitcoin|btc|ethereum|ether|eth|crypto\w*|solana|xrp|cardano)\b", re.IGNORECASE)
CRYPTO_SYMBOLS = {"BITC.DE", "BTCE.DE", "VBTC.DE"}
CRYPTO_EQUITY_RE = re.compile(
    r"\b(miners?|mining|blockchain|innovators?|compan(y|ies)|equit(y|ies)|industry|economy)\b", re.IGNORECASE)

# The US twin of an ETF listed in Europe (D-113): a US ETF on the same index, or one that moves with it, whose price
# goes on after Europe closes. The first matching rule wins.
TWIN_RULES = tuple((re.compile(pattern, re.IGNORECASE), ticker) for pattern, ticker in (
    (r"\bs\s*&\s*p\s*500\b.*\b(information )?technology\b", "XLK"),
    (r"\bs\s*&\s*p\s*500\b.*\bequal\b", "RSP"),
    (r"\bvaneck semiconductor\b", "SMH"),
    (r"\bs\s*&\s*p\s*500\b|\bmsci (usa|north america)\b", "VOO"),
    (r"\bnasdaq[\s-]*100\b", "QQQ"),
    (r"\bdow jones industrial\b", "DIA"),
    (r"\brussell 2000\b", "IWM"),
    (r"\bftse all[\s-]*world\b", "VT"),
    (r"\bmsci (acwi|all country world)\b", "ACWI"),
    (r"\bmsci world\b|\bftse developed world\b", "URTH"),
    (r"\bftse emerging\b", "VWO"),
    (r"\bmsci (em|emerging markets?)\b", "IEMG"),
))
# Warsaw funds known by their symbol, whatever name the export gives them: hedged to the złoty, so the dollar does not
# move them (Beta ETF Nasdaq-100 PLN-Hedged and Beta ETF S&P 500 PLN-Hedged).
PLN_HEDGED_TWINS = {"ETFBNDXPL.PL": "QQQ", "ETFBSPXPL.PL": "VOO"}
HEDGED_RE = re.compile(r"\b(hedged|hdg|zabezpieczon\w*|(eur|gbp|pln|chf)[\s-]h)\b", re.IGNORECASE)
SPECIFIC_TWINS = {"XLK", "RSP", "SMH"}  # their rules name the narrower index themselves
# A narrower, weighted or leveraged version of an index moves differently: no twin is better than a wrong one.
NOT_THE_INDEX_RE = re.compile(
    r"\b(ex|short|inverse|leveraged?|daily|ultra\w*|[2-5]x\w*|x[2-5]|covered|buffer\w*|equal|value|growth|quality|"
    r"momentum|(minimum|low|min) vol\w*|multi[\s-]?factor|dividends?|aristocrats?|small[\s-]?caps?|mid[\s-]?caps?|"
    r"top \d+|technology|tech|health\w*|financials?|energy|utilities|industrials|materials|consumer|communications?|"
    r"semiconductors?|software|internet|cyber\w*|robotics|telecom\w*|real estate|reits?|property|banks?|banking|"
    r"insurance|biotech\w*|pharma\w*|medical|defen[cs]e|aerospace|infrastructure|water|transport\w*|retail|miners?|"
    r"mining|buybacks?|asia|china|india|europe|latin)\b",
    re.IGNORECASE,
)
NO_TWIN = "none"

# The model class of an instrument (D-116), the asset classes of the model portfolios. Single stocks by the exchange in
# the symbol; funds and notes by the market or the index in the name, the first matching rule winning, so a named index
# beats a general word ("Global X S&P 500" is a US fund).
STOCK_EXCHANGES = {"US": "equity_us", "PL": "equity_pl"}
DEVELOPED_EXCHANGES = {"UK", "DE", "FR", "NL", "BE", "ES", "IT", "PT", "IE", "AT", "FI", "CH", "DK", "SE", "NO"}
FUND_CATEGORIES = {"ETF", "ETC", "ETN"}
# Leveraged and inverse funds follow no market day by day: no class. A short-duration bond fund is not one of them.
LEVERAGED_RE = re.compile(
    r"\b(inverse|bear|leveraged?|[2-5]x\w*|x[2-5]|short(?![\s-]*(duration|term|dated|maturit)))\b", re.IGNORECASE)
GOLD_RE = re.compile(r"\b(gold|xau|z[łl]ot[oa])\b", re.IGNORECASE)
COMMODITY_FUND_RE = re.compile(r"\b(commodit\w*|surowc\w*)\b", re.IGNORECASE)
COMMODITY_NOTE_RE = re.compile(  # ETC and ETN on a commodity other than a precious metal
    r"\b(commodit\w*|surowc\w*|crude|oil|brent|wti|natural gas|gas|gasoline|heating oil|wheat|corn|soy\w*|sugar|"
    r"coffee|cocoa|cotton|copper|nickel|zinc|alumin\w*|lead|tin|agricult\w*|grains?|livestock|cattle|hogs|energy|"
    r"industrial metals?|carbon|uranium)\b",
    re.IGNORECASE,
)
MONEY_MARKET_RE = re.compile(r"\b(money market|overnight|€str|estr|sonia|sofr)\b", re.IGNORECASE)
BOND_RE = re.compile(
    r"\b(bonds?|treasur(y|ies)|govt|government|gilts?|aggregate|obligacj\w*|tips|t-?bills?|fixed income|sovereign|"
    r"corp(orate)?|tbsp)\b",
    re.IGNORECASE,
)
US_BOND_RE = re.compile(  # a bond fund of the US: "$ Treasury", "US Aggregate", "USD Corporate", but not "USD Hedged"
    r"\$|\bus\b|\bamerica\w*|\btreasur(y|ies)\b|\busd (corp\w*|treasur\w*|govt|government|high yield|bonds?)\b",
    re.IGNORECASE,
)
US_BILLS_RE = re.compile(r"\b(t-?bills?|treasury bills?)\b|\b0\s*-\s*[136]\s*(m|mo|mth|months?)\b|\b0\s*-\s*1\s*(y|yr)",
                         re.IGNORECASE)
US_LONG_BONDS_RE = re.compile(r"\b(10|15|20|25)\s*\+", re.IGNORECASE)
US_MID_BONDS_RE = re.compile(r"\b7\s*-\s*10(?!\d)", re.IGNORECASE)
GLOBAL_BONDS_RE = re.compile(r"\b(global|world|international)\b", re.IGNORECASE)
POLISH_BONDS_RE = re.compile(r"\b(obligacj\w*|tbsp|pol(and|ish|ska))\b", re.IGNORECASE)
EQUITY_RULES = tuple((re.compile(pattern, re.IGNORECASE), model_class) for pattern, model_class in (
    (r"\b(all[\s-]*world|acwi|all[\s-]*country|total world)\b", "equity_global"),
    (r"\bmsci world\b|\bftse developed\b|\bdeveloped\b|\beafe\b", "equity_developed"),
    (r"\b(emerging|em|china|chinese|india\w*|brazil\w*|taiwan\w*|korea\w*|mexic\w*|indonesia\w*|saudi|turk\w*|"
     r"south africa\w*|latin america\w*|latam|bric\w*)\b", "equity_emerging"),
    (r"\b[ms]?wig|\b(pol(and|ish|ska|skich)|gpw)\b", "equity_pl"),
    (r"\bs\s*&\s*p\s*(500|400|600|midcap|smallcap)|"
     r"\b(nasdaq\w*|dow jones|russell|north america\w*|us|usa|america\w*)\b", "equity_us"),
    (r"\b(europ\w*|euro\s*stoxx|stoxx|dax|mdax|sdax|tecdax|ftse (100|250|350)|uk|united kingdom|british|japan\w*|"
     r"nikkei|topix|cac|aex|ibex|smi|swiss|switzerland|german\w*|france|french|ital\w*|spain|spanish|netherlands|"
     r"dutch|nordic|canad\w*|australia\w*|pacific|emu|eurozone)\b", "equity_developed"),
    (r"\b(global|world|international)\b", "equity_global"),
))
TWIN_CLASS = {  # the class of a fund known only by its US twin (a symbol rule or the user's `twin:`)
    "VOO": "equity_us", "QQQ": "equity_us", "DIA": "equity_us", "IWM": "equity_us", "XLK": "equity_us",
    "RSP": "equity_us", "SMH": "equity_us", "SPY": "equity_us", "IVV": "equity_us", "VTI": "equity_us",
    "URTH": "equity_developed", "VT": "equity_global", "ACWI": "equity_global", "VWO": "equity_emerging",
    "IEMG": "equity_emerging", "EEM": "equity_emerging", "GLD": "gold", "IAU": "gold",
}

HEADER = """\
# Overrides for single instruments. This file is private: data/ is git-ignored.
# finance-analytics guesses the class from the XTB category and the instrument name (D-040), the US twin of an
# ETF listed in Europe from its name (D-113), and the class of the model portfolios from the exchange or the index
# (D-116); list a symbol here when a guess is wrong.
# asset_class: stock, etf, precious_metals, crypto, other. twin: the Yahoo ticker of a US ETF, or none.
# model_class: equity_global, equity_developed, equity_emerging, equity_us, equity_pl, bonds_global, bonds_us,
# bonds_us_long, bonds_us_mid, bonds_pl, edo, gold, commodities, deposit, us_bills, crypto, or none.
"""


class InstrumentOverride(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset_class: Literal["stock", "etf", "precious_metals", "crypto", "other"] | None = None
    twin: str | None = Field(default=None, pattern=r"^[A-Za-z0-9.^=-]{1,20}$")
    model_class: str | None = None

    @field_validator("model_class")
    @classmethod
    def _known_model_class(cls, value: str | None) -> str | None:
        if value is not None and value not in (*MODEL_CLASSES, NO_CLASS):
            raise ValueError(f"model_class must be one of {', '.join(MODEL_CLASSES)} or {NO_CLASS}, not {value!r}")
        return value


class InstrumentsFileError(ValueError):
    pass


def instruments_file(config_dir: Path) -> Path:
    return config_dir / "instruments.yaml"


def load_overrides(path: Path) -> dict[str, InstrumentOverride]:
    """Symbol -> its overrides from the file; empty when the file does not exist."""
    if not path.exists():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        entries = data.get("instruments") or {}
        if not isinstance(entries, dict):
            raise TypeError("`instruments` must map symbols to {asset_class: ..., twin: ...}")
        return {str(symbol): InstrumentOverride(**(spec or {})) for symbol, spec in entries.items()}
    except (yaml.YAMLError, ValidationError, TypeError, AttributeError) as exc:
        raise InstrumentsFileError(f"{path}: {exc}") from exc


def is_precious_metal(name: str | None, category: str | None) -> bool:
    """A fund or note named after a precious metal, and not a fund of mining companies."""
    if category not in METAL_CATEGORIES or not name:
        return False
    return bool(METAL_RE.search(name)) and not MINERS_RE.search(name)


def is_crypto(symbol: str, name: str | None, category: str | None) -> bool:
    """A note or fund on a cryptocurrency (D-118): a known symbol, or a coin in the name of an ETC, ETN or ETF that
    is not a fund of companies of the trade. A single stock (an exchange, a miner) is never crypto."""
    if symbol in CRYPTO_SYMBOLS:
        return True
    if category not in METAL_CATEGORIES or not name:
        return False
    return bool(CRYPTO_RE.search(name)) and not CRYPTO_EQUITY_RE.search(name)


def classify(symbol: str, name: str | None, category: str | None,
             overrides: dict[str, InstrumentOverride] | None = None) -> str:
    """The asset class stored for an instrument: an override wins, then the name rules (crypto, a precious metal),
    then the category."""
    override = (overrides or {}).get(symbol)
    if override and override.asset_class:
        return override.asset_class
    if is_crypto(symbol, name, category):
        return "crypto"
    if is_precious_metal(name, category):
        return "precious_metals"
    return CATEGORY_TO_ASSET_CLASS.get(category or "", "other")


def us_twin(symbol: str, name: str | None, category: str | None,
            overrides: dict[str, InstrumentOverride] | None = None) -> str | None:
    """The Yahoo ticker of the US ETF an instrument follows after its own exchange closes (D-113): an override wins,
    then a known symbol, then the index named in an ETF's name. None for an instrument listed in the US and for
    one without a twin."""
    if symbol.endswith(".US"):
        return None
    override = (overrides or {}).get(symbol)
    if override and override.twin:
        return None if override.twin.lower() == NO_TWIN else override.twin.upper()
    if symbol in PLN_HEDGED_TWINS:
        return PLN_HEDGED_TWINS[symbol]
    if category != "ETF" or not name:
        return None
    twin = next((ticker for rule, ticker in TWIN_RULES if rule.search(name)), None)
    if twin in SPECIFIC_TWINS:
        return twin
    return None if NOT_THE_INDEX_RE.search(name) else twin


def model_class(symbol: str, name: str | None, category: str | None, asset_class: str,
                overrides: dict[str, InstrumentOverride] | None = None) -> str | None:
    """The class of the model portfolios an instrument counts in (D-116), None for none ("Bez klasy"): an override
    wins; crypto is crypto (D-118), a leveraged note on it none; a precious metal is gold or a commodity; a single
    stock goes by its exchange; a fund or note by the market or index in its name, then by its US twin."""
    override = (overrides or {}).get(symbol)
    if override and override.model_class:
        return None if override.model_class == NO_CLASS else override.model_class
    text = re.sub(r"\bU\.S\.(A\.)?", "US ", name or "", flags=re.IGNORECASE)
    if asset_class == "crypto":
        return None if LEVERAGED_RE.search(text) else "crypto"
    if asset_class == "precious_metals":
        return "gold" if GOLD_RE.search(text) else "commodities"
    exchange = symbol.rpartition(".")[2].upper()
    if category == "STOCK":
        return STOCK_EXCHANGES.get(exchange) or ("equity_developed" if exchange in DEVELOPED_EXCHANGES else None)
    if category not in FUND_CATEGORIES or LEVERAGED_RE.search(text):
        return None
    if (category in ("ETC", "ETN") and COMMODITY_NOTE_RE.search(text)) or COMMODITY_FUND_RE.search(text):
        return "commodities"
    if US_BILLS_RE.search(text) and US_BOND_RE.search(text):
        return "us_bills"
    if MONEY_MARKET_RE.search(text):
        return "deposit"
    if BOND_RE.search(text):
        return _bond_fund_class(text, exchange)
    found = next((cls for rule, cls in EQUITY_RULES if rule.search(text)), None)
    if found:
        return found
    return TWIN_CLASS.get(us_twin(symbol, name, category, overrides) or "")


def _bond_fund_class(text: str, exchange: str) -> str:
    """A bond fund by the market of its bonds: Polish, then global, then the US by maturity; any other bonds count as
    global, the widest class of the group."""
    if POLISH_BONDS_RE.search(text) or exchange == "PL":
        return "bonds_pl"
    if GLOBAL_BONDS_RE.search(text) or not US_BOND_RE.search(text):
        return "bonds_global"
    if US_LONG_BONDS_RE.search(text):
        return "bonds_us_long"
    if US_MID_BONDS_RE.search(text):
        return "bonds_us_mid"
    return "bonds_us"


def is_hedged(symbol: str, name: str | None) -> bool:
    """Whether a fund is hedged to the currency of its price, so its US twin moves it without the dollar (D-113)."""
    return symbol in PLN_HEDGED_TWINS or bool(name and HEDGED_RE.search(name))
