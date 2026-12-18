# Public submission flow state machine

## Purpose

This document defines the proposed behavior for a user submitting an Excel workbook for validation. It is the behavior contract for the public journey; it does not define the administrator setup and management journey.

The flow is based on the current screen mockups in `pages/mockup_flow_preview.py`. Those routes are static previews today. The state machine described here defines the transitions and conditions that should drive the implemented flow.

## State model

```mermaid
stateDiagram-v2
    [*] --> Start
    Start --> EnterSubmissionID: Start now
    EnterSubmissionID --> Start: Back
    EnterSubmissionID --> LookingUpSubmission: Submit ID
    LookingUpSubmission --> EnterSubmissionID: ID is invalid or not found
    LookingUpSubmission --> SubmissionClosed: Submission is closed
    LookingUpSubmission --> SubmissionFound: ID matches an open submission
    SubmissionClosed --> EnterSubmissionID: Try another ID
    SubmissionFound --> EnterSubmissionID: Back
    SubmissionFound --> UploadWorkbook: Continue
    UploadWorkbook --> SubmissionFound: Back
    UploadWorkbook --> UploadWorkbook: File missing or invalid
    UploadWorkbook --> Validating: Submit valid XLSX
    Validating --> EnterSubmissionID: Company access is revoked
    ValidationBusy --> EnterSubmissionID: Company access is revoked
    Validating --> ValidationBusy: Start is blocked by an existing job or service capacity
    ValidationBusy --> ValidationBusy: Follow an owner-scoped active job
    ValidationBusy --> ValidationBusy: Existing job ends; clear its ID and retain this upload for retry
    ValidationBusy --> Validating: Retry after the slot is released
    ValidationBusy --> SubmissionFound: Back when no active job is attached
    Validating --> ValidationError: Service cannot complete checks
    Validating --> Passed: No issues found
    Validating --> NeedsChanges: Issues found
    NeedsChanges --> ViewIssueDetails: View an issue type
    ViewIssueDetails --> NeedsChanges: Back to results
    NeedsChanges --> UploadWorkbook: Upload corrected workbook
    Passed --> [*]
```

## States

| State | Meaning | Information to retain |
| --- | --- | --- |
| `Start` | The user has not started a submission journey. | None |
| `EnterSubmissionID` | The user can enter or correct a submission ID. | Entered ID and any field-level error |
| `LookingUpSubmission` | The service is checking the submitted ID. | Submitted ID and lookup request status |
| `SubmissionClosed` | The ID identifies a submission that is closed. | Submission identity and a clear explanation |
| `SubmissionFound` | The ID identifies an open submission. Its company and required template are known. | Submission, company, period and template metadata |
| `UploadWorkbook` | The user can download the assigned template and upload a completed workbook. | Submission metadata, selected file metadata and upload errors |
| `Validating` | The service is running validation for the submitted workbook. | Submission, file, validation job identifier and job status |
| `ValidationBusy` | This tab could not start a new run. If the validation API returns an active job owned by this user, the tab follows its progress and can cancel it. Otherwise the tab waits for service capacity and keeps this upload available for retry. | Submission, selected filename, optional owner-scoped job identifier, and upload held only in the browser's in-memory store |
| `ValidationError` | The service could not complete validation. This is a service failure, not a workbook result. | Submission, file, safe error message and retry context |
| `Passed` | Validation completed and found no issues. | Submission, file and report reference |
| `NeedsChanges` | Validation completed and found workbook issues. | Submission, file, issue summary and report reference |
| `ViewIssueDetails` | The user is viewing details for one issue category. | Results plus selected issue category and detail-page position if applicable |

Each visit to `UploadWorkbook` carries a fresh opaque validation operation ID in the tab's flow context. Duplicate submissions from the same rendered state reuse that ID, so a repeated click or callback retry attaches to the accepted job instead of cancelling and replacing it. The application rotates the ID when a run reaches a terminal result or the user returns to upload for another attempt. Separate tabs keep separate flow contexts; a new request from another tab still follows the one-active-job-per-user replacement rule.

## Transitions

