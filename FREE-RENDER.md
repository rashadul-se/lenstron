# Deploy dFoT on Render's FREE plan (one Web Service)

The free plan has no private services and no disks, so this variant runs store, core and web inside ONE container
(the root `Dockerfile` with its default `ROLE=all`, started by `docker/start.sh`). Store and core listen on 127.0.0.1 only; just web is public.

## Create it (manual, no Blueprint)
1. Push this folder to GitHub (contents at the repo root).
2. Render dashboard: **New + > Web Service** > Git repository > pick the repo.
3. Name `dfot`, Language **Docker**, Instance Type **Free**.
4. Advanced: leave **Dockerfile Path** at `./Dockerfile` and **Docker Build Context Directory** at `.` (the defaults), set
   **Health Check Path** `/healthz`, **Auto-Deploy** No, Docker Command blank.
5. Environment variables:

| Key | Value |
|---|---|
| `APP_SECRET` | 32+ random characters (`python -c "import secrets; print(secrets.token_urlsafe(48))"`). The four internal secrets are derived from it |
| `BOOTSTRAP_ADMIN_EMAIL` | your admin email |
| `BOOTSTRAP_ADMIN_PASSWORD` | a strong password |
| `NEWSROOM_TZ` | `Asia/Dhaka` (optional) |
| `SITE_NAME` | `Daily Flaws of Tomorrow` (optional) |

6. For persistent data, also add the `BACKUP_S3_*` variables from the next section.
7. **Create Web Service**. Open `https://<name>.onrender.com/staff` and sign in.

Keep `BOOTSTRAP_ADMIN_*` set on the free plan; they are harmless once the admin exists.

## Persistent data on the free plan (bucket backup)
Free instances lose their disk on every restart, redeploy and wake-up. `docker/persist.py` fixes this: it restores the
database from an S3-compatible bucket before the app starts, uploads a consistent snapshot about every minute when
something changed, and uploads a last copy when Render stops the service.

1. Create a bucket at any S3-compatible provider with a free tier (for example Cloudflare R2 or Backblaze B2; check their
   current free limits and whether they ask for a payment method). Make it **private**.
2. Create an access key limited to that bucket (read and write).
3. Add these variables in Render:

| Key | Value |
|---|---|
| `BACKUP_S3_BUCKET` | the bucket name |
| `BACKUP_S3_ENDPOINT` | the provider's S3 endpoint URL (R2: `https://<account-id>.r2.cloudflarestorage.com`; B2: `https://s3.<region>.backblazeb2.com`) |
| `BACKUP_S3_KEY_ID` | access key ID |
| `BACKUP_S3_SECRET` | secret access key |
| `BACKUP_S3_REGION` | `auto` for R2; the real region (for example `us-west-004`) for B2 |
| `BACKUP_INTERVAL` | seconds between checks, default `60` (optional) |

4. Deploy. The logs show `no backup yet; starting with an empty database` the first time and `restored the database from
   dfot.sqlite3` on later starts.

Rules:
- **Never change `APP_SECRET`.** It derives `STORE_KEY`; a backup cannot be read with a different key.
- A crash loses at most the last interval; a normal stop or redeploy loses nothing.
- If a backup exists but cannot be read, the service refuses to start rather than begin empty and overwrite it.
- The bucket holds the database's encrypted fields (stories, names, emails); slugs, sections and dates are not encrypted.

## Free-plan limits you must know
- **Without the bucket backup, data is not kept.** The free filesystem is wiped on every redeploy, restart and wake-up.
- **Sleeps after 15 minutes without traffic**; the first request then takes about a minute. A free uptime pinger on `/healthz`
  keeps it awake. One always-on free service fits the 750 free hours a month.
- 512 MB RAM: the three tiers run one worker each with small thread pools.
- Single writer: do not run more than one instance of this service.
- Alternative: a paid Starter instance plus a disk mounted at `/app/data` instead of the bucket.
