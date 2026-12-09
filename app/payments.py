from dataclasses import dataclass
from typing import Protocol


class PaymentError(Exception):
    pass


@dataclass
class VirtualAccount:
    customer_ref: str
    account_number: str
    account_name: str
    bank_name: str


class PaymentProvider(Protocol):
    def create_virtual_account(
        self, email, first_name, last_name, phone, bvn
    ) -> VirtualAccount: ...


@dataclass
class PayIn:
    customer_ref: str
    reference: str
    amount_kobo: int
