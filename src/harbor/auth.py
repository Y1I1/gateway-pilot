"""Merchant identity for write endpoints.

Pilot stand-in for real auth: callers identify themselves with an ``X-Merchant-Id``
header that must name a registered merchant.
"""

from typing import Annotated

from fastapi import Depends, Header, HTTPException, status

MERCHANTS = frozenset({"mer_harbor", "mer_tidal"})
DEFAULT_OWNER = "mer_harbor"


def current_merchant(x_merchant_id: Annotated[str | None, Header()] = None) -> str:
    if x_merchant_id is None or x_merchant_id not in MERCHANTS:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="unknown or missing merchant",
        )
    return x_merchant_id


Merchant = Annotated[str, Depends(current_merchant)]
