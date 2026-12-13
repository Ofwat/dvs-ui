# Validation Service system architecture

## Purpose and status

This document defines the intended architecture for the Validation Service dashboard and its public submission flow. It is a target design and migration guide, not a claim that all production capabilities already exist.

The current application is a Plotly Dash prototype. It has per-browser sign-in sessions and a local-only, authenticated basic-validation page that runs four selectable DataPrepKit workbook checks: formula difference, structure difference, formula error and unexpected formula. The managed user journey also validates real uploaded workbooks against the template configured for the matched company; it uses the same `BasicValidationApplication` and DataPrepKit checks. Local mode stores submission configuration and uploaded templates in SQLite, then uses `LocalBasicValidationJobs`, an in-memory job registry and at most two isolated worker processes. It requires no cloud queue or Blob Storage. Hosted mode selects `AzureBasicValidationJobs`, which stores owner-scoped transient jobs and a SQL outbox in Azure SQL, uploads temporary workbooks to a private Blob container and sends versioned job references to Azure Storage Queue. The hosted worker in `services.validation_worker` claims jobs idempotently, runs DataPrepKit, persists the result for the active journey and deletes the source blobs on terminal paths. The hosted adapter is selected only outside local mode. The component preview and flow preview are design and interaction aids, not production services.

## Architectural principles

1. **Keep visual and application logic separate.** Pages compose shared GOV.UK components. Dash callbacks translate UI events to application commands and display returned state; they do not implement validation rules, persistence, authorization or workflow decisions.
2. **Keep the domain independent of Dash and infrastructure.** State transitions and business rules are ordinary Python that can be tested without starting a web server.
3. **Make ownership explicit.** Every flow, file, validation job, result and report has a trusted owner or tenant. The server authorizes every operation against that owner.
4. **Keep the web tier stateless between requests.** Do not store authoritative user or job state in module globals, browser stores or a web worker's local memory.
5. **Keep file retention short.** Parse bounded uploads in memory where practical. If asynchronous processing or a path-only validator requires temporary storage, use private per-upload storage and delete it after processing, with a short-TTL cleanup for crash leftovers.
6. **Use ports and adapters for replaceable services.** Repositories, identity, file storage, validation, job dispatch and report delivery are interfaces. Their adapters can change without changing page components or the state machine.
7. **Make observable work idempotent.** Repeated clicks, refreshes and retries must retrieve or resume the same job where appropriate instead of starting duplicate validation.
8. **Use GOV.UK Frontend through shared components.** Pages set content and compose components; spacing, focus, errors and markup remain centrally managed.
9. **Respect boundaries and communicate through stable contracts.** Layers and independently deployed services interact only through documented interfaces, typed commands/results, or versioned HTTP/queue schemas. Do not bypass an interface with direct database access, shared process state, hidden browser fields, ad hoc payloads or page-specific workarounds.
10. **Get approval for material pattern changes.** Before changing established architecture or API boundaries, authentication behavior, shared GOV.UK visuals/components or user-facing flow, describe the proposed change, its reason and impact, and obtain explicit user approval. Approval for one requested change covers only that change; compatible bug fixes and consistent application of an approved pattern can proceed without additional approval.

## System view

```mermaid
flowchart LR
    Browser[User browser]
    Dash[Dash presentation\nlayouts, pages, shared components]
    Adapter[Dash and Flask adapters\nroutes, callbacks, request identity]
    App[Application use cases\ncommands, queries, authorization]
    Domain[Domain\nflow state machines, policies, result model]
    SubmissionDB[(Azure SQL Database)]
    JobStore[(Transient validation job and result store)]
    FileStore[(Private 10 GB Azure Blob Storage)]
    Queue[Azure Storage Queue]
    Worker[Event-driven Azure Container Apps worker]
    Validator[DataPrepKit adapter]
    Templates[(Admin templates and YAML rules)]
    Identity[Microsoft Entra ID]

    Browser --> Dash --> Adapter --> App --> Domain
    Adapter --> Identity
    App --> SubmissionDB
    App --> JobStore
    App --> FileStore
    App --> Queue --> Worker
    Worker --> JobStore
    Worker --> FileStore
    Worker --> Templates
    Worker --> Validator
```

