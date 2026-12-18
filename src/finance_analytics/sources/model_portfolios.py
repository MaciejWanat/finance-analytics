"""Model portfolios (D-116): the ones shipped with the app and the user's own.

`resources/model_portfolios.yaml` holds the ready-made portfolios of the source calculator. The optional, private
`data/config/model_portfolios.yaml` adds the user's own models and may change a shipped one under its key:

    models:
      moj_cel:
        name: Mój cel
        profile: moderate            # optional: cautious, moderate or aggressive
        weights: {equity_global: 70, edo: 30}
      emerytura_marcina:             # a shipped key: new weights; the name and the profile stay unless given
        weights: {equity_developed: 30, equity_emerging: 5, gold: 15, edo: 50}
        as_of: 2027-01-20

Weights are percentages of the classes of `portfolio.model_portfolios.MODEL_CLASSES`, summing to 100. A model that
breaks a rule is reported (in Polish, for the page) and skipped; the others load. A broken file leaves the shipped
models only. Models are read from files only, never downloaded (R-015).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from importlib import resources
from pathlib import Path

import yaml

from finance_analytics.portfolio.model_portfolios import MODEL_CLASSES

RESOURCE = "model_portfolios.yaml"
PROFILES = ("cautious", "moderate", "aggressive")
SHIPPED, USER, CHANGED = "shipped", "user", "changed"  # a model's origin; CHANGED: a shipped key the user changed
KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
FIELDS = {"name", "profile", "weights", "source", "url", "as_of"}
MAX_NAME = 60
TOLERANCE = 0.01  # percentage points the weights may miss 100 by


@dataclass(frozen=True)
class ModelPortfolio:
    key: str
    name: str
    profile: str | None  # one of PROFILES; None for the user's own model without one
    weights: dict[str, float]  # class -> share of the portfolio (0..1), in the order the file lists them
    origin: str  # SHIPPED, USER or CHANGED
    source: str | None = None
    url: str | None = None
    as_of: date | None = None


@dataclass
class LoadedModels:
    models: list[ModelPortfolio] = field(default_factory=list)  # shipped first, in file order, then the user's own
    errors: list[str] = field(default_factory=list)

    def get(self, key: str) -> ModelPortfolio | None:
        return next((model for model in self.models if model.key == key), None)


def models_file(config_dir: Path) -> Path:
    return config_dir / "model_portfolios.yaml"


def load_models(config_dir: Path) -> LoadedModels:
    """The shipped models, then the user's file merged over them."""
    loaded = LoadedModels()
    shipped = yaml.safe_load(resources.files("finance_analytics").joinpath("resources", RESOURCE).read_text("utf-8"))
    defaults = shipped.get("source") or {}
    for key, entry in shipped["models"].items():
        try:
            loaded.models.append(_model(str(key), entry, None, SHIPPED, defaults))
        except ValueError as exc:  # a bug in the shipped file; a test keeps it from happening
            loaded.errors.append(f"{RESOURCE}, {key}: {exc}")
    path = models_file(config_dir)
    if path.exists():
        _merge_user_file(loaded, path)
    return loaded


def _merge_user_file(loaded: LoadedModels, path: Path) -> None:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        loaded.errors.append(f"{path.name}: niepoprawny YAML ({exc}); użyto tylko wbudowanych portfeli")
        return
    entries = data.get("models") if isinstance(data, dict) else None
    if not isinstance(entries, dict):
        loaded.errors.append(f"{path.name}: brak sekcji `models:`; plik pominięto")
        return
    for key, entry in entries.items():
        key = str(key)
        base = loaded.get(key)
        try:
            model = _model(key, entry, base, CHANGED if base else USER, {})
        except ValueError as exc:
            loaded.errors.append(f"{path.name}, {key}: {exc}; model pominięto")
            continue
        if base:
            loaded.models[loaded.models.index(base)] = model
        else:
            loaded.models.append(model)


def _model(key: str, entry, base: ModelPortfolio | None, origin: str, defaults: dict) -> ModelPortfolio:
    """One model from its entry; `base` is the shipped model the entry changes, `defaults` the file's `source`."""
    if not KEY_RE.match(key):
        raise ValueError("klucz modelu to małe litery, cyfry i podkreślenia, zaczyna się od litery (np. moj_cel)")
    if not isinstance(entry, dict):
        raise ValueError("wpis modelu to słownik z polami name, profile i weights")
    unknown = set(entry) - FIELDS
    if unknown:
        raise ValueError(f"nieznane pola {sorted(unknown)}")
    name = entry.get("name", base.name if base else None)
    if not isinstance(name, str) or not name.strip() or len(name) > MAX_NAME:
        raise ValueError(f"pole name (nazwa modelu, do {MAX_NAME} znaków) jest wymagane")
    profile = entry.get("profile", base.profile if base else None)
    if profile is not None and profile not in PROFILES:
        raise ValueError(f"profile to jedno z: {', '.join(PROFILES)}")
    return ModelPortfolio(
        key=key, name=name.strip(), profile=profile, weights=_weights(entry.get("weights")), origin=origin,
        source=_text(entry, "source", defaults.get("name")), url=_text(entry, "url", defaults.get("url")),
        as_of=_date(entry.get("as_of", defaults.get("as_of"))),
    )


def _weights(raw) -> dict[str, float]:
    if not isinstance(raw, dict) or not raw:
        raise ValueError("pole weights (udziały klas w procentach, np. {equity_global: 60, edo: 40}) jest wymagane")
    unknown = [str(c) for c in raw if c not in MODEL_CLASSES]
    if unknown:
        raise ValueError(f"nieznane klasy {unknown}; dostępne: {', '.join(MODEL_CLASSES)}")
    weights = {}
    for model_class, value in raw.items():
        if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= 100:
            raise ValueError(f"udział {model_class} to liczba od 0 do 100, nie {value!r}")
        if value:
            weights[model_class] = float(value)
    total = sum(weights.values())
    if abs(total - 100) > TOLERANCE:
        raise ValueError(f"udziały sumują się do {total:g}%, a powinny do 100%".replace(".", ","))
    return {model_class: value / 100 for model_class, value in weights.items()}


def _text(entry: dict, name: str, default: str | None) -> str | None:
    value = entry.get(name, default)
    if value is not None and not isinstance(value, str):
        raise ValueError(f"pole {name} to tekst")
    return value


def _date(value) -> date | None:
    if value is None or isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise ValueError(f"as_of to data w postaci RRRR-MM-DD, nie {value!r}") from exc
