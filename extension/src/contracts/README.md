# contracts

## Overview

The single source of entity and message schemas (tech-spec-v3 §4.4), written in Zod 4. Every boundary validates against them: messages, backend responses, model output and storage. `contracts` imports no other app module (`MODULE_DEPS.contracts = []`). The registry in `index.ts` is exported as JSON Schema for `eval/` by `npm run schemas`.

## Interface

- `index.ts`: `contracts`, a registry mapping names to schemas: `ArticleText`, `SectionDraft`, `IntroDraft`, `Summary`, `PageContext`, `Article`, `Resolved`, `StatusCheck`, `StatusResult`.
- `json-schema.ts`: `toJsonSchemas(registry)` returns one JSON Schema (draft 2020-12, via `z.toJSONSchema`) per registry entry. It is used by `extension/scripts/export-json-schema.ts`.
- `page-context.ts` (OP1, PageContext v1):
  - constants `DOI_PATTERN`, `DOI_MAX = 256`, `URL_MAX = 2048`, `TITLE_MAX = 1000`, `KEYWORDS_MAX = 50`, `KEYWORD_MAX = 100`, `CANDIDATES_MAX = 5`, `RESULT_IDS_MAX = 200`;
  - enums `PageKindSchema` (`article`, `result_list`, `other`), `DoiSourceSchema` (`meta`, `jsonld`, `url`, `site_rule`, `regex`, `manual`) and `DetectNoteSchema` (`META_CONFLICT`, `URL_MISMATCH`, `DETECT_ERROR`);
  - `DetectedPageSchema` and `PageContextSchema`, which is `DetectedPage` plus `tabId`.
- `pipeline.ts` (OP4 → OP5 → OP5V):
  - `SECTION_NAMES` and `SectionNameSchema`; `SUMMARY_KEYS` and `SummaryKeySchema` (`methodology`, `results`, `conclusions`);
  - `ArticleTextSchema` v1; `SectionDraftSchema` (also the model's structured-output schema); `IntroDraftSchema`;
  - `REJECT_REASONS` (`NOT_FOUND`, `QUOTE_TOO_SHORT`, `QUOTE_TOO_LONG`); `SummarySectionSchema` with `status` `verified`, `no_verificado`, `abstract_only` or `failed`; `SummarySchema` v1;
  - `interface ProviderMeta` (`provider`, `modelId`, `promptHash`, `pipelineVersion`).
- `article.ts` (OP3, Article v2 as the backend sends it): `ArticleSchema`, `Article`, `ResolvedSchema` (`{ article, stale, saved }`), `Resolved`.
- `status-check.ts` (OP12, StatusCheck v1 as the backend sends it):
  - `NATURES` and `NatureSchema` (`none_found`, `retraction`, `withdrawal`, `expression_of_concern`, `unclassified`, `reinstatement`, `correction`); `NoticeNatureSchema`;
  - `NoticeSchema`, `StatusCheckSchema`, `StatusResultSchema` (`{ check, stale, saved, changedSince }`), and the matching types.

## Invariants

- Object schemas are `z.strictObject`: unknown keys are rejected.
- Every entity carries a literal `schemaVersion`: PageContext 1, ArticleText 1, Summary 1, Article 2, StatusCheck 1. Within a version only additive changes are allowed (OP5V-TYPE-01). A breaking change is a Type 1 decision (CLAUDE.md "Stop and ask").
- `Article` and `StatusCheck` mirror the backend's Pydantic contracts in `backend/src/biovidgen/scholarly/contracts.py`. Change both sides together.
- **No "not retracted" value (rule 6).** `none_found` means only that the sources marked `ok` found nothing.
- `DetectedPage.doi` is `null` when the page was searched and no DOI was found. It is never `undefined`. The preprint `version` is never part of the DOI. Only the side panel adds `tabId`, taken from Chrome's `sender.tab.id`.
- `SectionDraftSchema` limits (strings up to 2000, at most 5 evidence quotes, at most 20 statistics) bound what an untrusted model can make the extension store (OP5V-SEC-03).
- Every string that arrives in an `Article` or a `StatusCheck` comes from OpenAlex or Crossref. Render it as text, never as HTML (rule 3).
- Zod 4 string `.max()` counts code points, not UTF-16 units.
- Add every new entity schema to the `contracts` registry so `npm run schemas` exports it.

## Side Effects

- None. Schemas and pure functions only. Writing JSON Schema files to `eval/schemas/` is done by `extension/scripts/export-json-schema.ts`, not by this module.

## Verification

- Run from `extension/`: `npm test`. Contracts are exercised by the tests of their consumers, and `SVC0-TYPE-02` (in `extension/tests/scripts/scripts.test.ts`) covers `toJsonSchemas`.
- `npm run typecheck`, `npm run lint`, and `npm run schemas` (regenerates `eval/schemas/`).
