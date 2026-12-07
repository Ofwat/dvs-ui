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

Admin operations use separate use cases and explicit admin authorization, for example:

```text
create_submission(actor, submission_config) -> SubmissionSummary
update_submission(actor, submission_id, changes) -> SubmissionSummary
set_submission_status(actor, submission_id, status) -> SubmissionSummary
update_company_config(actor, submission_id, company_config) -> CompanyConfigSummary
remove_company_config(actor, submission_id, company_id) -> None
```

The use cases return outcomes such as `SUBMISSION_NOT_FOUND`, `SUBMISSION_CLOSED`, `UPLOAD_TOO_LARGE`, `ACTIVE_VALIDATION_EXISTS`, `VALIDATION_RUNNING`, `VALIDATION_COMPLETE` and `VALIDATION_SERVICE_ERROR`. The web adapter maps these codes to GOV.UK page content and never invents business rules.

### 3. State transition API

The state machine is pure Python. It receives a current state and a domain event, then returns a transition decision. It performs no authentication, storage, queue, file or Dash I/O.

```text
transition(current_state, event) -> TransitionDecision
```

`TransitionDecision` contains the next state and any requested domain effects. The application use case checks authorization before applying a user event, persists the resulting state through a repository port, and carries out effects through the relevant ports. Invalid transitions return a stable domain error.

### 4. Authentication and authorization

The identity adapter authenticates with Microsoft Entra and constructs an immutable `Actor` from verified server-side identity data:

```text
Actor = {tenant_id, object_id, email, display_name, company_name, role}
```

The `Actor` is passed explicitly to each application use case. Domain state and UI values cannot grant identity or roles. The authorization policy checks ownership and admin role before data access. Admin role assignment uses the verified `ofwat.gov.uk` email domain. In local mode, the identity adapter can return a clearly marked local admin actor only when the local-only bypass is explicitly enabled; deployed configurations must reject that mode.

Authentication responsibilities are separate from authorization: Entra login/logout establishes or ends the user session; authorization policies decide which use cases the actor may call. Company name is display metadata, not an access boundary.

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

## Contract rules

- Define a contract before connecting two modules; update its documentation and tests with any change.
- Keep Python protocols and data types framework-neutral. Keep queue schemas explicitly versioned and backward-compatible with in-flight messages.
- Test each adapter against the contract, and test application use cases with fake adapters.
- Do not add direct SQL or filesystem calls to pages, callbacks, state transitions or validation rules.
- Do not use globals, hidden browser stores, monkey patches, undocumented table layouts or environment-specific branches as a communication mechanism.
- Keep the visual layer replaceable without changing application/domain contracts, and keep local Conda/Docker adapters behind the same ports as production adapters.
