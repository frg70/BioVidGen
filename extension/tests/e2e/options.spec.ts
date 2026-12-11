import { STATIC_ALLOWED_HOSTS } from '../../src/core/egress';
import { expect, test } from './fixtures';

test('VW3 SYS-SEC-05 options: the privacy table lists every allowed host; clearing asks first, then removes the pairing token', async ({
  context,
  extensionId,
  serviceWorker,
}) => {
  await serviceWorker.evaluate(async () => {
    const chrome = (globalThis as unknown as { chrome: { storage: { local: { set(items: object): Promise<void> } } } }).chrome;
    await chrome.storage.local.set({ backendToken: 'd'.repeat(64) });
  });
  const options = await context.newPage();
  await options.goto(`chrome-extension://${extensionId}/options.html`);

  const table = options.getByRole('table', { name: 'Sitios y lo que reciben' });
  for (const host of STATIC_ALLOWED_HOSTS) await expect(table.getByRole('cell', { name: host, exact: true })).toBeVisible();
  await expect(table.getByRole('row')).toHaveCount(STATIC_ALLOWED_HOSTS.length + 2); // header + the chosen LLM host

  await options.getByRole('button', { name: 'Borrar datos de la extensión' }).click();
  const dialog = options.getByRole('alertdialog');
  await expect(dialog.getByRole('button', { name: 'Sí, borrar' })).toBeFocused();
  await dialog.getByRole('button', { name: 'Cancelar' }).click();
  const kept = await serviceWorker.evaluate(async () => {
    const chrome = (globalThis as unknown as { chrome: { storage: { local: { get(k: string): Promise<Record<string, unknown>> } } } }).chrome;
    return (await chrome.storage.local.get('backendToken')).backendToken;
  });
  expect(kept).toBe('d'.repeat(64));

  await options.getByRole('button', { name: 'Borrar datos de la extensión' }).click();
  await options.getByRole('alertdialog').getByRole('button', { name: 'Sí, borrar' }).click();
  await expect(options.getByRole('status')).toHaveText('Datos de la extensión borrados.');
  const gone = await serviceWorker.evaluate(async () => {
    const chrome = (globalThis as unknown as { chrome: { storage: { local: { get(k: string): Promise<Record<string, unknown>> } } } }).chrome;
    return (await chrome.storage.local.get('backendToken')).backendToken;
  });
  expect(gone).toBeUndefined();
});