| Current state | User or system event | Guard or result | Next state |
| --- | --- | --- | --- |
| `Start` | Select **Start now** | Always | `EnterSubmissionID` |
| `EnterSubmissionID` | Select **Back** | Leave the submission journey and return to the service home page. | `Start` |
| `EnterSubmissionID` | Submit ID | ID is empty or malformed | `EnterSubmissionID` with an accessible error summary and field error |
| `EnterSubmissionID` | Submit ID | ID has an acceptable format | `LookingUpSubmission` |
| `LookingUpSubmission` | Lookup completes | No matching submission | `EnterSubmissionID` with a useful error; retain the entered ID |
| `LookingUpSubmission` | Lookup completes | Match is closed | `SubmissionClosed` |
| `LookingUpSubmission` | Lookup completes | Match is open | `SubmissionFound` |
| `SubmissionClosed` | Select **Try another ID** | Clear data tied to the previous submission | `EnterSubmissionID` |
| `SubmissionFound` | Select **Back** | Keep the entered ID so it can be corrected; clear the looked-up submission. | `EnterSubmissionID` |
| `SubmissionFound` | Select **Continue to upload** | Submission remains open | `UploadWorkbook` |
| `UploadWorkbook` or `ValidationError` | Select **Back** | Keep the found submission; clear transient upload/error data. | `SubmissionFound` |
| `SubmissionFound` | Download template | Download succeeds or fails | Remain in `SubmissionFound` |
| `UploadWorkbook` | Submit upload | No file, wrong file type, or other upload validation error | `UploadWorkbook` with an accessible error summary and field error |
| `UploadWorkbook` | Submit upload | File is an accepted XLSX and submission is open | `Validating` |
| `Validating` or `ValidationBusy` | Poll detects that the configured company or submission is no longer available to this user | Cancel the owner-scoped job, clear the stale submission and job context, and explain that the user must enter an available submission ID. Do not expose validation results after access is revoked. | `EnterSubmissionID` |
| `Validating` | Validation API reports an owner-scoped job is still active or capacity is full | Retain the attempted upload and move to `ValidationBusy`; attach only to the owner's job when its ID is returned. | `ValidationBusy` |
| `ValidationBusy` | Attached job is cancelled or completes | Clear the old job ID, keep this tab's upload in memory, and offer a retry. Never present the other run's result as this tab's result. | `ValidationBusy` (upload view) |
| `ValidationBusy` | Service capacity becomes available | Start this tab's retained upload on retry. | `Validating` |
| `Validating` | Validation completes | No issues found | `Passed` |
| `Validating` | Validation completes | One or more issues found | `NeedsChanges` |
| `Validating` | Service or processing failure | Checks did not produce a valid result | `ValidationError` |
| `ValidationError` | Retry validation | Retry is allowed and the upload is still available | `Validating` |
| `NeedsChanges` | Select an issue category | Category exists in this result | `ViewIssueDetails` |
| `ViewIssueDetails` | Select **Back to validation results** | Results are still available | `NeedsChanges` |
| `NeedsChanges` | Select **Upload corrected workbook** | Submission is still open | `UploadWorkbook` |
| `Passed` | Download validation report | Report is available | Remain in `Passed` |
| `NeedsChanges` | Download issue report | Report is available | Remain in `NeedsChanges` |
| Any submission state | Change submission ID | Confirm or perform reset according to the page behavior | `EnterSubmissionID`; clear prior submission, upload, job and results context |

## Behavior rules

1. **Screens render from state.** A route or screen is not proof that a transition was valid. The service must check the current state and guards before accepting an action.
2. **Downloads do not advance the journey.** Downloading a template, validation report or issue report leaves the user in the same state.
3. **Preserve useful input on recoverable errors.** Keep the entered submission ID after a failed lookup and keep submission details after an invalid workbook upload.
4. **Separate workbook outcomes from service failures.** Only completed checks can produce `Passed` or `NeedsChanges`. A timeout, processing error or unavailable service produces `ValidationError`.
5. **Represent validation as a real job.** While `Validating`, retain a job identifier and current status so a refresh or repeated request can resume or retrieve the same job rather than silently launching duplicate checks.
6. **Keep issue details inside the result context.** Returning from `ViewIssueDetails` restores the same `NeedsChanges` result and its report link.
7. **Recheck mutable conditions before consequential transitions.** For example, confirm that a submission is still open before accepting an upload or retry.
8. **Reset data when switching submissions.** Do not carry the previous submission's company, template, upload, validation job or results into the next ID.
9. **Errors must be accessible.** For form errors, provide a summary linked to the relevant field and an inline field error. Explain service errors in plain language and provide a safe next action.
10. **Back links follow state transitions.** Put the GOV.UK back link before the page heading on steps that have a safe previous state. Resolve it through the flow API and state machine so returning from submission details or upload restores the correct state. On a validation progress page, Back uses the cancellation API and only leaves the attached job after cancellation is confirmed or the job completes. On issue detail pages, Back returns to the same validation results.

