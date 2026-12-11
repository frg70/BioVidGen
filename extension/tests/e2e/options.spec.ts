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
  await expect(options.getByRole('region', { name: 'Borrar datos de la extensión' }).getByRole('status')).toHaveText('Datos de la extensión borrados.');
  const gone = await serviceWorker.evaluate(async () => {
    const chrome = (globalThis as unknown as { chrome: { storage: { local: { get(k: string): Promise<Record<string, unknown>> } } } }).chrome;
    return (await chrome.storage.local.get('backendToken')).backendToken;
  });
  expect(gone).toBeUndefined();
});

test('OP5-SEC-10 OP5-SEC-12 options: the OpenRouter key is saved only after the acknowledgement, goes to the local backend, and never stays in the extension', async ({
  context,
  extensionId,
  serviceWorker,
  backend,
}) => {
  backend.state = 'on';
  backend.token = 'e'.repeat(64);
  await serviceWorker.evaluate(async (token) => {
    const chrome = (globalThis as unknown as { chrome: { storage: { local: { set(items: object): Promise<void> } } } }).chrome;
    await chrome.storage.local.set({ backendToken: token });
  }, backend.token);
  const key = `sk-or-v1-${'c'.repeat(64)}`;
  const options = await context.newPage();
  await options.goto(`chrome-extension://${extensionId}/options.html`);
  const section = options.getByRole('region', { name: 'Proveedor de IA' });
  await section.getByLabel('Clave de OpenRouter').fill(key);
  const save = section.getByRole('button', { name: 'Guardar clave' });
  await expect(save).toBeDisabled(); // not before the acknowledgement
  await section.getByLabel(/Entiendo que, al resumir/).check();
  await save.click();
  await expect(section.getByRole('status')).toHaveText('Clave guardada.');
  await expect(section.getByRole('button', { name: 'Quitar clave' })).toBeVisible();
  expect(backend.keys).toEqual([{ key, acknowledged: true }]);
  const stored = await serviceWorker.evaluate(async () => {
    const chrome = (globalThis as unknown as { chrome: { storage: { local: { get(k: null): Promise<object> } } } }).chrome;
    return JSON.stringify(await chrome.storage.local.get(null)); // storage.sync is never used (SYS-SEC-12, static check)
  });
  expect(stored).not.toContain(key);
  await section.getByRole('button', { name: 'Quitar clave' }).click();
  await expect(section.getByRole('status')).toHaveText('Clave quitada.');
  await expect(section.getByLabel('Clave de OpenRouter')).toHaveValue('');
});

test('OP5-UNIT-25 options: AI summaries are off by default (ADR-0008); the switch is kept in the extension', async ({ context, extensionId, serviceWorker, backend }) => {
  backend.state = 'on';
  backend.token = 'e'.repeat(64);
  await serviceWorker.evaluate(async (token) => {
    const chrome = (globalThis as unknown as { chrome: { storage: { local: { set(items: object): Promise<void> } } } }).chrome;
    await chrome.storage.local.set({ backendToken: token });
  }, backend.token);
  const options = await context.newPage();
  await options.goto(`chrome-extension://${extensionId}/options.html`);
  const toggle = options.getByRole('region', { name: 'Proveedor de IA' }).getByLabel(/Resúmenes con IA \(experimental\)/);
  await expect(toggle).not.toBeChecked();
  await toggle.check();
  const read = () =>
    serviceWorker.evaluate(async () => {
      const chrome = (globalThis as unknown as { chrome: { storage: { local: { get(k: string): Promise<Record<string, unknown>> } } } }).chrome;
      return (await chrome.storage.local.get('aiSummaries')).aiSummaries;
    });
  await expect.poll(read).toBe(true);
  await options.reload();
  await expect(options.getByLabel(/Resúmenes con IA \(experimental\)/)).toBeChecked();
});
