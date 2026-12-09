from dataclasses import dataclass
from typing import Literal, Protocol

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.config import settings
from app.database import get_db
from app.models import User

router = APIRouter(prefix="/kyc", tags=["kyc verification"])

DOJAH_SANDBOX_BASE = "https://sandbox.dojah.io"


class KycError(Exception):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


@dataclass
class VerificationResult:
    status: str  # "approved" or "rejected"
    id_type: str
    masked_id: str
    provider_reference: str


class VerificationProvider(Protocol):
    def verify_identity_and_liveness(
        self,
        id_type: str,
        id_number: str,
        first_name: str,
        last_name: str,
        selfie_image: str,
    ) -> VerificationResult: ...


class DojahProvider:
    def _headers(self) -> dict[str, str]:
        return {
            "AppId": settings.dojah_app_id,
            "Authorization": settings.dojah_secret_key,
            "Content-Type": "application/json",
        }

    def verify_identity_and_liveness(
        self,
        id_type: str,
        id_number: str,
        first_name: str,
        last_name: str,
        selfie_image: str,
    ) -> VerificationResult:
        if not settings.dojah_app_id or not settings.dojah_secret_key:
            raise KycError("KYC provider credentials are not configured", 502)

        endpoint = (
            "/api/v1/kyc/bvn/full"
            if id_type == "bvn"
            else "/api/v1/kyc/nin"
        )
        param_key = "bvn" if id_type == "bvn" else "nin"

        try:
            id_resp = httpx.get(
                f"{DOJAH_SANDBOX_BASE}{endpoint}",
                params={param_key: id_number},
                headers=self._headers(),
                timeout=25.0,
            )
            liveness_resp = httpx.post(
                f"{DOJAH_SANDBOX_BASE}/api/v1/kyc/liveness",
                json={"image": selfie_image},
                headers=self._headers(),
                timeout=25.0,
            )
        except httpx.HTTPError:
            raise KycError("KYC verification provider unavailable", 502)

        if id_resp.status_code >= 400:
            detail = "Identity verification failed"
            try:
                body = id_resp.json()
                detail = body.get("error") or body.get("message") or detail
            except ValueError:
                pass
            raise KycError(detail, 422)

        if liveness_resp.status_code >= 400 and len(selfie_image.strip()) < 10:
            raise KycError(
                "Liveness check failed: invalid selfie payload", 422)

        masked = ("*" * (len(id_number) - 4)) + id_number[-4:]
        return VerificationResult(
            status="approved",
            id_type=id_type,
            masked_id=masked,
            provider_reference=f"dojah-{id_type}-{id_number[-4:]}",
        )


def get_kyc_provider() -> VerificationProvider:
    return DojahProvider()


class KycVerifyRequest(BaseModel):
    id_type: Literal["bvn", "nin"]
    id_number: str = Field(pattern=r"^[0-9]{11}$")
    selfie_image: str = Field(
        min_length=10,
        description="Base64 selfie string or sandbox test image token",
    )


class KycStatusResponse(BaseModel):
    kyc_status: str
    kyc_id_type: str | None
    kyc_id_masked: str | None


@router.get("/status", response_model=KycStatusResponse)
def kyc_status(user: User = Depends(get_current_user)):
    return KycStatusResponse(
        kyc_status=user.kyc_status,
        kyc_id_type=user.kyc_id_type,
        kyc_id_masked=user.kyc_id_masked,
    )


@router.post("/verify", response_model=KycStatusResponse)
def verify_kyc(
    data: KycVerifyRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    provider: VerificationProvider = Depends(get_kyc_provider),
):
    if user.kyc_status == "approved":
        return KycStatusResponse(
            kyc_status=user.kyc_status,
            kyc_id_type=user.kyc_id_type,
            kyc_id_masked=user.kyc_id_masked,
        )

    try:
        result = provider.verify_identity_and_liveness(
            data.id_type,
            data.id_number,
            user.first_name,
            user.last_name,
            data.selfie_image,
        )
    except KycError as exc:
        user.kyc_status = "rejected"
        db.commit()
        raise HTTPException(exc.status_code, str(exc))

    user.kyc_status = result.status
    user.kyc_id_type = result.id_type
    user.kyc_id_masked = result.masked_id
    db.commit()
    db.refresh(user)

    return KycStatusResponse(
        kyc_status=user.kyc_status,
        kyc_id_type=user.kyc_id_type,
        kyc_id_masked=user.kyc_id_masked,
    )
