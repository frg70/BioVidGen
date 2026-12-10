import { z } from 'zod';
import { PageTextSchema } from '../contracts/page-text';
import { defineMessage } from '../core/messaging';

/** Side panel → content script of one tab, when the student first asks about the paper (OP4, D40). */
export const GetPageText = defineMessage('text.getPageText', z.strictObject({}), PageTextSchema);
