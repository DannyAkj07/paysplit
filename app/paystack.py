import httpx

from app.config import settings
from app.payments import PaymentError, VirtualAccount


class PaystackProvider:
    def _post(self, path, payload):
        key = settings.paystack_secret_key
        try:
            response = httpx.post(
                f"https://api.paystack.co{path}",
                json=payload,
                headers={"Authorization": f"Bearer {key}"},
                timeout=30,
            )
            body = response.json()
        except (httpx.HTTPError, ValueError):
            raise PaymentError("Payment provider unavailable")
        if response.is_error or not body.get("status"):
            raise PaymentError(body.get("message", "Request rejected"))
        return body["data"]

    def create_virtual_account(self, email, first_name, last_name, phone):
        customer = self._post("/customer", {
            "email": email, "first_name": first_name,
            "last_name": last_name, "phone": phone,
        })
        account = self._post("/dedicated_account", {
            "customer": customer["customer_code"],
            "preferred_bank": "test-bank",
        })
        return VirtualAccount(
            customer["customer_code"], account["account_number"],
            account["account_name"], account["bank"]["name"],
        )