## Upload privacy and lifecycle requirements

- **User files must never be visible to another user.** Treat this as a security invariant for uploads, templates selected for a user's submission, validation jobs, results and generated reports. A user may access only files and related records owned by their authenticated identity (or their server-side anonymous session, if anonymous access is supported).
- **Enforce ownership on the server for every operation.** Store an owner or tenant identifier with each flow and file reference. Before reading, validating, retrying, listing, downloading or deleting anything, authorize the current identity against that owner. Apply the same check in background workers and report-generation/download routes. Never trust a browser-supplied owner ID, filename, path or flow ID as proof of access.
- **Prevent insecure direct object references.** Random, hard-to-guess IDs reduce discovery but do not grant access. Requests using another user's flow, upload, job or report ID must be denied, including requests made by changing a URL, form value or API payload. Do not return whether another user's file or submission exists.
- **Keep uploaded workbooks and generated reports in memory where practical.** Enforce a configured upload-size limit before parsing and avoid placing file contents in browser storage, URLs, logs, analytics or error messages.
- **Use temporary storage only when a validator requires a filesystem path.** Use a unique private location per flow, retain it only until validation finishes, and remove it in a `finally`/cleanup path for success, failure, cancellation and timeout. Add a short-retention cleanup job for files left behind by process crashes. Storage must not be publicly browsable or shared by predictable filenames.
- **Keep templates distinct from submitted workbooks.** Admin-configured templates may need durable storage; user-uploaded workbooks and generated reports should follow the shortest approved retention period. Authorize template downloads against the submission or company configuration as appropriate.
- **Do not expose storage paths or listings to users.** Downloads must be authorized against the owning flow and use private, non-cacheable responses.
- **Test isolation explicitly before production.** Automated tests must prove that a second user/session cannot list, read, validate, retry, download or delete the first user's upload, result or report, even when given its identifier. Also test that the owner can perform each permitted operation and that access is denied after logout or session expiry.

### Current demo limitation

The current demo does not implement authentication or server-side owner checks, so it is not a production-secure multi-user service. Its upload widgets keep selected file data in browser-side Dash state and send it to the server for validation; the demo does not persist uploaded files in a shared file store. Before enabling real users, move authoritative flow and file references server-side, establish a trusted user/session identity, and enforce the ownership checks above on every operation.

## Context owned by the flow

The state machine should operate on an explicit context rather than scattered page variables:

```text
submission_id
submission
selected_template
uploaded_file_reference
validation_job_id
validation_status
validation_result
selected_issue_category
error
```

Keep temporary upload data and job state on the server or in an appropriate durable store. The browser should receive only the identifiers and display data needed for the current interaction.

## Current mockup correspondence

| State | Current preview route |
| --- | --- |
| `Start` | `/flow-preview/start` |
| `EnterSubmissionID` | `/flow-preview/find-submission-id` and `/flow-preview/find-submission-id-error` |
| `SubmissionFound` | `/flow-preview/submission-found` |
| `UploadWorkbook` | `/flow-preview/upload-workbook` and `/flow-preview/upload-workbook-error` |
| `Validating` and attached `ValidationBusy` | `/flow-preview/checking` |
| `Passed` | `/flow-preview/validation-success` |
| `NeedsChanges` | `/flow-preview/validation-failure` |
| `ViewIssueDetails` | `/flow-preview/results-*` |

`LookingUpSubmission`, `SubmissionClosed` and `ValidationError` do not currently have dedicated preview screens. The separate administrator workflow is defined in [admin-flow-state-machine.md](admin-flow-state-machine.md).

## First implementation slice

The interactive managed flow uses configured submissions, company email matching, uploaded templates and the validation application API. Administrators can start the same managed journey from a configured submission by selecting a company. There is no seeded demo submission in the application; a submission ID must exist in administrator configuration. Repository and validation ports keep the state machine independent of storage and validation adapters.

The flow context is stored in browser session storage and carries only navigation state and an opaque validation job ID. Uploaded workbook contents are passed to the validation API and are not stored in the browser session.

Unit tests use explicit sample repositories and an in-memory template fixture. The application composition does not connect those test fixtures to managed submissions.

## Decisions still needed before implementation

- What should the user see when a submission is closed, including whether a closure date or contact is shown?
- Which upload limits and workbook acceptance checks apply, beyond the `.xlsx` extension?
- Should validation continue if the user closes or refreshes the browser, and for how long should the job be resumable?
- How should retry behave after a service failure: reuse the same upload and job, or create a new validation attempt?
- How long should results and report downloads remain available?
