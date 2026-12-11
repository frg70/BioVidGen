import { expect, test } from './fixtures';

const TOKEN = 'e'.repeat(64);

test('VW5 diagnostics: a collapsed section lists recent operations, filters them, and copies them without the token', async ({
  context,
  extensionId,
  serviceWorker,
  backend,
}) => {
  backend.state = 'on';
  backend.token = TOKEN;
  await serviceWorker.evaluate(async (token) => {
    const chrome = (globalThis as unknown as { chrome: { storage: { local: { set(items: object): Promise<void> } } } }).chrome;
    await chrome.storage.local.set({ backendToken: token });
  }, TOKEN);
  const panel = await context.newPage();
  await panel.goto(`chrome-extension://${extensionId}/sidepanel.html`);
  await expect(panel.getByRole('status').first()).toHaveText('Conectado a BioVidGen en esta computadora.');

  await panel.getByText('Diagnóstico', { exact: true }).click();
  const table = panel.getByRole('table', { name: /Operaciones recientes/ });
  await expect(table.getByRole('cell', { name: 'backend.check' }).first()).toBeVisible();
  await expect(table.getByRole('columnheader')).toHaveCount(5);

  await panel.getByLabel('Resultado').selectOption('aborted');
  await expect(panel.getByText('Todavía no hay operaciones registradas.')).toBeVisible();
  await panel.getByLabel('Resultado').selectOption('');

  await panel.evaluate(() => {
    const w = window as unknown as { copied: string };
    navigator.clipboard.writeText = async (text: string) => {
      w.copied = text;
    };
  });
  await panel.getByRole('button', { name: 'Copiar diagnóstico' }).click();
  await expect(panel.getByText('Diagnóstico copiado al portapapeles.')).toBeVisible();
  const copied = await panel.evaluate(() => (window as unknown as { copied: string }).copied);
  const parsed = JSON.parse(copied) as { env: { backend: string }; logs: { op: string }[] };
  expect(parsed.env.backend).toBe('paired');
  expect(parsed.logs.some((l) => l.op === 'backend.check')).toBe(true);
  expect(copied).not.toContain(TOKEN);
});