The diagram shows the production target. Run production validation asynchronously from the first release because workbooks can reach 100 MB and Pandas parsing can use substantially more memory than the upload size. Keep the application and validator interfaces independent of the queue and worker so the execution strategy can change without changing the UI or domain flow.

### Current repository mapping

| Current code | Intended responsibility | Current limitation |
| --- | --- | --- |
| `components/` | Shared GOV.UK presentation components | Several controls bridge Dash state and markup; keep state in the Dash control itself where possible. The shared paginator validates browser-provided state and bounds its row, column and page-size limits. |
| `pages/` | Compose components into route content | Includes the static `/flow-preview` screens. Live administrator management is composed by `admin_flow/views.py`; basic-validation callbacks are registered in `web/basic_validation.py`. |
| `application/audit_log.py`, `services/*audit_log*.py` | Typed audit activity API, retention and SQLite/Azure SQL adapters | Stores redacted interaction and diagnostic metadata for 30 days; workbook bytes and values are excluded. |
| `services/basic_validation.py` | Run selected DataPrepKit workbook checks through a typed application request/result API | Uses per-run temporary files because DataPrepKit accepts workbook paths. |
| `application/basic_validation_reports.py` | Export typed validation findings as an Excel workbook | Streams result rows into a write-only workbook to keep report generation memory bounded. |
| `public_flow/state_machine.py` | Pure public-flow domain state and transitions | Holds an opaque validation job ID and display-safe flow data; the authenticated owner is supplied to each use case from the identity/session adapter. |
| `public_flow/application.py` | Public-flow use cases and submission/template ports | The composition root supplies configured submission/template adapters backed by the local SQLite admin configuration repository. Sample adapters remain test fixtures only. Validation is delegated through `BasicValidationApplication`. |
| `public_flow/dash_adapter.py` | Dash callback and route adapter | Uses per-tab session state to resume navigation and polling after refresh; job lookup, cancellation and result access remain owner-scoped in the validation API. Local job results are process-local and not shared across web workers. |
| `web/basic_validation.py` | Basic-validation Dash adapter | Enforces local authenticated access and translates component events to typed application API calls. |
| `app.py` | Composition root, route rendering and legacy component/preview callbacks | Keep route policy and dependency wiring here; move new callback groups into explicit web modules. |
| `services/data_validation_api/`, `services/fabric_uploader_cli/` | Existing separate data-validation and platform integration tools | These are not the public local-XLSX upload backend. Keep SharePoint/Fabric integrations outside this flow unless a separate requirement brings them back. |

The active local public journey is an end-to-end file-check path: admins configure a real template and company in the SQLite-backed management flow; a user uploads a workbook; and DataPrepKit compares the uploaded workbook with that configured template through `BasicValidationApplication`. The sample submission/template repositories are test fixtures and are not wired into the application composition root. The offline `example_dqchecks.py` path is also separate from this managed journey. Hosted persistence, temporary Blob storage and queued worker infrastructure remain separate deployment concerns.

## Layer responsibilities

### Presentation: Dash pages and shared components

- `components/` owns GOV.UK-styled reusable controls and layout elements.
- `pages/` composes those components into screens and supplies labels, hints, content and component IDs.
- Pages contain no validation policy, file processing, direct database access or per-page CSS workarounds.
- Use Dash components with their normal `value`, `contents` and event properties. Do not mirror controls into hidden elements or copy their behavior through page-specific JavaScript.
- Shared GOV.UK radio and checkbox inputs publish selected values through the group `dcc.Store.data` contract documented in `internal-api-contracts.md`.
- The presentation receives a view model from the application layer and renders it. It must not treat a URL or browser state as proof that a user may access a resource.

### Web adapter: Dash callbacks and Flask routes

- Converts a click, form submission, upload or download request into a typed application command/query.
- Obtains the authenticated identity from trusted server request/session context.
- Calls the application layer and maps results/errors to page view models, route changes and accessible messages.
- Handles HTTP details such as upload streaming, content type, private download headers and CSRF controls where applicable.
- Keeps callback functions small. Validation, authorization, transitions and persistence do not live here.

### Application layer: use cases

