# Internal API contracts

These are module-to-module contracts inside the Validation Service. They are not a proposal for public REST endpoints. The Dash app calls application use cases directly; the validation worker receives a versioned queue message because it runs asynchronously.

## Boundary map

```text
Dash page and shared components
        │ view model + user interaction
        ▼
Web adapter (Dash callbacks / Flask routes)
        │ typed command or query + authenticated actor
        ▼
Application use cases
        ├── authorization policy
        ├── pure flow state machine
        ├── repository and file-storage ports
        ├── validation-job queue port
        └── audit/activity port
                  │ versioned job reference
                  ▼
             Validation worker
                  │ versioned input + outcome
                  ▼
             Validator port (DataPrepKit adapter)
```

Each arrow is an explicit interface. A caller must not reach around it to use another layer's internals.

## Contracts

### 1. Visual layer

Pages compose shared components from a page view model. Components accept display values, labels, states and event properties, then render Dash elements. They do not authenticate users, call use cases, read files, access repositories, make workflow decisions or validate workbooks.

```python
build_page(view: PageViewModel) -> dash_component
```

The web adapter owns callbacks. It maps Dash input values to typed application commands and maps application results to a view model and navigation outcome. No hidden browser values or page-specific callback shortcuts act as internal APIs.

Shared radio and checkbox groups render one visible GOV.UK input group and expose one in-memory `dcc.Store` using the group ID: `data` contains the selected value for a radio group and a list of selected values for a checkbox group. The shared choice event adapter updates this store; pages read `data` and do not mirror the controls into hidden `RadioItems` or `Checklist` components.

### 2. Application use cases

The application layer is the only entry point for user and admin actions. Every call receives an explicit authenticated `Actor` and returns a typed result or stable error code.

Public flow:

```text
find_submission(actor, submission_id) -> SubmissionSummary
get_submission_template(actor, submission_id) -> AuthorizedFileDownload
submit_workbook(actor, submission_id, upload) -> ValidationJobSummary
get_validation_status(actor, job_id) -> ValidationJobSummary
get_validation_result(actor, job_id) -> ValidationResult
```

`submit_workbook` checks access, enforces the 100 MB limit and one-active-validation-per-user rule, creates the job, stores the upload temporarily and queues validation. If it returns a service error, the upload is deleted and the user must upload again. The application layer coordinates those steps; the Dash callback does not.

Admin operations use their own state machine and application API, separate from the public submission flow. The implemented local commands and transition guard are defined in `admin_flow/application.py`, `admin_flow/state_machine.py` and the SQLite adapter; the intended production storage handovers are defined in [admin-flow-state-machine.md](admin-flow-state-machine.md). Commands use explicit admin authorization, for example:

```text
create_submission(actor, submission_config) -> SubmissionSummary
update_submission(actor, submission_id, changes) -> SubmissionSummary
set_submission_status(actor, submission_id, status) -> SubmissionSummary
update_company_config(actor, submission_id, company_config) -> CompanyConfigSummary
remove_company_config(actor, submission_id, company_id) -> None
remove_submission(actor, submission_id, expected_version) -> None
```

The use cases return outcomes such as `SUBMISSION_NOT_FOUND`, `SUBMISSION_CLOSED`, `UPLOAD_TOO_LARGE`, `ACTIVE_VALIDATION_EXISTS`, `VALIDATION_RUNNING`, `VALIDATION_COMPLETE` and `VALIDATION_SERVICE_ERROR`. The web adapter maps these codes to GOV.UK page content and never invents business rules.

### 3. State transition API

The state machine is pure Python. It receives a current state and a domain event, then returns a transition decision. It performs no authentication, storage, queue, file or Dash I/O.

```text
transition(current_state, event) -> TransitionDecision
```

`TransitionDecision` contains the next state and any requested domain effects. The application use case checks authorization before applying a user event, persists the resulting state through a repository port, and carries out effects through the relevant ports. Invalid transitions return a stable domain error.

### 4. Authentication and authorization

The identity adapter authenticates with Microsoft Entra and constructs an immutable `Actor` from verified server-side identity data. Local development may also offer a separate local developer admin account by default in local mode; it is not an Entra identity and cannot be enabled in Azure Web Apps.

```text
Actor = {tenant_id, object_id, email, display_name, company_name, role}
```

