import { z } from 'zod';

/**
 * StatusCheck v1, as the backend sends it (backend/src/biovidgen/scholarly/contracts.py; OP12 plan §5, delta D38).
 * There is no "not retracted" value (rule 6): `none_found` means only that the sources marked ok found nothing.
 * Every string here came from OpenAlex or Crossref: render it as text, never as HTML (rule 3).
 */
export const NATURES = ['none_found', 'retraction', 'withdrawal', 'expression_of_concern', 'unclassified', 'reinstatement', 'correction'] as const;
export const NatureSchema = z.enum(NATURES);
export const NoticeNatureSchema = NatureSchema.exclude(['none_found']);
export type Nature = z.infer<typeof NatureSchema>;
export type NoticeNature = z.infer<typeof NoticeNatureSchema>;

const Doi = z.string().min(1).max(256);
const Day = z.string().regex(/^\d{4}-\d{2}-\d{2}$/);

export const NoticeSchema = z.strictObject({
  nature: NoticeNatureSchema,
  crossrefType: z.string().min(1).max(60).nullable(),
  date: Day.nullable(),
  source: z.enum(['publisher', 'retraction-watch', 'crossref', 'openalex']),
  noticeDoi: Doi.nullable(),
});
export type Notice = z.infer<typeof NoticeSchema>;

export const StatusCheckSchema = z.strictObject({
  doi: Doi,
  checkedAt: z.string(),
  retractionNature: NatureSchema,
  notices: z.array(NoticeSchema).max(50),
  isPreprint: z.boolean(),
  publishedVersionDoi: Doi.nullable(),
  /** A Crossref new_version notice: a retracted paper that was replaced (OP12-UNIT-10). */
  newVersionDoi: Doi.nullable(),
  /** This page is itself a notice about another paper (OP12-UNIT-12). */
  noticeOf: z.strictObject({ doi: Doi, nature: NoticeNatureSchema }).nullable(),
  /** Both sources, always; `ok` says which answered about this very DOI. */
  sources: z.tuple([z.strictObject({ name: z.literal('openalex'), ok: z.boolean() }), z.strictObject({ name: z.literal('crossref'), ok: z.boolean() })]),
  completeness: z.enum(['both_sources', 'openalex_only', 'crossref_only']),
  schemaVersion: z.literal(1),
});
export type StatusCheck = z.infer<typeof StatusCheckSchema>;

/** `stale`: the last good check, shown because this one failed or lost a source. `changedSince`: the previous check's time, when severity rose. */
export const StatusResultSchema = z.strictObject({ check: StatusCheckSchema, stale: z.boolean(), saved: z.boolean(), changedSince: z.string().nullable() });
export type StatusResult = z.infer<typeof StatusResultSchema>;
