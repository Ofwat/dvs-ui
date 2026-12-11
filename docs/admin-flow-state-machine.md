# Administrator flow state machine

## Purpose

This document defines the proposed behavior for creating and managing validation submissions. It is separate from the [public submission flow state machine](public-user-flow-state-machine.md). It describes behavior and internal handovers, not Dash pages or persistence implementation.

The flow follows the administration screens in `pages/mockup_flow_preview.py`: manage submissions, create a submission through a four-step setup, edit submission details and rules, edit a company's details and template, and confirm company or submission removal.

## Access boundary

The admin flow begins only after the web adapter has resolved an authenticated administrator from the server-side session. Authentication and admin authorization are checked for every application command, including reads, downloads, saves and removals. The state machine does not infer identity or role from a route, form value or browser store. A non-admin is denied at the adapter/application boundary and does not enter an admin state.

## State model

```mermaid
stateDiagram-v2
    [*] --> SubmissionList: Admin session authorised
    SubmissionList --> CreateDetails: Add submission
    CreateDetails --> UploadRules: Details valid / Continue
    CreateDetails --> SubmissionList: Back
    UploadRules --> SelectChecks: YAML accepted / Continue
    UploadRules --> CreateDetails: Back
    SelectChecks --> ConfigureCompanies: Rules and checks valid
    SelectChecks --> UploadRules: Back
    ConfigureCompanies --> AddCompany: Add company
    AddCompany --> ConfigureCompanies: Company valid / Add company
    AddCompany --> ConfigureCompanies: Back
    ConfigureCompanies --> CreatingSubmission: Create submission [at least one company]
    CreatingSubmission --> SubmissionCreated: Create succeeds
    CreatingSubmission --> ConfigureCompanies: Create fails; keep draft
    SubmissionCreated --> SubmissionList: Return to submissions

    SubmissionList --> EditSubmission: Manage submission
    EditSubmission --> SubmissionList: Cancel
    EditSubmission --> EditCompany: Edit company
    EditSubmission --> SavingSubmission: Save submission changes
    EditSubmission --> ConfirmRemoveSubmission: Remove submission
    ConfirmRemoveSubmission --> EditSubmission: Cancel removal
    ConfirmRemoveSubmission --> RemovingSubmission: Confirm removal
    RemovingSubmission --> SubmissionList: Removal succeeds
    RemovingSubmission --> ConfirmRemoveSubmission: Removal fails; no change
    SavingSubmission --> SubmissionList: Save succeeds
    SavingSubmission --> EditSubmission: Save fails; keep edits
    EditCompany --> EditSubmission: Cancel
    EditCompany --> SavingCompany: Save company changes
    SavingCompany --> EditSubmission: Save succeeds
    SavingCompany --> EditCompany: Save fails; keep edits
    EditCompany --> ConfirmRemoveCompany: Remove this company
    ConfirmRemoveCompany --> EditCompany: Cancel removal
    ConfirmRemoveCompany --> RemovingCompany: Confirm removal
    RemovingCompany --> EditSubmission: Removal succeeds
    RemovingCompany --> ConfirmRemoveCompany: Removal fails; no change
```

`CreatingSubmission`, `SavingSubmission`, `SavingCompany` and `RemovingCompany` are transient operation states, not additional screens. Their commands run through application APIs. The state machine itself performs no database, file, identity, audit or validation I/O.

## States

