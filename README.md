# dFoT services: Daily Flaws of Tomorrow, rebuilt as three services

The newspaper and the newsroom, split into three containers that talk through signed APIs. It is a new stack, separate from the
Streamlit app: pages are server-rendered, so readers need no JavaScript, no cookies and no trackers.

```
 readers ─► web  ──signed JSON──►  core  ──signed JSON──►  store ──► SQLite (encrypted fields, WAL)
 staff   ─► /staff                 rules, analytics,        encryption, XML documents,
            (UI only, no rules)    publishing, sign-in      vector index, users, audit
 port 8080  edge network           app network              data network (nothing else can reach it)
```

| Tier | Image | Owns | Never does |
|---|---|---|---|
| `web/` | Fedora 44 | Pages: the newspaper at `/` and the staff area at `/staff`, caching, security headers, CSRF | Business rules, data access |
| `core/` | Fedora 44 | Every rule: roles, publishing flow, text analytics, Morse acrostic, vectors, Dewey, political stream, sign-in | Touch the database file |
| `store/` | Fedora 44 | SQLite file, encryption at rest, XML article documents, vector index, users, audit | Make decisions |

## What each published story gets
Summary and **key takeaways** (bullets), word count and reading time, **keywords**, a **word cloud**, a list of **similar reports**
(vector search), the **Morse view** (first letter of every word, as Morse, drawn on the dot/dash binary tree shaded by use), and at the
end of the article the **political stream** (percentages across far left to far right, with a loaded-language level) and the **Dewey
Decimal** code. The analysis runs once, at publication, and is stored inside the article's XML document.

## Run it locally (Podman or Docker)
```bash
python scripts/gen_secrets.py         # writes .env with fresh random secrets (mode 600)
podman compose up --build             # or: docker compose up --build
# readers: http://localhost:8080      staff: http://localhost:8080/staff  (admin email and password are in .env)
```
Without containers: `pip install -r requirements.txt`, then run the three apps with `gunicorn 'dfot_store:create_app()'` and so on
(see the Containerfiles for the exact settings and environment variables).

## Deploy on Render
1. Put this folder at the root of a GitHub repository.
2. **New > Blueprint**, pick the repo. `render.yaml` creates two private services (store with a 5 GB disk, core) and one public web service.
   Private services and disks need paid plans; check plan names in the dashboard.
3. Enter `BOOTSTRAP_ADMIN_EMAIL` and `BOOTSTRAP_ADMIN_PASSWORD` when asked, then **delete both** after the first start.
4. **Copy `STORE_KEY` from the store service's Environment tab into a password manager now.** It encrypts everything in the database;
   without it the data and any backup are unreadable.
5. Open `https://YOUR-SERVICE.onrender.com/staff`, sign in, create reporter and editor accounts, and publish.

## The XML payload
Staff can paste a `<submission>` document at `/staff/payload`, or post it from a trusted machine with `scripts/post_payload.py`
(see `payloads/submission.sample.xml`). Published stories are stored as XML documents (see `payloads/article.sample.xml`). All XML is
parsed with DTDs and entities refused, so XXE and "billion laughs" attacks do not work.

## Data and scale
- **SQLite** in WAL mode: many concurrent readers (one read-only connection per thread) and one serialised writer. The store runs one
  process with many threads so its in-memory vector index stays consistent; the web and core tiers are stateless and can be replicated.
- **Encryption:** AES-256-GCM per record, separate keys per purpose derived from `STORE_KEY`, record identity bound in, key rotation via
  `STORE_KEY_PREVIOUS`. Article documents, headlines, vectors, emails and names are encrypted. Slugs, section, status, dates and word counts
  are plain so they can be indexed. This is field-level encryption, not whole-file encryption (SQLCipher).
- **Vectors:** 256-number hashed vectors, stored encrypted, decrypted once at start-up into one matrix; a similarity search is one matrix product.
- **Readers:** pages are cached for 30 s in memory and by browsers and CDNs, so a traffic spike costs about one render per page per worker.

Measured with `scripts/benchmark_store.py` (100,000 users, 5,000 articles, one CPU core in a test sandbox, not production hardware):

| Operation | One reader, median | 16 readers + live writer, median |
|---|---|---|
| Look up a user by email | 0.06 ms | 0.07 ms |
| Front page of 20 headlines | 2.1 ms | 18.7 ms |
| Read one article | 0.04 ms | 0.04 ms |
| Similar articles (vector search) | 2.7 ms | 55 ms |

Zero errors under mixed load. Treat these as a guide and rerun the script on your own hardware.

## Security and ethics by design
- Calls between tiers are signed (HMAC-SHA256 over method, path, body, time and a one-time nonce); stale, altered or replayed calls are refused.
- Three isolated networks; only the web tier is published; read-only containers, no capabilities, no new privileges (compose file).
- Staff: scrypt password hashes, lock-out after 5 failures, signed 8-hour sessions, roles enforced in the core tier, an audit log with no personal text.
- Browser protections: strict Content-Security-Policy (no scripts, no inline styles), CSRF tokens plus SameSite=Strict cookies, HSTS, no-store on staff pages, per-IP rate limits.
- **No tracking, no ads, no reader cookies.** The about page explains the automatic analysis. The political stream rates wording, not people, defaults to
  "centre" on weak evidence, and is labelled an estimate. Accounts can be erased (name, email and password destroyed).
- CI (`.github/workflows/ci.yml`): tests, secret scan, code and dependency scans, and image builds with a vulnerability scan and SBOM.

## Tests
`pip install pytest && pytest -q` runs 20 offline tests (encryption, signed calls, XML safety, roles, sign-in lockout, analytics, concurrency,
and the three tiers working together).

## Known limits
- Not tested here: the Fedora image builds, `compose.yaml`, and the Render Blueprint (no container runtime or Render account in my sandbox). Expect small fixes on first build.
- One store instance with one disk: it is the single writer. Read replicas (for example Litestream) and automated backups are not built; use Render disk snapshots and keep `STORE_KEY` safe.
- Vector search is exact and in memory: fine up to a few hundred thousand articles; larger needs an approximate index.
- Political stream, Dewey codes and the summary are automatic and English-oriented; editors cannot edit them in this version.
- Readers have no accounts. The 100,000-user figure is the capacity of the user table (tested), used for staff, members and future reader features.

## Reporter and Decision tabs

Reporters develop reports with git-style history (commit, branch, merge, tag, push) and submit them to the editors' Decision tab, where sources, legal affairs, label, theory and risk are checked before an article is published. See [docs/REPORTS.md](docs/REPORTS.md).
