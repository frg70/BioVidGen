import { z } from 'zod';
import { SectionNameSchema } from './pipeline';

/**
 * Criba answer v1, as the backend sends it (backend/src/biovidgen/graph/contracts.py; KG1 plan §4, ADR-0012).
 * Every item says where it comes from: the paper (a verbatim sentence), the landscape (OpenAlex) or background
 * knowledge the paper assumes. No item rates the paper (rule 10). Render every string as text (rule 3).
 */
export const CRIBA_QUESTIONS = [
  'DESIGN',
  'SAMPLE',
  'STATISTICS',
  'COI',
  'GAP',
  'AIM',
  'CONTRIBUTION',
  'LIMITATIONS',
  'ASSUMED',
  'ABBREVIATION',
  'MENTIONS',
  'FIELD',
  'BUILDS_ON',
  'CITED_BY',
  'RELATED',
  'CONNECTIONS',
  'SECTIONS',
  'IDEAS_USED',
  'IDEAS_ADDED',
] as const;
export type CribaQuestion = (typeof CRIBA_QUESTIONS)[number];

const Text = z.string().max(20_000);

export const CribaQuoteSchema = z.strictObject({
  section: SectionNameSchema,
  start: z.number().int().nonnegative(),
  end: z.number().int().nonnegative(),
  text: Text,
});

export const CribaItemSchema = z.strictObject({
  text: Text,
  provenance: z.enum(['paper', 'landscape', 'background']),
  key: z.string().max(300).nullable(),
  quote: CribaQuoteSchema.nullable(),
  source: z
    .strictObject({
      openalexId: z.string().max(40).nullable(),
      doi: z.string().max(256).nullable(),
      year: z.number().int().nullable(),
    })
    .nullable(),
});
export type CribaItem = z.infer<typeof CribaItemSchema>;

export const CribaAnswerSchema = z.strictObject({
  schemaVersion: z.literal(1),
  question: z.enum([...CRIBA_QUESTIONS, 'FREE']), // FREE: a free-form question answered by the model (ADR-0013)
  doi: z.string().min(1).max(256),
  items: z.array(CribaItemSchema).max(200),
  notFound: z.boolean(),
  landscape: z.enum(['ok', 'unavailable']),
  textSource: z.enum(['dom', 'oa_xml', 'pdfjs', 'abstract_only']),
});
export type CribaAnswer = z.infer<typeof CribaAnswerSchema>;
