"""Bounded HTTP and endpoint policy. Validate DNS immediately before pinned connections."""

import ipaddress
import json
import socket
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

import httpx

from .errors import ProviderError
from .ports import ProviderConfig

FIXED_URLS = {
    "openai": "https://api.openai.com/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "anthropic": "https://api.anthropic.com",
    "gemini": "https://generativelanguage.googleapis.com",
    "nvidia": "https://integrate.api.nvidia.com/v1",
    "ollama": "http://localhost:11434",
}
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "host.docker.internal"})


def strict_json(raw: str | bytes) -> Any:
    def invalid(_: str) -> None:
        raise ValueError("nonfinite JSON")

    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    return json.loads(raw, parse_constant=invalid, object_pairs_hook=unique)


class EndpointPolicy:
    def __init__(self, config: ProviderConfig) -> None:
        if config.provider not in FIXED_URLS and config.provider != "custom":
            raise ProviderError("missing_config")
        base = config.base_url or FIXED_URLS.get(config.provider)
        if not base:
            raise ProviderError("missing_config")
        if (
            config.provider not in {"custom", "ollama"}
            and base.rstrip("/") != FIXED_URLS[config.provider]
        ):
            raise ProviderError("missing_config")
        try:
            parsed = urlsplit(base)
            self.port = parsed.port or (443 if parsed.scheme == "https" else 80)
        except ValueError:
            raise ProviderError("missing_config") from None
        if (
            not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or parsed.scheme not in {"http", "https"}
            or "\\" in base
            or any(ord(c) < 33 for c in base)
        ):
            raise ProviderError("missing_config")
        self.host = parsed.hostname
        self.local = (
            not config.hosted
            and config.provider in {"ollama", "custom"}
            and self.host in LOCAL_HOSTS
        )
        if (
            config.provider in {"openai", "openrouter", "anthropic", "gemini", "nvidia"}
            and not config.hosted
        ):
            raise ProviderError("missing_config")
        if config.hosted and not config.destination_consent:
            raise ProviderError("missing_config")
        if not config.hosted and not self.local:
            raise ProviderError("missing_config")
        if parsed.scheme != "https" and not self.local:
            raise ProviderError("missing_config")
        self.base_url = base.rstrip("/")
        self.identity = self.base_url
        try:
            ipaddress.ip_address(self.host)
        except ValueError:
            pass
        else:
            self.validate_address(self.host)

    def validate_address(self, address: str) -> None:
        ip = ipaddress.ip_address(address)
        # IPv4 mapped IPv6 must obey the embedded address policy as well.
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if (
            ip.is_link_local
            or ip.is_multicast
            or ip.is_unspecified
            or (ip.is_reserved and not (self.local and ip.is_loopback))
        ):
            raise ProviderError("missing_config")
        if not ip.is_global and not self.local:
            raise ProviderError("missing_config")
        if (
            self.local
            and self.host == "host.docker.internal"
            and not (ip.is_private or ip.is_loopback)
        ):
            raise ProviderError("missing_config")
        if self.local and self.host in {"localhost", "127.0.0.1", "::1"} and not ip.is_loopback:
            raise ProviderError("missing_config")

    def resolve(self) -> str:
        try:
            answers = socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM)
        except OSError:
            raise ProviderError("unavailable") from None
        addresses = list(dict.fromkeys(str(row[4][0]) for row in answers))
        if not addresses:
            raise ProviderError("unavailable", True)
        for address in addresses:
            self.validate_address(address)
        return addresses[0]


class PinnedTransport(httpx.BaseTransport):
    def __init__(self, policy: EndpointPolicy) -> None:
        self.policy = policy
        self.inner = httpx.HTTPTransport(retries=0, trust_env=False)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if (
            request.url.host != self.policy.host
            or (request.url.port or (443 if request.url.scheme == "https" else 80))
            != self.policy.port
        ):
            raise ProviderError("missing_config")
        address = self.policy.resolve()
        host = request.url.netloc.decode("ascii")
        request.headers["host"] = host
        request.extensions["sni_hostname"] = self.policy.host
        request.url = request.url.copy_with(host=address)
        # HTTPX receives IP literal, so httpcore cannot resolve an attacker-controlled hostname.
        return self.inner.handle_request(request)

    def close(self) -> None:
        self.inner.close()


class Transport:
    def __init__(
        self,
        config: ProviderConfig,
        key: str | None,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.policy = EndpointPolicy(config)
        self.config = config
        self.key = key
        self.transport = transport
        self.sleep = sleep

    def post(self, path: str, payload: dict[str, Any], *, limit: int) -> dict[str, Any]:
        headers = {"Accept": "application/json"}
        if self.key:
            if self.config.provider == "anthropic":
                headers["x-api-key"] = self.key
            elif self.config.provider == "gemini":
                headers["x-goog-api-key"] = self.key
            else:
                headers["Authorization"] = "Bearer " + self.key
        if self.config.provider == "anthropic":
            headers["anthropic-version"] = "2023-06-01"
        for attempt in range(3):
            try:
                with (
                    httpx.Client(
                        transport=self.transport or PinnedTransport(self.policy),
                        timeout=httpx.Timeout(60),
                        follow_redirects=False,
                        trust_env=False,
                    ) as client,
                    client.stream(
                        "POST", self.policy.base_url + path, json=payload, headers=headers
                    ) as response,
                ):
                    code = response.status_code
                    if code in {401, 403}:
                        raise ProviderError("invalid_key")
                    if code == 429:
                        raise ProviderError("rate_limited", True)
                    if code >= 500:
                        raise ProviderError("unavailable", True)
                    if code in {400, 404, 422}:
                        error = ProviderError("unsupported_model")
                        if code == 400:
                            # Inspect only a small, structured error. Never retain remote messages.
                            raw = bytearray()
                            for chunk in response.iter_bytes(chunk_size=8192):
                                raw.extend(chunk)
                                if len(raw) > 32768:
                                    break
                            if len(raw) <= 32768:
                                try:
                                    detail = strict_json(bytes(raw))["error"]
                                    error.schema_mode_unsupported = (
                                        isinstance(detail, dict)
                                        and detail.get("code")
                                        in {
                                            "unsupported_parameter",
                                            "unsupported_value",
                                            "unsupported_response_format",
                                        }
                                        and detail.get("param")
                                        in {
                                            "response_format",
                                            "format",
                                            "generationConfig.responseJsonSchema",
                                        }
                                    )
                                except (KeyError, TypeError, ValueError, RecursionError):
                                    pass
                        raise error
                    if code < 200 or code >= 300:
                        raise ProviderError("unavailable")
                    output = bytearray()
                    for chunk in response.iter_bytes(chunk_size=8192):
                        output.extend(chunk)
                        if len(output) > limit:
                            raise ProviderError("invalid_output")
                    try:
                        result = strict_json(bytes(output))
                    except (ValueError, UnicodeError, RecursionError):
                        raise ProviderError("invalid_output") from None
                    if not isinstance(result, dict):
                        raise ProviderError("invalid_output")
                    return result
            except httpx.TimeoutException:
                error = ProviderError("unavailable", True)
            except httpx.HTTPError:
                raise ProviderError("unavailable") from None
            except ProviderError as caught:
                error = caught
            if not error.retryable or attempt == 2:
                raise error from None
            self.sleep(float(attempt + 1))
        raise ProviderError("unavailable", True)
