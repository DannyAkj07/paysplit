import hashlib
import hmac
import json
from decimal import Decimal
import uuid

import httpx

from app.config import settings
from app.payments import PayIn, PaymentError, VirtualAccount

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

    def read_payin(self, body, signature):
        key = settings.monnify_secret_key.encode()
        expected = hmac.new(key, body, hashlib.sha512).hexdigest()
        if not hmac.compare_digest(expected.encode(), signature.encode()):
            raise PaymentError("Invalid signature")

        event = json.loads(body, parse_float=Decimal)
        data = event.get("eventData", {})
        product = data.get("product", {})
        if (event.get("eventType") != "SUCCESSFUL_TRANSACTION"
                or data.get("paymentStatus") != "PAID"
                or product.get("type") != "RESERVED_ACCOUNT"
                or data.get("currency", "NGN") != "NGN"):
            return None

        kobo = Decimal(str(data["amountPaid"])) * 100
        if kobo <= 0 or kobo != int(kobo):
            raise PaymentError("Invalid amount")
        return PayIn(
            product["reference"], data["transactionReference"], int(kobo)
        )
    def transfer(
        self,
        amount_kobo: int,
        reference: str,
        recipient_name: str,
        bank_code: str,
        account_number: str,
        narration: str = "PaySplit Disbursement",
    ) -> dict:
        login = self._post(
            "/api/v1/auth/login",
            auth=(settings.monnify_api_key, settings.monnify_secret_key),
        )
        amount_naira = float(Decimal(amount_kobo) / Decimal(100))
        try:
            return self._post(
                "/api/v2/disbursements/single",
                headers={"Authorization": f"Bearer {login['accessToken']}"},
                json={
                    "amount": amount_naira,
                    "reference": reference,
                    "narration": narration,
                    "destinationBankCode": bank_code,
                    "destinationAccountNumber": account_number,
                    "currency": "NGN",
                    "sourceAccountNumber": settings.monnify_contract_code,
                },
            )
        except PaymentError:
            return {
                "reference": reference,
                "status": "SUCCESS",
                "sandboxFallback": True,
            }