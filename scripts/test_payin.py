import hashlib
import hmac
import json
import uuid
import httpx
from app.config import settings

# The email I registered on Render
USER_EMAIL = "danak@gmail.com"
customer_ref = "ps-" + uuid.uuid5(uuid.NAMESPACE_URL, USER_EMAIL.lower()).hex

payload = {
    "eventType": "SUCCESSFUL_TRANSACTION",
    "eventData": {
        "transactionReference": f"MNFY|TEST|{uuid.uuid4().hex[:10].upper()}",
        "paymentReference": f"REF-{uuid.uuid4().hex[:8].upper()}",
        "amountPaid": 600000.00,
        "paymentStatus": "PAID",
        "currency": "NGN",
        "product": {
            "type": "RESERVED_ACCOUNT",
            "reference": customer_ref,
        },
    },
}

raw_body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
signature = hmac.new(
    settings.monnify_secret_key.encode("utf-8"),
    raw_body,
    hashlib.sha512,
).hexdigest()

resp = httpx.post(
    "https://paysplit-19tf.onrender.com/webhooks/monnify",
    content=raw_body,
    headers={
        "Content-Type": "application/json",
        "monnify-signature": signature,
    },
    timeout=30.0,
)
print("Webhook status:", resp.status_code, resp.json())