Examples include `FindSubmission`, `GetSubmissionTemplate`, `UploadWorkbook`, `StartValidation`, `GetValidationStatus`, `GetValidationResult`, `DownloadReport`, `CreateSubmission`, `UpdateCompany`, and `RemoveCompany`.

- Coordinates domain transitions and calls ports for identity, repositories, storage, validation and jobs.
- Performs authorization at each use-case boundary, including background job execution and downloads.
- Owns transaction boundaries, idempotency keys, retry policy and result mapping.
- Returns explicit outcomes such as `SubmissionNotFound`, `SubmissionClosed`, `UploadRejected`, `ValidationRunning`, `ValidationPassed`, `ValidationNeedsChanges` and `ServiceFailure`.
- Does not import Dash components or depend on request-global UI objects.

### Domain layer: state machines and policies

- The public submission state machine defines legal transitions and guards.
- A separate administrator state machine covers submission creation, company configuration, template/rules updates, status changes and removal.
- Domain objects represent submissions, companies, template/rule versions, upload references, validation jobs and validation results.
- State transitions are deterministic and do not perform I/O. External effects are requested by application use cases after a valid transition.
- Validation outcomes are distinct from service errors. Only a completed validation may produce pass/fail findings.

### Infrastructure adapters

Adapters implement the application's ports. Use a repository interface for submission configuration and related metadata: companies, ownership/access grants, template and rules version references, transient validation job status, active result summaries and audit events. Remove per-user flow/job/result records when they are no longer needed to finish the active journey; retain no historical workbook or validation result. SQLite is suitable for local development and tests. For Azure Web Apps production, use Azure SQL Database General Purpose serverless behind the same interface, initially configured for 0.5 minimum and 2 maximum vCores, then adjust from observed load and cost. Serverless scales compute with demand and can auto-pause when inactive; this fits an intermittent internal service if its resume latency is acceptable ([Azure SQL serverless documentation](https://learn.microsoft.com/en-us/azure/azure-sql/database/serverless-tier-overview?view=azuresql)). Although App Service can provide durable `/home` storage, it can be shared by scaled instances and is not a safe location for a SQLite database. SQLite WAL requires same-host coordination and does not work over network filesystems ([Azure App Service storage](https://learn.microsoft.com/en-us/azure/app-service/configure-custom-container?pivots=container-linux&tabs=debian), [Azure storage mount guidance](https://learn.microsoft.com/en-us/azure/app-service/configure-connect-to-azure-storage), [SQLite WAL documentation](https://www.sqlite.org/wal.html)). Keep workbook bytes and validation reports out of the metadata database. Use memory for bounded synchronous validation where possible, or private short-lived Azure Blob Storage if work crosses process boundaries. The initial Blob Storage allocation is Basic with a 10 GB capacity limit; enforce the limit operationally and delete temporary uploads promptly so abandoned or concurrent jobs cannot exhaust it. Use Azure Storage Queue for small job-reference messages and an event-driven Azure Container Apps worker for background validation. Queue messages contain only opaque job/blob references, never workbook data; Azure Queue Storage messages are limited to 64 KB ([Azure Queue Storage](https://learn.microsoft.com/en-us/azure/storage/queues/storage-queues-introduction), [Azure Container Apps jobs](https://learn.microsoft.com/en-us/azure/container-apps/jobs)). Keep the domain and use cases independent of Azure SDKs.

## Boundary and API contracts

The focused internal interfaces and example payloads are defined in [internal-api-contracts.md](internal-api-contracts.md).

- Each layer owns its data and behavior. Pages call the web adapter; the web adapter calls application use cases; use cases depend on domain policies and declared ports; infrastructure adapters alone implement database, identity, file, queue and validator integrations. No layer reaches around its immediate contract to call another layer's internals.
- Keep internal APIs explicit and typed: define command/query inputs, result view models, stable error codes and port interfaces. Do not pass Dash components, Flask request objects, database rows, ORM entities or Azure SDK objects across application/domain boundaries.
- The web application and validation worker communicate through documented, versioned queue message schemas and durable job references. Include a schema version and idempotency key; messages carry identifiers/references only. Deployments must handle messages already queued under a supported schema version. Do not couple the worker to undocumented database table layouts or web-process globals.
- Keep storage access behind repository and file-storage ports. Only the owning adapter issues SQL or filesystem/object-store operations. Use migrations for schema changes and explicit compatibility rules for persisted records and queued messages.
- Treat any necessary contract change as an intentional change: update the contract documentation, compatibility handling and contract tests in the same change. Reject unknown message versions with a safe logged error rather than silently guessing or applying fallback behavior.
- Do not introduce one-off callback branches, hidden inputs, page-specific CSS, direct file/database access from pages, monkey patches or environment checks scattered through business logic. Put environment differences in explicit adapter/configuration wiring.