The `Actor` is passed explicitly to each application use case. Domain state and UI values cannot grant identity or roles. The authorization policy checks ownership and admin role before data access. Admin role assignment uses the verified `ofwat.gov.uk` email domain. The local account returns a clearly marked local admin actor only when the local-only option is explicitly enabled; deployed configurations must reject that mode.

The web adapter resolves the actor from the current signed Flask session for each request. Each browser has independent session state and no current-user/token singleton exists in process memory. The session expires one hour after sign-in; access and refresh tokens are not kept in the session.

Authentication responsibilities are separate from authorization: Entra login establishes the user's identity; signing out clears only the Validation Service session and leaves the Microsoft Entra browser session active. Authorization policies decide which use cases the actor may call. Company name is display metadata, not an access boundary.

The authentication application API is the boundary between HTTP routes, providers and presentation:

```text
sign_in_options() -> SignInOptions
begin_sign_in() -> RedirectSignIn | AuthenticatedSignIn
complete_sign_in(flow, response) -> Principal
create_local_account() -> Principal
```

The Dash view receives only `SignInOptions`. The Flask adapter owns redirects and signed-session updates; it does not inspect provider settings or create principals. It stores a safe local return path for the requested page and preserves it across successful sign-in and retryable or expired callbacks. Protected route adapters include the current query string where it carries page state, so sign-in returns to the requested workflow step. Provider adapters own Entra/Azure Identity interactions and Graph profile retrieval. The local interactive browser adapter is for one local developer at a time; concurrent-user authentication uses the session-bound Entra web flow.

### Basic validation check selection

The basic-validation route is a local-only, authenticated developer utility. The page sends the final workbook, template and selected check IDs to the basic-validation application API. It does not call the validator or job runner directly:

```text
start(owner_id, BasicValidationRequest) -> job_id
poll(owner_id, job_id) -> BasicValidationPoll
cancel(owner_id, job_id) -> bool

BasicValidationPoll = {
    complete: bool,
    result: BasicValidationResult | None,
    error: BasicValidationJobError | None,
    stage: "checking_workbooks" | "running_checks",
}
```

`BasicValidationJobError` has a stable `code` (`service_error`, `input_error` or `cancelled`), a safe user-facing `message`, and an optional semantic `field`. A completed poll contains exactly one typed validation result or typed job error; a pending poll contains neither. `BasicValidationResult`, check outcomes and findings are application models, not dictionaries owned by the validator adapter. Serialization to a dictionary happens only at the Dash/browser view boundary.

The Dash adapter gets `owner_id` from the identity/session API and makes application API calls for submit and poll. The application API checks request fields, extensions, file sizes and XLSX package safety before `submit`; the potentially slow populated-cell scan runs in the isolated worker. A pending poll exposes a stable stage: `checking_workbooks` while it scans both workbooks, then `running_checks` while DataPrepKit runs. Correctable request errors use semantic field keys (`candidate_upload`, `template_upload`, `checks`); the web adapter maps those keys to shared GOV.UK error components and visible control IDs. The local job adapter binds each opaque job ID to that owner, so another browser session cannot poll the job or read its result. Both the page route and every callback require an authenticated local session; deployed environments return a not-found page and reject the callbacks.

