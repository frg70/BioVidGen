import { z } from 'zod';
import { SectionNameSchema } from './pipeline';

/**
 * OP4 page text (D40), as the content script reads it and `POST /api/v1/text` takes it
 * (backend/src/biovidgen/text/contracts.py). Visible text only, as plain-text blocks in document order;
 * the backend splits it into sections. Never HTML.
 */
export const BLOCK_TAGS = ['h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'li', 'caption', 'figcaption', 'td', 'th', 'dd', 'dt', 'blockquote', 'pre'] as const;
export const MAX_BLOCKS = 20_000;
export const BLOCK_MAX = 50_000;
export const MAX_DOIS = 5;

export const PageBlockSchema = z
  .strictObject({
    tag: z.enum(BLOCK_TAGS),
    level: z.number().int().min(1).max(6).nullable(), // the heading's number; null for other blocks
    text: z.string().max(BLOCK_MAX),
    // KG2: DOIs of the block's doi.org links (a reference list's "View Article"); sent only when there are some.
    dois: z.array(z.string().max(256).regex(/^10\.\d{4,9}\/\S+$/)).max(MAX_DOIS).optional(),
  })
  .refine((b) => b.level === (/^h[1-6]$/.test(b.tag) ? Number(b.tag[1]) : null), 'level must match the tag');
export type PageBlock = z.infer<typeof PageBlockSchema>;

export const PageTextSchema = z.strictObject({
  lang: z.string().max(35).nullable(), // <html lang>
  blocks: z.array(PageBlockSchema).max(MAX_BLOCKS),
});
export type PageText = z.infer<typeof PageTextSchema>;

/** What the backend answers: sizes, never text. */
export const TextSummarySchema = z.strictObject({
  doi: z.string().max(256),
  source: z.enum(['dom', 'abstract_only']),
  usable: z.boolean(),
  truncated: z.boolean(),
  sections: z.partialRecord(SectionNameSchema, z.number().int().nonnegative()),
  missing: z.array(SectionNameSchema),
  graph: z.strictObject({
    doi: z.string(),
    facts: z.number().int().nonnegative(),
    abbreviations: z.array(z.string()),
    landscape: z.enum(['ok', 'unavailable']),
    saved: z.boolean(),
  }),
});
export type TextSummary = z.infer<typeof TextSummarySchema>;
