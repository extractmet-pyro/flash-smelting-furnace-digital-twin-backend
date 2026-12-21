"""Read-only historian adapter interface (vendor neutral) with a mock
transport for tests. No write methods exist by design."""
from __future__ import annotations

from typing import Dict, List, Protocol


class HistorianTransport(Protocol):
    def read(self, tags: List[str], start_utc: str, end_utc: str) -> List[dict]: ...


class MockHistorian:
    def __init__(self, data: Dict[str, List[tuple]]):
        self.data = data

    def read(self, tags, start_utc, end_utc):
        out = []
        for t in tags:
            for ts, v, q in self.data.get(t, []):
                if start_utc <= ts <= end_utc:
                    out.append(dict(tag=t, timestamp=ts, value=v, quality=q))
        return out


class HistorianAdapter:
    """Maps site tags to canonical tags; returns records with quality flags."""
    read_only = True

    def __init__(self, transport: HistorianTransport, tag_map: Dict[str, str]):
        self.t = transport
        self.map = tag_map

    def read(self, canonical_tags: List[str], start_utc: str, end_utc: str) -> List[dict]:
        inv = {v: k for k, v in self.map.items()}
        site = [inv.get(c, c) for c in canonical_tags]
        recs = self.t.read(site, start_utc, end_utc)
        for r in recs:
            r["canonical_tag"] = self.map.get(r["tag"], r["tag"])
        return recs
