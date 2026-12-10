# Contributor guidance

## Established patterns and user-facing changes

- Preserve the project's established architecture, stable API boundaries, authentication patterns, shared GOV.UK components and interaction flows.
- Get explicit user approval before implementing a material change to an established pattern, visual treatment or user-facing flow. Before asking, describe the proposed change, why it is needed, and which boundaries, components or screens it affects.
- An explicit request to make a specific change is approval for that named change only. Do not treat it as approval for adjacent redesigns or unrelated pattern changes.
- Routine fixes that restore or consistently apply an approved pattern do not need separate approval.

## General implementation guidance

- Keep changes focused and modular; use the existing shared components and application APIs.
- Keep application logic separate from visual logic and cover boundary behavior with tests.
- Update relevant documentation when architecture, security, identity or retention behavior changes.
