"""Read-only desk data services (market data and reference lists).

Write-side collection stays in ``collection_repository``; this package never
creates indexes, never mutates market documents and never substitutes a source
when the requested adjustment is unavailable.
"""
