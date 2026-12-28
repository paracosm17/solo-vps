# ADR-0020: A safe starting point for an agent

Status: Accepted

Accepted for the offline operator interface. See [the 2.0 compatibility record](../../reviews/v2.0-acceptance.md).

## Problem

A new agent may start on a workstation, a deployment worker or a gateway. A command called "status" can mean a local guide check, a live SSH probe or an opinion about one supplied snapshot. Accidentally using a standalone playbook on a Mini member would cross an ownership boundary. The person who can inspect an observation need not have the right to act.

## Decision

Ship an offline command in both the compact controller and the source tree. Keep it in the existing controller bundle so a 1.9 installer can select the new release and a 2.0 installer can go back. Give it its own response schema. Keep the existing brief diagnosis contract unchanged. Resolve help on the controller before importing the host installer. The two maintenance parsers share a small module. Include it in the package plan fingerprint and keep the separate executor's check over its complete trusted script set. An older in-progress operation must finish with its original code and registration.

- With no arguments, return the tool release, guide locations, documented workflows and which ones need a full checkout. Do not load a host registration or infer a node role from the working directory.
- With a named task, return the responsible operator, the first safe question and a static help path. Presence of source files cannot prove prerequisites, healthy hosts or authority.
- With `--here`, check only the two protected local notes through the existing guide inspector. A missing or mismatched guide requires an owner. A matching guide records intent. It is never a runtime check, proof of membership or permission to change that machine.
- With `--result -`, interpret one small document. Keep input separate from current state. Reduce it to typed advice, without names, credentials, operational identifiers, amounts or arbitrary output. Recognize only documented envelopes. Keep the health, freshness, authorship and trust of the sender unknown. No input selects an executable action. The protocol can point to an existing command's help, without running it.

A worker is observed independently of the Coolify team. Its status cannot prove panel registration or backup coverage, even at READY. A Mini report can contain one member's partial journal when the peer was unavailable. Keep that distinction visible. A pending phase is a reason to check state, never a retry instruction. Only treat fields present in a supported result as a statement by its sender.

Use separate roles for the application owner, administrator, controller reader, authorized maintenance agent and external network operator. Keep the main service and a deployment worker under one Coolify. A dedicated ingress remains outside its deployment inventory. An externally managed pair is still an observer. Neither a fresh receipt nor a move between CLI releases changes any of those owners.

An absent environment marker stays unknown. The reader only reports an explicit distinction between a rehearsal and an actual deployment when the supported source format makes one. Even that distinction comes from the supplied file.

## Consequences

Agents can orient themselves with no private state or network. They still need a current check by the right operator before a decision. The advisory channel cannot sign requests, approve a plan, override a reservation or recover service. The skill, CLI and existing files can help a client find the notes. They cannot force an unrelated client to read them. A moving application, isolated restore or optional authority has its own prerequisites and failure limits. Evidence applies to the specific tested profile.