## Public user flow

The existing public flow state machine remains the behavior contract for the interactive journey. Its context should contain only durable identifiers and display-safe metadata, for example:

```text
flow_id
owner_id
submission_id
submission_version
upload_reference
validation_job_id
validation_status
result_reference
error_code
```

The browser may hold temporary form values needed for usability, but it must not be the authoritative store for identity, file contents or results. In the current prototype, `dcc.Store(storage_type="session")` carries display-safe flow state and an opaque validation job ID so the same tab can resume the active journey after route changes or a refresh. Basic validation stores only its job ID there. The owner is derived from the authenticated session on every callback; the job API checks that owner before returning status, accepting cancellation or returning results. No workbook bytes or validation result are stored in browser session storage. Production should persist the flow/job reference server-side and resume it only after the current owner is authorized.

## Administrator flow

Administration is a separate use case and state machine. It shares the domain models and repositories with the public flow, but has stricter role checks and an audit trail. The local implementation supports creation and management of submissions and companies, editing process/period/status, rules/template upload and download, and confirmed company or submission removal. The admin states, transition guards, outcomes and API handovers are defined in [admin-flow-state-machine.md](admin-flow-state-machine.md). Local SQLite is the current configuration adapter; replace it with Azure SQL and private Blob Storage before deployment.

For public submission lookup, the verified email from the authenticated identity is matched against each configured company's exact address or email/domain pattern. The service grants access only when exactly one company matches the submission ID; a missing or ambiguous match is reported as an invalid ID. The Graph organisation name remains display metadata and is not an authorization key. Administrators use the separate admin test route to select a company explicitly.

Each configuration change should create an immutable configuration version or audit event. Validation jobs should record the exact template and rules version used, so a later admin edit cannot silently change the meaning of a completed result. Only authorized administrators can download configuration artifacts or change them.

Assign administrator access automatically to authenticated users whose verified Microsoft Entra email address has the exact `ofwat.gov.uk` domain. Determine the role server-side from the trusted Entra identity, never from a browser-provided email or role value, and apply the administrator check at every admin use-case boundary. All other users receive the standard user role.

## Identity, tenancy and file access

