# Architecture and threat model

## Separation of concerns
| Concern | Where | Why there |
|---|---|---|
| Presentation, caching, browser security | `web/` | Replaceable without touching rules or data |
| Rules (who may do what, publishing flow, analysis) | `core/dfot_core/domain`, `news_service.py`, `auth_service.py` | One place to review and test; `Policy` hides the numbers and role tables from other layers |
| Persistence, encryption, indexing | `store/` | The only code that sees the database and the keys |
| Shared security primitives | `common/dfot_common` | One reviewed implementation of encryption, signing and safe XML |

Object-oriented, encapsulated services: `Vault`, `ServiceSigner`, `Database`, `VectorIndex`, repositories (store); `Policy`, `TextAnalyzer`,
`MorseAcrostic`, `Vectorizer`, `Dewey`, `LeanModel`, `Article`, `AuthService`, `NewsService`, `StoreGateway` (core); `CoreClient`, blueprints (web).
Each tier reaches the next only through a gateway class.

## Trust boundaries and main threats
| Threat | Defence |
|---|---|
| Stolen database file or disk snapshot | Per-record AES-256-GCM, per-purpose keys, key not on the disk |
| Ciphertext moved between rows | Record identity is authenticated data; it fails to open |
| Forged or replayed internal calls | HMAC signature with timestamp and nonce; private networks |
| Hostile XML (XXE, entity bombs) | DTDs and entities refused, size cap |
| Stolen or guessed staff passwords | scrypt, lock-out, throttling, same error for unknown accounts, audit log |
| XSS, clickjacking, CSRF | No scripts, strict CSP, autoescaping, frame-ancestors none, CSRF tokens, SameSite=Strict |
| Privilege escalation | Roles checked in the core tier on every action, not in the UI |
| Traffic spikes | Page cache, ETags, per-IP limits, stateless web and core tiers |
| Loss of the encryption key | Documented: copy `STORE_KEY` to a password manager; rotation supported |

## Ethics
Data minimisation (readers are anonymous, no cookies), transparency (the about page describes every automatic score), human accountability
(editors publish; the audit log records who), erasure on request, and cautious automation (weak evidence is shown as centre, wording is rated, not people).
