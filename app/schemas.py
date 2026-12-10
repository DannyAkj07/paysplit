import uuid

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator, field_serializer
from typing import Literal


class RegisterRequest(BaseModel):
    first_name: str = Field(min_length=1, max_length=50)
    last_name: str = Field(min_length=1, max_length=50)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    confirm_password: str

    @model_validator(mode="after")
    def passwords_match(self):
        if self.password != self.confirm_password:
            raise ValueError("Passwords do not match")
        return self


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    first_name: str
    last_name: str
    email: str


class WalletRequest(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    category: Literal["Savings", "Emergency", "Rent", "Bills",
                      "Education", "Travel", "Investment", "Other"]
    target_kobo: int | None = Field(default=None, gt=0, strict=True)


class WalletResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    category: str
    target_kobo: int | None
    balance_kobo: int = 0


class BeneficiaryRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    category: Literal["Family", "Personal", "Rent", "Utilities",
                      "Education", "Bills", "Other"]
    bank_code: str = Field(pattern=r"^[0-9]{3,10}$")
    account_number: str = Field(pattern=r"^[0-9]{10}$")


class BeneficiaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    category: str
    bank_code: str
    account_number: str

    @field_serializer("account_number")
    def mask(self, value):
        return "******" + value[-4:]


class RuleRequest(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    wallet_id: uuid.UUID | None = None
    beneficiary_id: uuid.UUID | None = None
    method: Literal["fixed", "percentage"]
    value: int = Field(gt=0, strict=True)
    priority: int = Field(ge=1, le=10)
    active: bool = True

    @model_validator(mode="after")
    def check_rule(self):
        if (self.wallet_id is None) == (self.beneficiary_id is None):
            raise ValueError("Choose one wallet or one beneficiary")
        if self.method == "percentage" and self.value > 10_000:
            raise ValueError("Percentage cannot exceed 100%")
        return self


class RuleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    wallet_id: uuid.UUID | None
    beneficiary_id: uuid.UUID | None
    method: str
    value: int
    priority: int
    active: bool


class SalaryAccountRequest(BaseModel):
    phone: str = Field(pattern=r"^\+234[0-9]{10}$")
    bvn: str = Field(pattern=r"^[0-9]{11}$")


class SalaryAccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    account_number: str
    account_name: str
    bank_name: str

class RuleUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=50)
    method: Literal["fixed", "percentage"] | None = None
    value: int | None = Field(default=None, gt=0, strict=True)
    priority: int | None = Field(default=None, ge=1, le=10)
    active: bool | None = None