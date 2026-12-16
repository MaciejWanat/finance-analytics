"""Asset class of an instrument (D-040) and its US twin (D-113): rules on the export's category and name, plus user
overrides.

`data/config/instruments.yaml` (optional, private) overrides single symbols, the class, the twin or both:

    instruments:
      GOLD.DE: {asset_class: precious_metals, twin: GLD}
      COIN.DE: {asset_class: other}
      ABCD.UK: {twin: none}

Pure functions of their inputs; `sync` stores the results in `instruments.asset_class` and `instruments.twin`.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from finance_analytics.sources.xtb.parser import CATEGORY_TO_ASSET_CLASS

# Funds and notes whose value follows a precious metal (physically backed ETC/ETN, gold ETFs).
METAL_CATEGORIES = {"ETC", "ETN", "ETF"}
METAL_RE = re.compile(
    r"\b(gold|silver|platinum|palladium|precious|bullion|xau|xag|z[łl]ot[oa]|srebr[oa]|platyn[ay]|palladu?)\b",
    re.IGNORECASE,
)
# Mining companies follow equity markets as much as the metal: they stay ETFs/stocks.
MINERS_RE = re.compile(r"\b(miner|mining|producer|explorer|górnic|wydobyw)", re.IGNORECASE)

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
    r"semiconductors?|asia|china|india|europe|latin)\b",
    re.IGNORECASE,
)
NO_TWIN = "none"

HEADER = """\
# Overrides for single instruments. This file is private: data/ is git-ignored.
# finance-analytics guesses the class from the XTB category and the instrument name (D-040), and the US twin of an
# ETF listed in Europe from its name (D-113); list a symbol here when a guess is wrong.
# asset_class: stock, etf, precious_metals, other. twin: the Yahoo ticker of a US ETF, or none.
"""


class InstrumentOverride(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset_class: Literal["stock", "etf", "precious_metals", "other"] | None = None
    twin: str | None = Field(default=None, pattern=r"^[A-Za-z0-9.^=-]{1,20}$")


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


def classify(symbol: str, name: str | None, category: str | None,
             overrides: dict[str, InstrumentOverride] | None = None) -> str:
    """The asset class stored for an instrument: an override wins, then the name rule, then the category."""
    override = (overrides or {}).get(symbol)
    if override and override.asset_class:
        return override.asset_class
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


def is_hedged(symbol: str, name: str | None) -> bool:
    """Whether a fund is hedged to the currency of its price, so its US twin moves it without the dollar (D-113)."""
    return symbol in PLN_HEDGED_TWINS or bool(name and HEDGED_RE.search(name))
