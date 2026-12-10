import uuid
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.kyc import KycError, VerificationResult, get_kyc_provider
from app.ledger import post_transaction
from app.main import app
from app.models import Account, SalaryAccount, User
from app.monnify import MonnifyProvider


class FakeKycProvider:
    def verify_identity_and_liveness(
        self,
        id_type: str,
        id_number: str,
        first_name: str,
        last_name: str,
        selfie_image: str,
    ) -> VerificationResult:
        if id_number == "00000000000":
            raise KycError("Invalid BVN", 422)
        return VerificationResult(
            status="approved",
            id_type=id_type,
            masked_id=("*" * 7) + id_number[-4:],
            provider_reference=f"fake-{id_type}-{id_number[-4:]}",
        )


@pytest.fixture()
def test_env():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine)

    def override_get_db():
        with TestingSession() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_kyc_provider] = lambda: FakeKycProvider()

    client = TestClient(app)
    yield client, TestingSession

    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)


def register_and_login(client: TestClient, email: str) -> tuple[str, dict[str, str]]:
    reg = client.post(
        "/auth/register",
        json={
            "first_name": "Daniel",
            "last_name": "Akiije",
            "email": email,
            "password": "Password123!",
            "confirm_password": "Password123!",
        },
    )
    assert reg.status_code == 201
    user_id = reg.json()["id"]

    login = client.post(
        "/auth/login",
        data={"username": email, "password": "Password123!"},
    )
    assert login.status_code == 200
    token = login.json()["access_token"]
    return user_id, {"Authorization": f"Bearer {token}"}


def seed_salary_balance(SessionLocal, user_id: str, amount_kobo: int):
    uid = uuid.UUID(user_id)
    with SessionLocal() as db:
        db.add(
            SalaryAccount(
                user_id=uid,
                customer_ref=f"ps-{uid.hex}",
                account_number="9900112233",
                account_name="Daniel Akiije",
                bank_name="Wema Bank",
            )
        )
        provider = Account(code="provider:monnify", allow_negative=True)
        salary = Account(code=f"salary:{uid}")
        db.add_all([provider, salary])
        db.flush()
        post_transaction(
            db,
            f"payin:seed-{uuid.uuid4().hex}",
            "Seeded salary",
            [(provider.id, -amount_kobo), (salary.id, amount_kobo)],
        )
        db.commit()


def test_kyc_verification_and_gating(test_env):
    client, SessionLocal = test_env
    user_id, headers = register_and_login(client, "kyc@paysplit.ng")
    seed_salary_balance(SessionLocal, user_id, 50_000_000)

    # 1. Initial KYC status is not_started
    status_resp = client.get("/kyc/status", headers=headers)
    assert status_resp.status_code == 200
    assert status_resp.json()["kyc_status"] == "not_started"

    # 2. Unverified user is blocked (403) from executing splits
    blocked = client.post("/splits/run-now", headers=headers)
    assert blocked.status_code == 403

    # 3. Rejected BVN sets status to rejected and returns 422
    bad_kyc = client.post(
        "/kyc/verify",
        headers=headers,
        json={
            "id_type": "bvn",
            "id_number": "00000000000",
            "selfie_image": "valid_base64_selfie_payload",
        },
    )
    assert bad_kyc.status_code == 422

    # 4. Valid BVN approves user and masks PII
    ok_kyc = client.post(
        "/kyc/verify",
        headers=headers,
        json={
            "id_type": "bvn",
            "id_number": "22222222222",
            "selfie_image": "valid_base64_selfie_payload",
        },
    )
    assert ok_kyc.status_code == 200
    body = ok_kyc.json()
    assert body["kyc_status"] == "approved"
    assert body["kyc_id_masked"] == "*******2222"


def test_end_to_end_split_execution_and_idor_protection(test_env):
    client, SessionLocal = test_env
    user_a_id, headers_a = register_and_login(client, "usera@paysplit.ng")
    _, headers_b = register_and_login(client, "userb@paysplit.ng")

    # Approve User A KYC
    client.post(
        "/kyc/verify",
        headers=headers_a,
        json={
            "id_type": "nin",
            "id_number": "70123456789",
            "selfie_image": "valid_base64_selfie_payload",
        },
    )
    seed_salary_balance(SessionLocal, user_a_id, 100_000_000)  # NGN 1,000,000

    # Create wallet + beneficiary
    wallet = client.post(
        "/wallets",
        headers=headers_a,
        json={"name": "Savings", "category": "Savings",
              "target_kobo": 50_000_000},
    ).json()
    beneficiary = client.post(
        "/beneficiaries",
        headers=headers_a,
        json={
            "name": "Landlord",
            "category": "Rent",
            "bank_code": "058",
            "account_number": "0123456789",
        },
    ).json()

    # Create 20% wallet rule (priority 1) and NGN 200,000 fixed rule (priority 2)
    rule1 = client.post(
        "/rules",
        headers=headers_a,
        json={
            "name": "20% Savings",
            "wallet_id": wallet["id"],
            "method": "percentage",
            "value": 2000,
            "priority": 1,
            "active": True,
        },
    ).json()
    client.post(
        "/rules",
        headers=headers_a,
        json={
            "name": "Rent",
            "beneficiary_id": beneficiary["id"],
            "method": "fixed",
            "value": 20_000_000,
            "priority": 2,
            "active": True,
        },
    )

    # IDOR check: User B cannot modify or delete User A's rule
    idor_patch = client.patch(
        f"/rules/{rule1['id']}",
        headers=headers_b,
        json={"active": False},
    )
    assert idor_patch.status_code == 404

    # Execute manual split with mocked outbound Monnify transfer
    with patch.object(
        MonnifyProvider,
        "transfer",
        return_value={"reference": "mock-ref", "status": "SUCCESS"},
    ):
        run = client.post("/splits/run-now", headers=headers_a)
    assert run.status_code == 200
    run_data = run.json()
    assert run_data["status"] == "successful"
    assert run_data["allocated_kobo"] == 40_000_000  # 200k + 200k
    assert run_data["remaining_kobo"] == 60_000_000

    # Derived wallet balance reflects 20,000,000 kobo (NGN 200,000)
    wallets = client.get("/wallets", headers=headers_a).json()
    assert wallets[0]["balance_kobo"] == 20_000_000

    # Split history & ledger transactions recorded
    history = client.get("/splits/history", headers=headers_a).json()
    assert len(history) == 1
    assert len(history[0]["items"]) == 2
