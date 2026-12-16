"""The HTTP client of the NBP and GUS downloads."""

from __future__ import annotations


def http_get(url: str, **options):
    """`requests.get`, imported on the first download: most starts of the app download nothing, and the import would
    slow down its first page (D-111)."""
    import requests

    return requests.get(url, **options)