| State | Meaning | Draft or view data |
| --- | --- | --- |
| `SubmissionList` | Admin's authorized list of configured submissions. | List view model and pagination/filter values. |
| `CreateDetails` | Enter free-text process name and submission period. | Server-owned draft ID, draft version, values and field errors. |
| `UploadRules` | Optionally upload a YAML file to store with the submission. The four built-in checks are selected by default; uploaded YAML does not currently alter the checks executed. | Draft ID/version and optional staged YAML-file reference. |
| `SelectChecks` | Review the four built-in checks, selected by default, and choose which checks to run. | Draft ID/version, selected check IDs and validation errors. |
| `ConfigureCompanies` | Review companies configured for this draft; add another company or create the submission. | Draft ID/version and safe company summaries. |
| `AddCompany` | Enter company name and email/domain pattern, and upload its XLSX template. | Draft ID/version, form values, opaque staged template reference and field errors. |
| `CreatingSubmission` | Persist a complete new submission and its first immutable configuration version. | Draft ID/version and idempotency key. |
| `SubmissionCreated` | Show the created submission ID and its configured companies. | Submission ID and committed configuration version. |
| `EditSubmission` | Review or change process name, period, status, YAML rules, selected checks and company list for one submission. | Authorized submission ID, current configuration version and unsaved changes. |
| `EditCompany` | Change a company's name, email/domain pattern or uploaded XLSX template. | Authorized submission/company IDs, current version and unsaved changes. |
| `ConfirmRemoveCompany` | Confirm removing a company assignment from a submission. | Authorized submission/company IDs and current version; no changes have been applied yet. |
| `ConfirmRemoveSubmission` | Confirm permanently removing a submission and its configured companies, templates and rules. | Authorized submission ID and current version; no changes have been applied yet. |
| `SavingSubmission` | Apply submission status/rules/check changes as one configuration update. | Expected current version and idempotency key. |
| `SavingCompany` | Apply company metadata/template changes as one configuration update. | Expected current version and idempotency key. |
| `RemovingCompany` | Remove a confirmed company assignment. | Expected current version and idempotency key. |
| `RemovingSubmission` | Remove a confirmed submission and its company/template configuration. | Expected current version and an audit event; the delete is atomic. |

Do not put uploaded bytes, trusted identity/role, authoritative configuration, or results in browser state. The browser may hold form values for interaction, but the server owns and validates the draft. File contents are staged behind a private temporary-file API and represented in flow state only by opaque references.

## Transitions and guards

| Current state | Event | Guard or outcome | Next state |
| --- | --- | --- | --- |
| `SubmissionList` | Add submission | Admin authorized; create a server-owned draft. | `CreateDetails` |
| `CreateDetails` | Continue | Process name and period satisfy required-field and length rules. Otherwise preserve values and show field errors. | `UploadRules` or remain `CreateDetails` |
| `UploadRules` | Continue | File is `.yaml`/`.yml`, parses under the supported schema, and passes rule validation. Otherwise show an accessible field or summary error. | `SelectChecks` or remain `UploadRules` |
| `SelectChecks` | Check rules and continue | At least one valid check is selected and every selected check is defined by the validated rules. Validation errors keep the selections and return actionable messages. | `ConfigureCompanies` or remain `SelectChecks` |
| `ConfigureCompanies` | Add company | Draft is still editable. | `AddCompany` |
| `AddCompany` | Add company | Company name, email/domain pattern and XLSX template are valid; reject duplicate/conflicting company access patterns. | `ConfigureCompanies` with updated draft or remain `AddCompany` with errors |
| `AddCompany` | Back | Discard only this unsaved company form; retain the rest of the draft. Delete any staged template no longer referenced. | `ConfigureCompanies` |
| `ConfigureCompanies` | Create submission | Draft has at least one company, valid rules/checks and valid templates; submitted draft version is current. | `CreatingSubmission` |
| `CreatingSubmission` | Create succeeds | Persist the submission and initial immutable config version atomically; record one audit event. | `SubmissionCreated` |
| `CreatingSubmission` | Validation or persistence fails | No partial submission is published; retain a safe draft and return actionable errors. | `ConfigureCompanies` |
| `SubmissionCreated` | Return to submissions | Submission ID and committed version remain authoritative in storage. | `SubmissionList` |
| `SubmissionList` | Manage submission | Submission is authorized for this administrator. | `EditSubmission` |
| `EditSubmission` | Change status/rules/checks | Treat edits as a draft until Save. Validate YAML/check compatibility before saving. | Remain `EditSubmission` |
| `EditSubmission` | Edit company | Company belongs to the authorized submission. | `EditCompany` |
| `EditSubmission` | Save changes | Current configuration version matches the version loaded; all changes validate. Otherwise show conflict/field errors and preserve edits. | `SavingSubmission` or remain `EditSubmission` |
| `SavingSubmission` | Save succeeds | Persist one new immutable config version and one audit event; validators for later runs use the new version. | `SubmissionList` with success feedback |
| `SavingSubmission` | Save fails | Do not partially apply changes; preserve edits and explain retry/reload choice. | `EditSubmission` |
| `EditCompany` | Save changes | Current version matches; company fields and template validate. | `SavingCompany` or remain `EditCompany` |
| `SavingCompany` | Save succeeds | Persist the company update and new configuration version atomically; record an audit event. | `EditSubmission` with success feedback |
| `SavingCompany` | Save fails | No partial update; preserve edits. | `EditCompany` |
| `EditCompany` | Remove this company | No mutation yet. | `ConfirmRemoveCompany` |
| `ConfirmRemoveCompany` | Cancel | Discard the removal request. | `EditCompany` |
| `ConfirmRemoveCompany` | Confirm removal | Re-authorize, verify expected version and apply the last-company policy. | `RemovingCompany` or remain with a clear guard error |
| `RemovingCompany` | Removal succeeds | Remove the active company/template assignment, publish a configuration version, record an audit event and revoke future use through this submission. | `EditSubmission` with success feedback |
| `RemovingCompany` | Removal fails | Preserve the current configuration and show a safe error. | `ConfirmRemoveCompany` |
| Any draft state | Cancel creation | Discard draft and delete its staged YAML/template files. | `SubmissionList` |
| Any admin state | Session expires or admin role is revoked | Clear in-progress browser state; deny the operation and require re-authentication/authorization. | Outside the admin FSM |

