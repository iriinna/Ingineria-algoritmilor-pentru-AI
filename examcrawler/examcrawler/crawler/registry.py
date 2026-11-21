"""Adapter discovery: every module in examcrawler.crawler.adapters defining a BaseAdapter subclass."""

from __future__ import annotations

import importlib
import inspect
import pkgutil
from functools import lru_cache

from examcrawler.crawler import adapters as adapters_pkg
from examcrawler.crawler.base import AdapterContext, BaseAdapter


@lru_cache(maxsize=1)
def adapter_classes() -> dict[str, type[BaseAdapter]]:
    found: dict[str, type[BaseAdapter]] = {}
    for module_info in sorted(pkgutil.iter_modules(adapters_pkg.__path__), key=lambda m: m.name):
        module = importlib.import_module(f"{adapters_pkg.__name__}.{module_info.name}")
        for _name, obj in inspect.getmembers(module, inspect.isclass):
            if (
                issubclass(obj, BaseAdapter)
                and obj.__module__ == module.__name__
                and not inspect.isabstract(obj)
                and isinstance(getattr(obj, "slug", None), str)
            ):
                if obj.slug in found:
                    raise RuntimeError(f"duplicate adapter slug {obj.slug!r}")
                found[obj.slug] = obj
    return dict(sorted(found.items()))


def available_slugs() -> list[str]:
    return list(adapter_classes())


def resolve_slugs(selection: str) -> list[str]:
    """``all`` or a comma-separated list of slugs."""
    known = available_slugs()
    if selection.strip().lower() == "all":
        return known
    wanted = [s.strip() for s in selection.split(",") if s.strip()]
    unknown = [s for s in wanted if s not in known]
    if unknown:
        raise KeyError(f"unknown adapter(s): {', '.join(unknown)}; available: {', '.join(known)}")
    return wanted


def create_adapter(slug: str, ctx: AdapterContext) -> BaseAdapter:
    try:
        cls = adapter_classes()[slug]
    except KeyError as exc:
        raise KeyError(f"unknown adapter {slug!r}") from exc
    return cls(ctx)
