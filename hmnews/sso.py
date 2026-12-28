"""hm-access/1 verification (hmkit contract/spec.md §3).

HMC issues the token; HMNews verifies it locally, with no call back to HMC
per request. Ported from hmbi's `sso.py`, same verdict names, so the
pinned vectors check it unchanged.

`cryptography`'s Ed25519 is used deliberately, never the kit's pure-Python
`hmtoken.py`, which is a reference for tests and is not constant-time.
"""
from __future__ import annotations

import base64
import json
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

LEEWAY = 30
MAX_TTL = 900

# HMC acting for itself (contract §8); never issued to a person.
GOVERNOR_SUB = "hmc"


class SignedOut(Exception):
    """No valid hm-access/1 token on the request: a page goes to HMC's sign-in, the API answers 401."""


def token_of(request) -> str | None:
    """The caller's hm-access/1 token: `Authorization: Bearer` wins over HMC's `hm_access` cookie."""
    header = request.headers.get("authorization", "")
    return header[7:].strip() if header.lower().startswith("bearer ") else request.cookies.get("hm_access")


def _b64u_decode(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def _load_keys(jwks: dict) -> dict[str, Ed25519PublicKey]:
    out = {}
    for k in (jwks or {}).get("keys", []):
        if k.get("kty") != "OKP" or k.get("crv") != "Ed25519" or not k.get("kid"):
            continue
        try:
            raw = _b64u_decode(k["x"])
            out[k["kid"]] = Ed25519PublicKey.from_public_bytes(raw)
        except Exception:
            continue
    return out


def verify(token: str, jwks: dict, aud: str, now: int) -> tuple[str, dict[str, Any]]:
    """Verdict names are exactly the `expect` values in
    the pinned vectors. The eleven rules run in the spec's
    order and the first failure is the verdict — nothing in the claims is
    trusted before the signature holds (rule 4 precedes 5-11)."""
    parts = (token or "").split(".")
    if len(parts) != 3:
        return "malformed", {}
    header_b64, claims_b64, sig_b64 = parts
    try:
        header = json.loads(_b64u_decode(header_b64))
        claims = json.loads(_b64u_decode(claims_b64))
        sig = _b64u_decode(sig_b64)
    except Exception:
        return "malformed", {}
    # Valid base64url and valid JSON is not enough: `[1,2,3]` decodes cleanly
    # but has no .get() a claim name means anything on.
    if not isinstance(header, dict) or not isinstance(claims, dict):
        return "malformed", {}

    if header.get("alg") != "EdDSA":
        return "alg", claims

    kid = header.get("kid")
    keys = _load_keys(jwks)
    if kid not in keys:
        return "kid", claims

    signed = f"{header_b64}.{claims_b64}".encode("ascii")
    try:
        keys[kid].verify(sig, signed)
    except Exception:
        return "signature", claims

    if claims.get("iss") != "hmc":
        return "iss", claims
    if claims.get("aud") != aud:
        return "aud", claims
    sub = claims.get("sub")
    if not isinstance(sub, str) or not sub:
        return "sub", claims
    iat, exp = claims.get("iat"), claims.get("exp")
    # type(x) is int, not isinstance: bool is an int subclass in Python, and
    # a JSON true/false must not silently pass as 1/0 here.
    if type(iat) is not int or type(exp) is not int:
        return "exp", claims
    if exp - iat > MAX_TTL:
        return "ttl", claims
    if now > exp + LEEWAY:
        return "expired", claims
    if iat > now + LEEWAY:
        return "iat", claims
    return "valid", claims
