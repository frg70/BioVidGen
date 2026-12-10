import { z } from 'zod';
import { URL_MAX } from '../contracts/page-context';
import { PageTextSchema } from '../contracts/page-text';
import { defineMessage } from '../core/messaging';

/** What the content script read, and from which address: the panel sends it only if it is still the detected page. */
export const PageReadSchema = z.strictObject({ url: z.string().max(URL_MAX), text: PageTextSchema });

/** Side panel → content script of one tab, when the student first asks about the paper (OP4, D40). */
export const GetPageText = defineMessage('text.getPageText', z.strictObject({}), PageReadSchema);