- Initial authentication uses Microsoft Entra ID (Azure AD) through an identity adapter. Trust only verified server-side identity claims. Use the stable tenant and object identifiers (`tid` and `oid`) as the identity key; treat the `name` claim as display text, not an authorization key ([Microsoft ID token claims](https://learn.microsoft.com/en-us/entra/identity-platform/id-token-claims-reference)).
- In local development only, present a choice to sign in with Microsoft Entra or continue with a clearly identified local developer admin account. The local account is enabled by default only in local mode, can be disabled by configuration, and must fail closed in Azure Web Apps. Never implement it as a URL parameter or a browser-controlled role switch.
- Obtain the user's company name from Microsoft Graph after authentication. Treat it as display metadata, not an access-control boundary; handle a missing or changed value ([Microsoft Graph user resource](https://learn.microsoft.com/en-us/graph/api/resources/user?view=graph-rest-1.0)).
- Keep user identity in each browser's independent signed Flask session; never cache a current user or user token in a process global. Do not store access or refresh tokens in the session. Expire the session one hour after sign-in without extending that limit on each request, and use HttpOnly cookies with Secure enabled outside local development.
- Sign out of the Validation Service by clearing its application session. Leave the Microsoft Entra browser session active so a later sign-in can use single sign-on. Require a new Entra authentication only when Entra itself or its session policy requires it.
- Allow at most one active validation per logged-in user in the initial release. Starting a new validation for that user replaces their active job: cancel and clean up the old job before accepting the new one, and retain its terminal cancellation status so an existing tab can recover. Serialize replacement per owner and fail safely if the old local worker cannot be stopped. Give each validation an owner-bound context; scope every lookup, action, result and temporary object to its authenticated owner. Represent validations with independent IDs and avoid a data model that prevents allowing multiple active validations per user in a later release.
- Derive the file/flow `owner_id` from the verified server-side identity. A tenant or company ID is an additional boundary, not permission for every user in that tenant to read another user's files. Allow sharing only through an explicit domain policy. Never accept owner or role/tenant claims from browser fields, URL parameters or file metadata.
- The initial production journey is authenticated; do not create anonymous upload flows unless separately approved.
- Check owner/tenant access on every lookup, list, upload, validation, retry, result, report, template download and delete.
- An unguessable resource ID is defense in depth, not authorization. Do not reveal whether another user's resource exists.
- Test cross-user denial for changed IDs and direct endpoint requests, including calls to workers and report downloads.

## Upload, validation and result lifecycle

1. Enforce a 100 MB maximum on the actual uploaded workbook, plus a request-body limit that accounts for transport encoding and overhead, before decoding or parsing. Reject unexpected extensions and verify file contents, not just the browser-provided name. Dash `dcc.Upload` uses base64-encoded content, so its request can be materially larger than the source workbook; verify App Service/proxy limits or use a streaming upload endpoint for this limit.
2. Bind the accepted upload to an authorized flow and owner. Do not store file bytes in local storage, session storage, URLs, logs, error text or analytics.
3. Prefer in-memory streams for synchronous validation. The 100 MB file limit does not imply a 100 MB memory requirement: XLSX parsing can expand substantially in memory.
   To bound workbook and finding growth, the current validator rejects a workbook with more than 1,000,000 populated cells and configures DataPrepKit's scan limit to 1,000,000 cells. The populated-cell scan runs in the isolated worker, after the browser has received its initial “Checking your Excel workbooks” progress state; the worker then reports “Running validation checks” before DataPrepKit starts. Workbooks up to 350,000 populated cells use DataPrepKit's in-memory mode because its read-only formula comparison repeatedly reopens worksheets for coordinate lookups. The 331,403-cell AFW workbook and 330,010-cell reference completed all four checks in 20 seconds at a measured peak of about 647 MB in one validation process; its read-only run remained active after eight minutes. A separate 400,000-cell formula-difference stress case peaked at about 1.45 GB in one validation process; a 100,000-cell case peaked at about 459 MB; two simultaneous 100,000-cell formula-difference jobs peaked at about 951 MB combined; and two simultaneous default four-check jobs peaked at about 1.21 GB combined, returning roughly 200,000 events each. The large result workbook export completed at about 4 MB. The worker scans XML package parts in bounded chunks and rejects DTD/entity declarations before invoking workbook parsers. The 350,000-cell in-memory threshold is a measured performance bound, not a guarantee of safe memory use for every workbook; larger workbooks use read-only mode. Raise either limit only after measuring peak memory with representative concurrent workbooks.
4. Pandas validation may use multiprocessing, but run it through a bounded worker pool or a strictly capped per-job process adapter with concurrency limits based on measured CPU and peak memory. Do not start an unbounded process per request. For background work or path-only tooling, write to a private, unpredictable per-job Blob object/path with restrictive permissions and encryption. Store only a reference in the job record. Do not use a shared temp filename or a public/listable container.
5. Have the worker re-authorize the job owner and load the recorded immutable template/rules version. The worker must not trust a user-supplied file path.
6. Keep only the job state and validation result needed to complete the active user journey. Use idempotency keys to prevent duplicate processing of the same queued job.
7. Delete the submitted workbook immediately when validation completes. If validation encounters a service error, delete the workbook and temporary copies, record the error, and ask the user to upload the file again; do not retry using the deleted upload. Delete temporary copies in a `finally` cleanup path on success, validation failure, service error, cancellation and timeout. Add short-TTL cleanup for crash leftovers. Record cleanup outcome without recording file contents.
8. Make the result available to the user for the active journey, then remove it when no longer needed to show the outcome or provide an on-demand OpenDocument Spreadsheet report (`.ods`). The report includes a summary sheet and a sheet for each check that ran. Do not retain workbook contents or validation results as a historical submission record. Generate reports from the active result on demand; if temporarily materialized, delete them promptly and enforce owner checks and private cache headers.

The configured template and YAML rules are administrative artifacts, not user uploads. Store them separately, version them, control access, and retain them according to the service's configuration and audit policy.

## Concurrency, reliability and deployment

- Run the Dash/Flask web tier as stateless processes on Azure Web Apps, behind the platform ingress. Use a production WSGI server; do not use Dash's development server in production.
- Keep session signing secrets, database credentials and identity-provider secrets in the platform's secret manager. Do not bake them into the image or source.
- Keep mutable hosted state outside process globals and the container's writable layer. `AzureBasicValidationJobs` uses Azure SQL as the authoritative job store and transactional outbox; a worker retries outbox delivery and queue messages are idempotent. It uses private Basic Azure Blob Storage, capped at 10 GB, for temporary files that cross processes. Set an Azure Blob lifecycle policy for abandoned uploads and monitor capacity. The hosted adapter uses managed identity for Blob, Queue and Azure SQL access. SQL uses the official Microsoft `mssql-python` driver through SQLAlchemy 2.1 (`DVS_AZURE_SQL_DATABASE_URL`).
- Send long-running validations to Azure Storage Queue and process each message in a worker container running `python -m services.validation_worker`. Start with a maximum of two active validation jobs service-wide, one workbook per worker execution, and bound worker replicas to two; queue additional jobs. The database enforces owner and service-wide active-job limits across web instances. Do not add nested/unbounded multiprocessing. Increase the active-job cap only after measuring peak memory and CPU with representative 100 MB workbooks. If a worker reports a service error, delete its upload, persist a safe error status, and let the user restart by re-uploading. Provide progress by polling the transient job status.
- Persist activity through `AuditLogApplication` and its SQLite (local) or Azure SQL (hosted) repository. Record page views, clicks, control changes, sign-in/out, admin changes and validation lifecycle events with UTC timestamps, trusted actor identity, opaque session and correlation IDs, route, control, browser user-agent, uploaded filename/size/SHA-256, selected checks and per-check error counts. Limit event names, fields, sizes and check categories at the API boundary. The browser sends control identifiers and file metadata only; it never sends field values. The server calculates file hashes in bounded chunks. Do not store workbook bytes, cell values, report contents, secrets or query strings. Apply 30-day deletion during writes and log queries. The audit-log page is restricted to administrators, defaults to the last 7 days, supports 24-hour, 7-day and 30-day presets, and displays 20 events per page (maximum query size 50). Its Parquet export uses the selected period, removes its temporary file after download, and sweeps exports left by an interrupted process after one hour on the next startup. Operational logs must also exclude sensitive file contents and secrets.
- Provide readiness/liveness checks, structured logs with correlation IDs, queue/job metrics and error monitoring.
- Build one immutable container image and configure it per environment. Run schema migrations as a controlled deployment step; scale web and worker services independently.

## Local development and runtime parity

Running locally with both Conda and Docker is a required supported workflow, not a separate demo implementation. Both modes must use the same application, state machine, DataPrepKit commit, validation adapter and worker behavior as production. Configuration selects only the infrastructure adapters and credentials.

- **Local authentication:** show the developer the choice between a local admin account and Microsoft Entra sign-in. The local account is a development-only identity and must be visibly distinguished from an authenticated account. Microsoft sign-in uses a public-client authorization-code redirect in the current browser and reads name, email, tenant and user ID from the identity token. It does not call Graph, request Graph consent, use a client secret or launch the operating system browser. The default uses the existing Microsoft public client and its `http://localhost` loopback callback pattern; optional tenant and client IDs can select another registration. Company name is not available in this local flow. This path is for one local developer's integration testing, while the local account is recommended for routine development. Concurrent-user authentication uses the session-bound Entra web application flow in deployment.
- **Conda:** provide a checked-in environment definition with the supported Python version and pinned dependencies. Developers can start the Dash web process and validation worker as separate local processes using that environment. Use local SQLite for metadata and a configured temporary directory on the local machine for workbook files. Use Azurite or a local queue adapter for job messages; the ordinary local flow must not require cloud Blob Storage or a cloud subscription.
- **Docker:** build the same immutable application image used for deployment, with selectable `web` and hosted `worker` process commands. The checked-in Compose default runs the web app in `APP_ENV=local`, using `LocalBasicValidationJobs`; it starts without Azure credentials or cloud Blob/Queue/SQL services. A local container can therefore be used when Azure Blob Storage is unavailable. Never make local startup depend on the hosted storage configuration.
- Local workbook files must use unique per-job paths, be inaccessible to other local users where the OS supports it, and be deleted immediately after validation or service error. A cleanup task removes crash leftovers after a short TTL. Docker volumes used for uploads are temporary scratch space, not a durable archive.
- Both modes use the same environment-variable configuration contract and health checks. Secrets stay outside the image and source. Any development identity bypass must be explicitly enabled and must not be available in deployed environments.
- Keep local adapters behaviorally aligned: tests and smoke checks should cover both login choices, owner isolation, local file upload to queue to worker to result, service-error re-upload, and deletion of uploaded data. The production-only Azure SQL adapter must have repository integration tests against Azure SQL-compatible behavior; local SQLite is a development convenience, not proof of production database compatibility.
- Include documented commands for creating the Conda environment, starting local dependencies and web/worker processes, building the Docker image, and running the Compose stack. Both launch paths must be included in CI smoke checks.

## Testing strategy

- **Domain unit tests:** state transitions, guards, reset behavior, closed submissions and distinction between workbook findings and service failures.
- **Application tests:** use fake ports to test use cases, error mapping, idempotency and role checks without Dash or external services.
- **Component tests:** verify shared components render correct GOV.UK semantics and accessible error/focus relationships; verify pages compose components without custom visual logic.
- **Adapter tests:** verify callback input/output wiring, upload validation, identity extraction, response cache headers and authorized downloads.
- **Contract tests:** verify command/result and error schemas, queue message versions, compatibility with messages already in flight, and that adapters conform to their declared ports.
- **Repository/worker integration tests:** verify concurrent users remain isolated, job retries do not duplicate validation, and temporary objects are deleted on every terminal path.
- **Security and audit tests:** user A cannot read, validate, retry, list, download or delete user B's upload, result, report, template or job—even when given its ID. Also test application-session logout without ending the Entra browser session, one-hour session expiry, activity event generation, and that local auth bypass cannot be enabled in deployed environments or used from browser-controlled input. Verify logs never include workbook content or secrets.
- **Recovery tests:** service errors produce a clear message and a re-upload path, preserve safe diagnostic logs and do not retain uploaded data after terminal cleanup.
- **Browser tests:** exercise complete public success/failure journeys, editable inputs, file selection, accessible error recovery and refresh/resume behavior.
- **Local runtime smoke tests:** start the web app and worker using Conda and Docker, check health endpoints, and exercise upload, queue, validation, result, service-error/re-upload, and cleanup against local adapters.
- **Container smoke tests:** start the built image, check health endpoints, and exercise a validation request without production credentials.

## Suggested project boundaries

```text
components/                 Shared GOV.UK visual components
pages/                      Dash page composition only
web/                        Dash/Flask routes, callbacks and request adapters
application/                Use cases, commands, queries and ports
domain/                      Models, policies and state machines
adapters/
  identity/                  Approved identity provider adapter
  persistence/               Submission, company, job and result repositories
  file_storage/              In-memory and private temporary/object storage
  validation/                DataPrepKit adapter
  jobs/                      Queue and worker adapters
tests/
  unit/                      Domain and use-case tests
  integration/               Adapter, storage, worker and isolation tests
  browser/                   User journey tests
```

Treat this as a target boundary map. Move code only when the corresponding adapter or use case is being implemented; avoid a large restructuring without working behavior and tests.

## Decisions required before production

1. Benchmark the Azure SQL General Purpose serverless sizing and maximum of two active validation jobs against Azure cost and memory use before production rollout; tune these limits from representative 100 MB workbook tests.
2. Use the already selected DataPrepKit commit pin in the validation adapter and deployment requirements.

Keep local SQLite and local worker adapters restricted to development. Before production use, complete and verify the hosted configuration repository, isolation, cleanup, identity and deployment checks; do not describe the application as production-ready or multi-user secure until those checks pass.
