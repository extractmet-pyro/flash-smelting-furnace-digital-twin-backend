"""Read-only OPC UA adapter INTERFACE. Optional dependency (`asyncua`) is not
installed by default; the adapter refuses to start without it and exposes no
write/call methods (subscriptions/reads only). Live plant connection requires
site security review, certificates and a DMZ/historian architecture."""
from __future__ import annotations

from typing import Dict, List


class OpcUaReadOnly:
    read_only = True

    def __init__(self, endpoint: str, node_map: Dict[str, str], client=None):
        self.endpoint = endpoint
        self.node_map = node_map
        self.client = client  # injected for tests (mock); real use requires asyncua
        if client is None:
            try:
                import asyncua  # noqa: F401
            except ImportError as exc:
                raise RuntimeError("asyncua not installed - OPC UA adapter disabled in this deployment") from exc

    def read(self, canonical_tags: List[str]) -> List[dict]:
        out = []
        for t in canonical_tags:
            node = self.node_map[t]
            v, q, ts = self.client.read_value(node)
            out.append(dict(tag=t, node=node, value=v, quality=q, timestamp=ts))
        return out

    def __getattr__(self, name):
        if name.startswith("write") or name in ("call_method", "set_value"):
            raise PermissionError("write operations are not available in the read-only adapter")
        raise AttributeError(name)
