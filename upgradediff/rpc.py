"""The JSON-RPC calls upgradediff needs."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Optional


class RpcError(Exception):
    """The node did not answer, or answered with an error."""


class Rpc:
    def __init__(self, url: str, timeout: float = 20.0) -> None:
        self.url = url
        self.timeout = timeout
        self._id = 0

    def request(self, method: str, params: list) -> Any:
        self._id += 1
        payload = json.dumps({
            "jsonrpc": "2.0", "id": self._id, "method": method, "params": params,
        }).encode()
        request = urllib.request.Request(
            self.url, data=payload, headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = json.load(response)
        except (urllib.error.URLError, OSError) as exc:
            raise RpcError(f"could not reach {self.url}: {exc}") from exc
        except ValueError as exc:
            raise RpcError(f"{self.url} did not return JSON: {exc}") from exc
        if not isinstance(body, dict):
            raise RpcError(f"{self.url} returned an unexpected body")
        if "error" in body:
            raise RpcError(f"node returned an error for {method}: {body['error']}")
        return body.get("result")

    def get_code(self, address: str, block: str = "latest") -> str:
        result = self.request("eth_getCode", [address, block])
        if not isinstance(result, str):
            raise RpcError("eth_getCode returned no code")
        return result

    def get_storage_at(self, address: str, slot: str, block: str = "latest") -> str:
        result = self.request("eth_getStorageAt", [address, slot, block])
        if not isinstance(result, str):
            raise RpcError("eth_getStorageAt returned nothing")
        return result

    def block_number(self) -> int:
        result = self.request("eth_blockNumber", [])
        if not isinstance(result, str):
            raise RpcError("eth_blockNumber returned nothing")
        return int(result, 16)