The `BasicValidationJobs` API scopes submit, replace, poll and cancel to the owner supplied by the identity/session adapter. `BasicValidationApplication.start` validates the new request and calls `replace`: if that owner already has a validation, the adapter cancels and cleans up the old job before accepting the new one. The previous job remains owner-scoped and terminal so its original browser tab can observe cancellation. Replacement is serialized per owner; if an old local worker cannot be stopped safely, the new request is rejected rather than running two jobs under that owner's identity. Local mode uses `LocalBasicValidationJobs`: an in-memory registry, at most one active validation per owner, a maximum of two outstanding jobs, each in an isolated process and temporary directory. The local adapter stages upload payloads in that private job directory before starting the process, so Windows process startup transfers only paths and metadata rather than copying large workbook payloads through the spawn pipe. The worker removes the staged upload files as soon as it has loaded them; the per-job directory is removed when validation finishes, is cancelled or times out. This mode requires no Azure SQL, queue or Blob service and remains the default for Conda and local Docker. Hosted mode composes `AzureBasicValidationJobs` and applies replacement atomically in the SQL transaction before dispatching the new job. The SQL job row is authoritative; a SQL outbox row is inserted in the same transaction so a web restart between accepting and queueing cannot lose work. The queue message is versioned and contains an opaque job ID only. Blob objects use random job-scoped references and a private container. Owner-scoped SQL queries protect status and results. The worker conditionally claims queued jobs, tolerates duplicate messages, retries transient failures, stores the result for the active journey and removes input blobs on terminal paths. The SQL row expires after ten minutes once terminal. Queue dispatch is retried by the worker and opportunistically by submit/status calls. Do not add queue details to the Dash page or application use case. Browser session storage retains only an opaque job ID and display-safe flow state so the user can resume polling after a route change or refresh in the same tab. Upload contents are cleared from the page when the job is accepted and upload controls are reset again at completion or cancellation. The shared progress component explains the workbook-checking and rule-running stages, shows elapsed time and a conservative size-based estimate, and removes its cancel action when a job reaches a terminal state. The estimate uses a 45-second baseline plus 60 seconds per combined upload megabyte, capped at two hours; it is calibrated against recent local validation timings and remains display-only. The estimate never decides job state. The basic-validation page offers four checks but starts with none selected; the managed public flow explicitly selects all four through `DEFAULT_BASIC_CHECKS`. Unexpected-formula uses solid fill colours from blank template cells to infer input cells; if none are found it reports the check as not run. Combined workbook size is limited to 100 MB.

### Managed public flow (local prototype)

`ManagedPublicFlow` is the application use case for the user-facing submission journey. It receives the submission lookup port, template read port and `BasicValidationApplication` API by constructor injection. It does not import Dash, Flask request state or the worker implementation.

```text
SubmissionRepository.find(owner_id, submission_id, company_id="", submitter_email="") -> Submission | None
TemplateRepository.get(owner_id, template_filename) -> bytes
ManagedPublicFlow.find_submission(context, owner_id, submission_id) -> FlowContext
ManagedPublicFlow.submit_workbook(context, owner_id, filename, contents) -> FlowContext
ManagedPublicFlow.poll_validation(context, owner_id) -> FlowContext
ManagedPublicFlow.cancel_validation(context, owner_id) -> FlowContext
ManagedPublicFlow.get_validation_result(owner_id, job_id) -> ValidationResult | None
```

The Dash adapter obtains `owner_id` from the trusted identity/session API and supplies it to every use-case call. `FlowContext` carries untrusted navigation state, display-safe submission metadata, the uploaded filename and an opaque job ID. It does not carry uploaded bytes or validation findings. Before a request uses a submission context, `ManagedPublicFlow.refresh_context_submission` reloads the submission, company, template filename and selected checks from the repository using the trusted owner and verified email. A successful managed submission lookup records the company's last-login timestamp through the submission repository API. When a job completes, the page and OpenDocument Spreadsheet download each retrieve results through the owner-scoped validation API; the browser cannot supply or modify the authoritative result. `LocalBasicValidationJobs` checks ownership on status/result reads.

When a start is rejected as busy, `BasicValidationBusyError.active_job_id` is populated only if the adapter found a running job belonging to the authenticated owner. The managed flow moves through the explicit `FlowState.VALIDATION_BUSY` state: with an owner-scoped ID, the tab can poll or cancel that job; without an ID, it stays on the upload screen and retries after capacity becomes available. The FSM prevents leaving or resubmitting while an attached job ID remains active. The attempted workbook is retained only in the browser's in-memory upload store until it starts or the user leaves the flow.

The managed flow creates an opaque `validation_operation_id` when entering the upload state and passes it to `BasicValidationApplication.start`. Duplicate callback requests from that same tab and state reuse the token; the local adapter serializes replacement and the hosted adapter deduplicates it in its SQL transaction. This makes rapid repeated clicks idempotent while preserving replacement behavior for a distinct attempt or another tab. A new token is issued after completion or cancellation so a later run cannot reuse an expired result.

The local composition root wraps the admin configuration repository with configured submission and template adapters and has no seeded demo submission. Normal public lookup matches the authenticated user's verified email against the configured company email/domain patterns. A lookup succeeds only when exactly one company matches; no match or an ambiguous match is returned as not found. Template reads repeat this authorization check. The admin-only test route passes an explicit company ID after the admin use case verifies the selected company. Workbook ZIP metadata is checked against fixed limits for package entries, expanded bytes, individual part size, compression ratio and workbook XML size before parsing. The local configuration adapter is SQLite; replace it with Azure SQL and private Blob Storage for production. The user journey runs the same four checks through `BasicValidationApplication` and the same local validation job adapter as the basic-validation page.