## Behavior rules

1. **A screen or route never proves authorization.** The application layer checks the current trusted actor and resource access for every query and command.
2. **State transitions are pure.** The state machine validates legal events and returns the next state or a stable domain error. Application use cases perform persistence, file staging, rules validation, audit and authorization through declared APIs.
3. **Creation is a draft until final submission.** Back navigation preserves the draft; cancelling creation deletes the draft and staged files. A create request is idempotent so double-clicks or retries cannot create duplicate submissions.
4. **Edits are atomic.** A status, rules or check update either publishes one complete new configuration version or changes nothing. Company/template edits and removals follow the same rule.
5. **Use optimistic concurrency.** Commands include the configuration version the admin edited. If another admin has saved a newer version, do not overwrite it silently; explain the conflict and let the admin reload or reapply changes.
6. **Pin configuration for validation.** A new validation job records the exact submission, company template, YAML rules and configuration versions. Later edits never change the interpretation of a completed or running job.
7. **Stage and clean files through a file API.** Pages and the state machine do not read or write paths. Invalid or abandoned draft uploads are removed; successfully saved admin templates/rules are versioned in their configured store.
8. **Downloads are authorized reads.** YAML and template downloads re-check admin/resource access, use opaque references, and do not advance the flow.
9. **Audit committed changes.** Record actor, time, resource, old/new configuration version, action and correlation ID after a successful transaction. Do not put file contents or secrets in logs.
10. **Errors preserve useful work.** Validation and concurrency errors keep safe form values and point to the relevant fields or resource. Infrastructure failures are distinct from validation errors and never publish partial configuration.

## Internal API handovers

Presentation pages compose shared components and send events through the Dash web adapter. The adapter resolves the actor from the current server-side session, calls `AdminFlowApplication`, and maps typed results/errors to page view models. It must not read/write the database or decide authorization.

The application API should expose focused commands/queries, for example:

