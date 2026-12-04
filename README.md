# BizSuite

BizSuite is a Django business management portal for multiple companies. Platform administrators approve, suspend, and reactivate companies. Company workspaces include clients, vendors, enquiries, quotations, purchase orders, invoices, payments, reports, settings, team management, and audit history.

The portal uses PostgreSQL and stores committed schema migrations alongside each Django app.

## Windows setup in VS Code

Install and start Docker Desktop using Linux containers. The Docker Desktop CLI needs Docker Compose v2. Install Python 3.12 if you intend to use the native environment or the PowerShell recovery wrappers. Open the extracted `BizSuite` directory in VS Code and run the following in a PowerShell terminal.

### Create local configuration

```powershell
Set-Location 'C:\Projects\BizSuite'
docker compose version

function New-BizSuiteLocalSecret {
    $Bytes = New-Object byte[] 48
    $Random = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $Random.GetBytes($Bytes)
        -join ($Bytes | ForEach-Object { $_.ToString('x2') })
    } finally {
        $Random.Dispose()
    }
}

if (-not (Test-Path .env.local)) {
    @(
        "SECRET_KEY=$(New-BizSuiteLocalSecret)"
        "DB_PASSWORD=$(New-BizSuiteLocalSecret)"
        'DB_NAME=bizsuite_local'
        'DB_USER=bizsuite_local'
    ) | Set-Content -Encoding ascii .env.local
}
```

Keep the generated file local. Retain its database password while you retain the corresponding PostgreSQL volume. The local Compose file fixes the database, Redis, and SMTP destinations to its own service names. Only the portal and captured-mail UI are published, both on loopback.

### Install, migrate, start, and test

```powershell
docker compose --env-file .env.local -f compose.local.yml build
docker compose --env-file .env.local -f compose.local.yml up -d --wait db cache mail
docker compose --env-file .env.local -f compose.local.yml run --rm --no-deps web python manage.py migrate --noinput
docker compose --env-file .env.local -f compose.local.yml run --rm --no-deps web python manage.py createsuperuser
docker compose --env-file .env.local -f compose.local.yml up -d web

docker compose --env-file .env.local -f compose.local.yml exec web python manage.py check
docker compose --env-file .env.local -f compose.local.yml exec web python manage.py makemigrations --check --dry-run
docker compose --env-file .env.local -f compose.local.yml run --rm --no-deps -e BIZSUITE_MEDIA_ROOT=/tmp/bizsuite-test-media -e REDIS_URL=redis://cache:6379/13 web python manage.py test --verbosity 2
```

Open the portal at <http://127.0.0.1:18000/>. With the platform account, create a pending company and approve it. Open Mailpit at <http://127.0.0.1:18025/> to complete the company administrator's password setup. Sign in as that user, select the company, and use Team Management to add other workspace users. Company administrators can switch between their active memberships. The limited platform Django administration is at <http://127.0.0.1:18000/django-admin/>.

The test runner uses a separate PostgreSQL test database and the command uses isolated media and Redis. The local database user has test database creation privileges. Concurrent suites should use separate Compose project/database names and Redis databases. To stop the local services while retaining the data, run the following.

```powershell
docker compose --env-file .env.local -f compose.local.yml stop
```

### Optional native Python diagnostics