Local mode coordinates jobs through a process-local registry and bounded isolated worker processes. Hosted mode uses the Azure SQL/Blob/Queue adapter and worker described above, so job state is shared across web instances. Both are selected at the composition root; UI and application use cases continue to depend only on the `BasicValidationJobs` contract.

### 5. Repository, storage and validation ports

Application use cases depend on small Python protocols. Adapters alone know about SQL, local paths, Azure SDKs, DataPrepKit APIs or Dash request objects.

```text
SubmissionRepository: get / create / update submission configuration
ValidationJobRepository: create / get-for-owner / claim / complete / fail job
TemporaryFileStore: put / open / delete opaque upload reference
Validator: validate workbook against immutable template and rules versions
ActivitySink: record a typed security, activity or service-error event
```

File references are opaque identifiers; a filesystem path or Blob SDK object never crosses the storage adapter boundary. `Validator` returns a typed validation outcome for workbook findings and raises/returns a distinct service error for infrastructure or unexpected failures. It must not convert a service error into a failed workbook result.

### 6. Worker message

The web application and worker exchange a small, versioned message. The job record contains the owner, submission, file reference and pinned template/rules versions; the queue message carries no workbook data or personal information.

```json
{
  "message_type": "validation.requested",
  "schema_version": 1,
  "message_id": "unique-message-id",
  "job_id": "opaque-job-id"
}
```

`job_id` is the idempotency key. The worker loads the job through the job repository, processes it once, writes a typed outcome through the same repository contract, and deletes the temporary file on completion or service error. It does not query application tables directly. Consumers must reject unsupported schema versions safely and support messages already in flight during deployment.

### 7. Errors and activity

Application/domain errors use stable codes; user-facing text belongs to the web/presentation layer. Logs use typed events such as `LOGIN_SUCCEEDED`, `SIGN_OUT`, `PAGE_VIEW`, `VALIDATION_SERVICE_ERROR`, `VALIDATION_REUPLOAD` and `ADMIN_CHANGE`, with actor ID, timestamp, route/event and correlation ID where applicable. Event data must not contain workbook contents, cell values, secrets or query strings.

The implemented audit boundary is `AuditLogApplication`, with the repository selected by the composition root (SQLite locally, Azure SQL when hosted):

```text
record(AuditEvent) -> normalized AuditEvent
list_events(actor_role, page, page_size, range_key) -> AuditLogPage  # administrator only
iter_events(actor_role, range_key, batch_size) -> Iterator[AuditEvent]  # administrator only
```

`AuditEvent` is an allowlisted, bounded record containing event type, trusted actor/session identity, route and control identifiers, timestamp, optional filename/size/SHA-256, selected check IDs, per-check error counts, status, user-agent and correlation ID. Browser events record clicks, control changes and displayed GOV.UK error messages. Entered values are accepted only for explicitly allowlisted ordinary text controls; email fields and submission IDs are recorded as `[redacted]`, and common email/credential patterns are removed from all captured values and displayed messages. Actor fields, file hashes and unapproved field values are ignored if sent by a browser. Upload hashes are calculated server-side in chunks. Workbook bytes and cell values are never recorded. The repository removes events older than 30 days, returns at most 50 rows per query and streams export batches with a bounded keyset cursor. Only the administrator role may list or export events; the developer log page obtains that role from the trusted signed session. The page defaults to 7 days, offers 24-hour, 7-day and 30-day presets, and paginates 20 events per page. Parquet export uses the selected range, writes in batches and deletes its temporary file after the response closes.

## Contract rules

- Define a contract before connecting two modules; update its documentation and tests with any change.
- Keep Python protocols and data types framework-neutral. Keep queue schemas explicitly versioned and backward-compatible with in-flight messages.
- Test each adapter against the contract, and test application use cases with fake adapters.
- Do not add direct SQL or filesystem calls to pages, callbacks, state transitions or validation rules.
- Do not use globals, hidden browser stores, monkey patches, undocumented table layouts or environment-specific branches as a communication mechanism.
- Keep the visual layer replaceable without changing application/domain contracts, and keep local Conda/Docker adapters behind the same ports as production adapters.
