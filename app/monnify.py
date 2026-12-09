import uuid

import httpx

from app.config import settings
from app.payments import PaymentError, VirtualAccount

BASE = "https://sandbox.monnify.com"


class MonnifyProvider:
    def _post(self, path, **options):
        try:
            response = httpx.post(BASE + path, timeout=30, **options)
            body = response.json()
        except (httpx.HTTPError, ValueError):
            raise PaymentError("Payment provider unavailable")
        if response.is_error or not body.get("requestSuccessful"):
            raise PaymentError(
                body.get("responseMessage", "Request rejected")
            )
        return body["responseBody"]

    def create_virtual_account(
        self, email, first_name, last_name, phone, bvn
    ):
        login = self._post(
            "/api/v1/auth/login",
            auth=(settings.monnify_api_key, settings.monnify_secret_key),
        )
        reference = "ps-" + uuid.uuid5(uuid.NAMESPACE_URL, email).hex
        name = f"{first_name} {last_name}"
        data = self._post(
            "/api/v2/bank-transfer/reserved-accounts",
            headers={"Authorization": f"Bearer {login['accessToken']}"},
            json={
                "accountReference": reference,
                "accountName": name,
                "currencyCode": "NGN",
                "contractCode": settings.monnify_contract_code,
                "customerEmail": email,
                "customerName": name,
                "bvn": bvn,
                "getAllAvailableBanks": True,
            },
        )
        bank = data["accounts"][0]
        return VirtualAccount(
            reference, bank["accountNumber"],
            bank.get("accountName", name), bank["bankName"],
        )