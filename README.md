# PaySplit API

PaySplit is a backend service built with FastAPI, PostgreSQL, and SQLAlchemy that routes incoming Naira salaries into savings wallets and external bank accounts based on the user defined priority rules.

**Live API docs:**  https://paysplit-19tf.onrender.com/docs  
**Demo Video:**  https://drive.google.com/file/d/1pnVwjt-ys4a3oULizJIw7w62INJ8P0K-/view?usp=sharing

## How It Works

1. **Onboarding & KYC:** Users register, log in for a JWT bearer token, and verify their BVN or NIN plus a selfie liveness check through Dojah before any money can be moved.
2. **Virtual Salary Account:** Verified users provision a dedicated Monnify virtual account to receive salary deposits.
3. **Destinations & Rules:** Users create internal savings wallets and external bank beneficiaries, then attach percentage (in basis points, where `10000` = `100%`) or fixed-amount rules ordered by priority (`1` to `10`).
4. **Automated & Manual Splits:** When Monnify sends a `SUCCESSFUL_TRANSACTION` webhook (or when a user triggers `POST /splits/run-now`), PaySplit credits the user's salary account, calculates allocations in priority order, transfers beneficiary payouts, moves wallet allocations, and writes an immutable double-entry ledger record.

## Key Engineering Details

- **Integer Money Only:** Every Naira amount is stored in kobo as a `BigInteger` (`100` kobo = `₦1`) to avoid floating-point rounding errors.
- **Double-Entry Ledger:** Every movement writes balanced debit and credit lines (`SUM(amount_kobo) == 0`). PostgreSQL triggers block `UPDATE` and `DELETE` operations on `ledger_transactions` and `ledger_lines`. Account and wallet balances are computed by summing ledger lines rather than storing mutable balance columns.
- **Provider Isolation:** External calls to Dojah (`app/kyc.py`) and Monnify (`app/monnify.py`) sit behind `Protocol` interfaces so core split and ledger logic does not depend on vendor-specific payloads.
- **Idempotency & Locking:** Duplicate webhooks are safely ignored using unique ledger references (`payin:{ref}`, `exec:{ref}`, `split:{exec_ref}:{rule_id}`) and `SELECT ... FOR UPDATE` row locks.
- **PII Masking:** Raw BVNs/NINs and beneficiary bank account numbers are masked (`*******2222`, `******6789`) in database storage and API responses.

## Project Layout

- `app/main.py` - FastAPI setup, router registration, and startup database guards
- `app/config.py` - Environment variable loading with Pydantic Settings
- `app/database.py` - SQLAlchemy engine and session dependency
- `app/models.py` - Database tables (`users`, `accounts`, `ledger_transactions`, `ledger_lines`, `wallets`, `beneficiaries`, `split_rules`, `salary_accounts`, `split_executions`, `split_execution_items`)
- `app/schemas.py` - Request validation and response formatting
- `app/auth.py` & `app/security.py` - Argon2 password hashing and JWT authentication
- `app/kyc.py` - Dojah BVN/NIN + liveness adapter and `/kyc` endpoints
- `app/monnify.py` & `app/payments.py` - Monnify virtual account, webhook signature verification, and transfer adapter
- `app/destinations.py` - CRUD endpoints for wallets, beneficiaries, and split rules
- `app/salary.py` - Virtual salary account setup and derived balance lookup
- `app/split_engine.py` - Pure priority-based allocation calculator
- `app/ledger.py` - Double-entry transaction posting and immutability triggers
- `app/webhooks.py` - Monnify webhook handler, split execution, history, ledger audit log, and admin test pay-in
- `scripts/simulate_payin.py` - Helper script to send signed sandbox webhook requests locally
- `tests/` - `pytest` unit and integration test suite

## Running Locally

1. Clone the repo and create a virtual environment:

    git clone [https://github.com/DannyAkj07/paysplit.git](https://github.com/DannyAkj07/paysplit.git)
    cd paysplit
    python -m venv .venv
    .venv\Scripts\Activate.ps1

2. Install dependencies:

    pip install -r requirements.txt

3. Create a `.env` file in the root directory:

    DATABASE_URL=postgresql://user:password@host/dbname?sslmode=require
    SECRET_KEY=your_jwt_secret
    MONNIFY_API_KEY=your_monnify_api_key
    MONNIFY_SECRET_KEY=your_monnify_secret_key
    MONNIFY_CONTRACT_CODE=your_monnify_contract_code
    DOJAH_APP_ID=your_dojah_app_id
    DOJAH_SECRET_KEY=your_dojah_secret_key

4. Run the test suite:

    python -m pytest -v

5. Start the server:

    uvicorn app.main:app --reload

Open `http://127.0.0.1:8000/docs` in your browser to test the endpoints.

## Endpoints

| Method | Path | Purpose |
| :--- | :--- | :--- |
| POST | `/auth/register` | Register a new user |
| POST | `/auth/login` | Get a JWT access token |
| GET | `/auth/me` | View authenticated user profile |
| GET | `/kyc/status` | Check current KYC verification state |
| POST | `/kyc/verify` | Submit BVN/NIN and selfie for Dojah verification |
| POST | `/salary-account` | Provision a Monnify reserved virtual account |
| GET | `/salary-account/balance` | Get derived salary balance in kobo |
| POST / GET | `/wallets` | Create or list wallets with derived balances |
| POST / GET | `/beneficiaries` | Create or list external bank beneficiaries |
| POST / GET | `/rules` | Create or list split rules |
| PATCH / DELETE | `/rules/{rule_id}` | Update, pause/activate, or delete a split rule |
| POST | `/webhooks/monnify` | Handle signed Monnify pay-in webhooks and auto-split |
| POST | `/splits/run-now` | Trigger a split run manually on available salary balance |
| GET | `/splits/history` | View past split executions and per-rule breakdowns |
| GET | `/transactions` | View double-entry ledger entries for user accounts |
| POST | `/admin/users/{user_id}/payin` | Admin-only simulated salary credit for demos |
