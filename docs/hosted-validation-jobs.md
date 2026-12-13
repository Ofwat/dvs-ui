# Hosted validation jobs

## Runtime selection

`APP_ENV=local` selects `LocalBasicValidationJobs`. Local Conda and the default Docker Compose stack do not read the hosted SQL, queue or Blob settings and do not import the hosted Azure SDK clients. Local jobs use isolated per-job temporary directories, are limited to two outstanding jobs, and have a 30-minute worker deadline. A background reaper enforces deadlines and the ten-minute result retention even after the user closes the page. A timed-out worker is terminated before its files and capacity are released. The local adapter retries process termination safely, removes scratch folders on completion, cancellation, timeout and graceful application shutdown, and sweeps dead-owner or aged unowned folders on startup. A hard process or machine failure can leave scratch data until the next launch; the next startup removes it. The in-memory registry means a local app restart ends active jobs; users must upload again.

Any non-local `APP_ENV` selects `AzureBasicValidationJobs` and fails startup if its hosted settings are missing. This prevents a hosted web instance from silently accepting process-local jobs that another instance cannot see.

## Hosted settings and access

Set these values in the Azure Web App and worker container configuration. Keep the SQL URL in the platform secret store; do not put credentials in the image or source.

| Setting | Value |
| --- | --- |
| `APP_ENV` | `production` |
| `DVS_AZURE_SQL_DATABASE_URL` | SQLAlchemy URL using Microsoft's `mssql-python` driver, for example `mssql+mssqlpython://@SERVER.database.windows.net/DATABASE?authentication=ActiveDirectoryMSI&encrypt=yes` |
| `DVS_BLOB_ACCOUNT_URL` | Blob service endpoint, for example `https://ACCOUNT.blob.core.windows.net` |
| `DVS_VALIDATION_QUEUE_URL` | Queue endpoint, for example `https://ACCOUNT.queue.core.windows.net/validation-jobs` |
| `DVS_VALIDATION_BLOB_CONTAINER` | Private container for temporary validation workbooks; defaults to `validation-temporary` |

Assign the web and worker managed identities the least-privilege Blob data and Queue data roles needed to read, write and delete in the dedicated validation container and queue. Keep public Blob access disabled. Create a database user for each identity with permissions limited to the job and outbox tables. Configure the storage account capacity alert for the agreed 10 GB limit and a lifecycle rule that removes abandoned validation blobs after one day; normal success, failure and cancellation paths delete them sooner. Expiry cleanup retains SQL blob references until deletion succeeds, so later sweeps can retry transient Blob failures. The lifecycle rule is the final backstop if the service remains unable to delete an object. The migration step must run with an identity authorized to create these tables and indexes.

## Worker deployment

Build one image from the repository. Run the web process with the image's default command. Run a separate always-on worker container from the same image with command `python -m services.validation_worker`. Configure one minimum and two maximum worker replicas. Each worker processes one job at a time; the SQL reservation limits service-wide active jobs to two, regardless of web or worker replica count. Do not scale the worker above two until the service-wide cap and per-workbook memory limits are deliberately revised.

Queue messages do not expire. The worker renews the Azure Queue visibility lease and the SQL running lease while a validation is active. A restarted worker can receive the message again after lease expiry. SQL conditional claims make duplicate messages safe. An SQL outbox row is committed with each queued job; web submission attempts immediate dispatch, and the worker retries any outbox rows left behind by an interrupted web process. Transient failures are retried up to five deliveries, then become a safe service error that asks the user to upload again.

Apply the idempotent SQL schema as a controlled deployment step before switching web and worker traffic: `python -m services.azure_basic_validation_jobs --migrate`. At runtime, the web and worker identities only verify and use the existing schema. Configure SQL backups and alert on connection failures, active job count, outbox age, queue age, worker retries and Blob capacity.

## Local runs

Conda local run: activate the existing `dvs-ui` environment and start `python app.py` with `APP_ENV=local`.

Docker local run: `docker compose up --build`; open `http://localhost:8050`. The Compose file sets local mode. It does not need a Blob endpoint, Azure credentials, Azure SQL or a cloud queue. Docker must be installed to build or run this image.

Hosted dependencies are in `requirements-hosted.txt`; they are separate from the existing local/desktop dependency list. The current machine does not have Docker installed, so the Compose image cannot be built here.
