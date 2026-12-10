# Tool & Architecture Choices

Notes on why each library and pattern was selected for PaySplit, along with the main trade-offs.

## FastAPI
- **Why:** Built-in Pydantic v2 validation catches malformed payloads before they touch database code, Swagger UI (`/docs`) makes endpoint testing fast, and `Depends(...)` lets tests swap out the database and external KYC/payment providers cleanly.
- **Trade-off:** Unlike Django, FastAPI does not ship with a built-in admin UI or migration framework, so startup schema checks and admin test routes had to be written explicitly.

## PostgreSQL (Neon) + SQLAlchemy 2.0
- **Why:** Financial ledgers need ACID transactions, row-level locks (`SELECT ... FOR UPDATE`), `CHECK` constraints, and database triggers. Putting `BEFORE UPDATE OR DELETE` triggers on `ledger_transactions` and `ledger_lines` protects historical records at the database layer even if application code has a bug.
- **Trade-off:** Serverless Neon instances can have a brief cold start on idle connections, handled here with `pool_pre_ping=True`.

## Integer Kobo + Derived Balances
- **Why:** Standard floating-point math produces binary rounding errors (`0.1 + 0.2 != 0.3`). Storing money as integer kobo (`BigInteger`) and percentages as integer basis points (`10000` = `100%`) keeps math exact. Deriving balances via `SUM(amount_kobo)` over immutable ledger lines avoids race conditions on mutable balance columns.
- **Trade-off:** Summing ledger lines does slightly more read work than reading a cached balance column, though indexing `ledger_lines.account_id` keeps queries fast at this scale.

## Protocol Interfaces for Dojah & Monnify
- **Why:** Keeping `VerificationProvider` and `PaymentProvider` as Python `Protocol` interfaces isolates third-party URLs, headers, and sandbox fallbacks inside `app/kyc.py` and `app/monnify.py`. Adding another provider later does not require changing `split_engine.py` or `ledger.py`.
- **Trade-off:** Adds small data classes (`VerificationResult`, `VirtualAccount`, `PayIn`) to map vendor responses into internal types.

## JWT + Argon2 (`pwdlib`)
- **Why:** Stateless HS256 JWT tokens work cleanly for REST APIs without server-side session tables, and Argon2 provides memory-hard password hashing. Checking against a pre-computed `DUMMY_HASH` when an email is missing prevents response-time leaks during login.
- **Trade-off:** Short-lived tokens (30 minutes) require logging in again after expiry since refresh tokens were kept out of scope.