```text
list_submissions(actor, query) -> SubmissionListView
start_submission_draft(actor) -> DraftId
save_submission_details(actor, draft_id, expected_version, details) -> DraftView
stage_rules_file(actor, draft_id, expected_version, upload) -> DraftView
validate_selected_checks(actor, draft_id, expected_version, check_ids) -> DraftView
add_draft_company(actor, draft_id, expected_version, company, template_upload) -> DraftView
create_submission(actor, draft_id, expected_version, idempotency_key) -> CreatedSubmission
get_submission_for_edit(actor, submission_id) -> SubmissionEditView
update_submission(actor, submission_id, expected_version, changes, idempotency_key) -> SubmissionView
update_company(actor, submission_id, company_id, expected_version, changes, idempotency_key) -> SubmissionView
remove_company(actor, submission_id, company_id, expected_version, idempotency_key) -> SubmissionView
download_configuration_file(actor, submission_id, company_id, file_kind, version) -> AuthorizedFile
```

Use typed request/result models and stable error codes rather than Dash components, Flask request objects, database records or storage paths across these boundaries. `AdminFlowApplication` depends on submission/configuration repositories, temporary/configuration file storage, rule validation, authorization policy and an activity/audit sink through protocols. Adapters implement those contracts for local SQLite/filesystem and production Azure SQL/private Blob Storage without changing the state machine or pages.

## Current mockup correspondence

| State | Current preview route |
| --- | --- |
| `SubmissionList` | `/flow-preview/manage-submissions` |
| `CreateDetails` | `/flow-preview/add-submission` |
| `UploadRules` | `/flow-preview/upload-rules` |
| `SelectChecks` | `/flow-preview/select-checks` |
| `ConfigureCompanies` | `/flow-preview/configure-companies` |
| `AddCompany` | `/flow-preview/add-company` |
| `SubmissionCreated` | `/flow-preview/submission-created` |
| `EditSubmission` | `/flow-preview/edit-submission` |
| `EditCompany` | `/flow-preview/edit-company` |
| `ConfirmRemoveCompany` | `/flow-preview/remove-company` |

The `/flow-preview/...` routes remain static visual previews. The implemented local management flow lives separately under `/admin/submissions` and uses `AdminManagementApplication`, the SQLite configuration adapter and this pure transition machine.

## Local implementation status

The local dashboard now supports the management journey through shared GOV.UK components:

- Create a submission using separate details, rules upload, check selection and company setup routes. Back keeps the draft; **Cancel setup** deletes it and its staged BLOBs.
- Save the submission with an open status and a generated submission ID. The created screen lists the configured companies.
- Edit process name, submission period, status, replace the YAML file, change selected checks, add a company, test the submission, or permanently remove the submission after confirmation.
- Edit a company's name, email/domain pattern and template; download configured YAML/template files; remove a company after confirmation.
- Choose a configured company on **Test submission**. The managed journey then displays that company's name and template, and validation runs the selected checks for that submission.
- Check admin role on every application API call. The local SQLite adapter stores configuration files as BLOBs under the ignored `instance/` directory by default; set `DVS_DATABASE_PATH` to choose another local path or mounted volume. Drafts are scoped to the initiating administrator. Configuration updates use optimistic version checks and write an audit row in the same SQLite transaction.

The four selectable checks currently map to the service's existing DataPrepKit check IDs. Uploaded YAML is checked for valid YAML mapping syntax, saved and downloadable, but its rule definitions are not yet passed into the validator; the selected built-in checks still control execution. Company email/domain matching against signed-in submitters and real last-login attribution are also not implemented yet, so last-login values display as “Not recorded”. This local SQLite adapter is a replaceable implementation, not the Azure SQL/Blob production adapter.

The implementation keeps a submission configured with at least one company. The application rejects removing the last company so the submission cannot become unusable without an explicit reconfiguration path.

## Decisions to confirm before implementation

- Should an existing submission be allowed to have zero configured companies? Creation currently requires at least one; the removal guard should follow one explicit policy.
- Should an admin's staged draft survive sign-out/session expiry, and for how long? The default design discards drafts and staged uploads on cancel or expiry.
- What schema/version policy should validation YAML follow, and may one check be selected only if its corresponding YAML rule is valid?
- When a saved change conflicts with another admin's change, is reload-and-reapply sufficient, or is a field-level merge needed?
- How long should prior template/rules versions remain downloadable to admins, given validation jobs pin versions and audit history retains change metadata?