For direct Django diagnostics in VS Code, use `py -3.12 -m venv .venv` and `.\.venv\Scripts\python.exe -m pip install -r requirements.lock`. Point `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, and `DB_PASSWORD` at a dedicated native local PostgreSQL instance, and configure a local Redis and SMTP endpoint. For a browser run, set `DEBUG=True` and a local `SECRET_KEY`, then execute `manage.py migrate`, `manage.py collectstatic --noinput`, and `manage.py runserver 127.0.0.1:8000` with that interpreter. The standard Compose path above includes all three services and isolates them from host defaults.

## Business behavior

- Existing invoice links remain in the database. New quotation links come from converting an accepted quotation. An issued quotation can be accepted through its validity date. Already accepted quotations remain convertible.
- Repeating the same payment form submission and payload returns the original payment. Separate payments can share a reference. Use the issued invoice's payment history to reconcile distinct submissions against the settlement record.
- Email history distinguishes pending, submitted, failed, and delivery unconfirmed. Submitted means the provider accepted the request. If delivery is pending or unconfirmed, check the provider before intentionally opening a new email form and submitting again. The same form submission cannot send twice.
- Suspension blocks the tenant workspace on subsequent requests. Reactivation restores eligibility for active memberships. A tenant user's disabled global account stays disabled across reactivation.
- Finalized PDFs are retained as issued. Use the authenticated document action to download them. Run `python manage.py check_document_storage` for a read-only count of missing or unreferenced PDFs.

## Backup and recovery rehearsal

For the bundled database, schedule a write-free window. Stop the web and proxy services and ensure any other writers are stopped. The recovery script refuses to run while those services are started. It writes PostgreSQL and media archives with a SHA-256 manifest. Keep verified backups outside the application host with restricted access.

```powershell
$env:COMPOSE_FILE = 'compose.local.yml'
$env:COMPOSE_ENV_FILES = '.env.local'
docker compose stop web
.\scripts\backup_postgres.ps1 -BackupDirectory 'C:\BizSuiteBackups'
docker compose up -d web
```

Rehearse restores in a **fresh Compose project** with its own blank PostgreSQL database and blank media volume. Build the web image, start its database only, and invoke `.\scripts\restore_postgres.ps1 -DatabaseBackup <database.dump> -MediaBackup <media.tar.gz>` from that project's environment. Type the specified fresh database name when prompted. The script refuses populated targets and uses a single transaction for the database import. If the media stage fails after the import, use a new empty rehearsal target for the next attempt. Verify migrations, representative financial records and `check_document_storage` before reopening access. The Bash wrappers use the same implementation.

## Final private PostgreSQL integration

Use a separate production configuration and approval. Start with a staging restore or synthetic legacy-shaped PostgreSQL dataset and compare applied migration history, tenant relationships, case-normalized user emails, invoice/payment totals, and PDF references. A case-insensitive identity conflict needs explicit resolution before applying the account uniqueness migration. Take a coordinated backup of the private database and document storage, schedule a maintenance window, and define the pre-cutover restore point and who can authorize rollback.

### Workspace document senders

Company admins can open **Company settings → Outgoing document email** and use the portal sender, a Gmail account connected through Google, or a verified custom domain through Resend. Workspace senders apply to quotation, invoice, and purchase order emails. Password resets and invitations use the portal email configuration.

Apply the companies migration before enabling workspace senders. Store a dedicated Fernet key as DOCUMENT_EMAIL_ENCRYPTION_KEY. Existing sender credentials need to be reconnected if that key is lost or replaced.

To enable Gmail, configure a Google OAuth web application with the Gmail API and the gmail.send permission. Set GOOGLE_MAIL_CLIENT_ID, GOOGLE_MAIL_CLIENT_SECRET, and GOOGLE_MAIL_REDIRECT_URI. Register the exact HTTPS callback URL ending in /companies/settings/document-email/gmail/callback/. Configure the consent screen, audience, and any required verification for the accounts the app will serve. Company admins authorize their mailbox directly with Google.

For a custom domain, verify the sending domain in Resend, create a sending-only API key for that domain, then enter the key and From address on the workspace's email settings page.

### Deployment configuration

Configure production secrets exclusively in the approved secret store or deployment environment. Set `DEBUG=False`, the exact host and CSRF origins, and the trusted HTTPS proxy configuration. Set `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, and `DB_PASSWORD` for the approved database. For remote PostgreSQL, set `DB_SSLMODE=verify-full` and provide the trusted CA via `DB_SSLROOTCERT` or the PostgreSQL client's trusted default. Mount the CA read-only when using containers. Restrict direct access to the application server, configure shared Redis, and use an approved SMTP or Microsoft Graph mailbox. For Graph, set `EMAIL_BACKEND=config.email_backend.GraphEmailBackend`, the Graph tenant/client/secret/sender variables, and a `DEFAULT_FROM_EMAIL` matching the approved sender. Grant only the required mailbox access.

Once authorized, confirm the configured database identity and backup before applying changes. Run `manage.py check --deploy`, inspect `showmigrations` and `migrate --plan`, then run `migrate --noinput` during the maintenance window. Verify sign-in, workspace selection, document downloads, payments, reporting, email submission, and media reconciliation. Reopen access after validation. With an external database, use its approved backup/restore procedure and coordinate that snapshot with the same document media. The bundled recovery scripts target the Compose database service.

## Release packaging

Run `py -3.12 scripts/package_source.py C:\Builds\BizSuite-source.zip` to produce a new source archive. Packaging excludes local environment files, virtual environments, generated media, database dumps, and application caches. The archive command refuses to overwrite an existing file.

## TechNext ERP release

Platform accounts open **Platform overview**. Use **Companies** for approval,
suspension, company contact details and membership review. Open **Company
workspace**, choose an active company, and sign in with an account that belongs
to it. Platform-only accounts continue to use the separate administration area.

Company users land on their dashboard once an authorized workspace is selected.
Use **Search records** to find records in that workspace, **Documents** to reach
all document registers, and **Switch workspace** to choose another authorized
company. Staff retain their existing record visibility and action limits.

## Upgrade an existing local installation

Stop the web service and complete a coordinated database and media backup using
the recovery instructions above. Stage the new source beside the existing
installation and retain the current `.env.local`, data volumes, and previous
source or image. Update the source, then run the following from the existing project.

```powershell
docker compose --env-file .env.local -f compose.local.yml stop web
docker compose --env-file .env.local -f compose.local.yml build web
docker compose --env-file .env.local -f compose.local.yml up -d --wait db cache mail
docker compose --env-file .env.local -f compose.local.yml run --rm --no-deps web python manage.py migrate --plan
docker compose --env-file .env.local -f compose.local.yml run --rm --no-deps web python manage.py migrate --noinput
docker compose --env-file .env.local -f compose.local.yml run --rm --no-deps web python manage.py migrate --check
docker compose --env-file .env.local -f compose.local.yml up -d web
```

Continue only after each command succeeds. Inventory migration
`0006_expand_product_types` enables Spare part, Consumable and Tool or equipment.
If those types cannot be saved after an upgrade, confirm the web service and
migration command use the same PostgreSQL database. Check
`python manage.py showmigrations inventory` and correct the database target
before running migrations. Keep the previous source and coordinated backup
available for rollback.

## Render release verification

Verify in staging using the same build, database engine and storage layout as
production. Apply and verify migrations before directing traffic to the new
build. With Render pre-deploy support, use
`python manage.py migrate --noinput && python manage.py migrate --check`
as the pre-deploy command. Otherwise, use an authorized release operation
against the same database before cutover. Set the health-check path to
`/health/ready/`. It returns 200 when PostgreSQL has the required inventory
migration and the configured Redis cache responds. It returns 503 when a
required dependency is unavailable.

Confirm the deployed commit, check readiness, and smoke-test workspace access,
first-product setup, stock posting, a commercial document and the associated
report. Use a staging mailbox for the optional live Graph diagnostic
`python manage.py check_graph_email --recipient qa@example.test`.
The command submits one message to the mailbox you specify.
