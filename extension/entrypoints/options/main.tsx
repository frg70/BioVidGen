import { render } from 'preact';
import { useRef, useState } from 'preact/hooks';
import { browser } from 'wxt/browser';
import { clearDb, openDb } from '../../src/core/db/index';
import { t } from '../../src/core/i18n';
import { PRIVACY_ROWS } from '../../src/settings/privacy';

/**
 * VW3 basic (P0): what leaves the computer, and clearing the extension's own data. Provider cards and keys arrive
 * with OP5 (spikes S1/S5; keys move to the backend keychain, D35).
 */
function App() {
  return (
    <main>
      <h1>{t('optionsTitle')}</h1>
      <Privacy />
      <section aria-labelledby="providers-title">
        <h2 id="providers-title">{t('optionsProvidersTitle')}</h2>
        <p>{t('optionsProvidersLater')}</p>
      </section>
      <ClearData />
    </main>
  );
}

function Privacy() {
  return (
    <section aria-labelledby="privacy-title">
      <h2 id="privacy-title">{t('privacyTitle')}</h2>
      <p>{t('privacyIntro')}</p>
      <table>
        <caption>{t('privacyCaption')}</caption>
        <thead>
          <tr>
            <th scope="col">{t('privacyHost')}</th>
            <th scope="col">{t('privacySends')}</th>
          </tr>
        </thead>
        <tbody>
          {PRIVACY_ROWS.map((r) => (
            <tr key={r.host}>
              <td>
                <code>{r.host}</code>
              </td>
              <td>{t(r.sends)}</td>
            </tr>
          ))}
          <tr>
            <td>{t('privacyLlmHost')}</td>
            <td>{t('privacyLlm')}</td>
          </tr>
        </tbody>
      </table>
      <p>{t('privacyNoTelemetry')}</p>
    </section>
  );
}

function ClearData() {
  const [asking, setAsking] = useState(false);
  const [said, setSaid] = useState('');
  const confirmButton = useRef<HTMLButtonElement>(null);
  const clear = async () => {
    const db = await openDb();
    if (db.ok) await clearDb(db.value);
    await browser.storage.local.clear(); // the pairing token too: the panel asks for it again
    setAsking(false);
    setSaid(t(db.ok ? 'clearDone' : 'clearPartial'));
  };
  return (
    <section aria-labelledby="clear-title">
      <h2 id="clear-title">{t('clearTitle')}</h2>
      <p>{t('clearBackendNote')}</p>
      {asking ? (
        <div role="alertdialog" aria-labelledby="clear-confirm">
          <p id="clear-confirm">{t('clearConfirm')}</p>
          <button type="button" ref={confirmButton} onClick={() => void clear()}>
            {t('clearYes')}
          </button>
          <button type="button" onClick={() => setAsking(false)}>
            {t('clearNo')}
          </button>
        </div>
      ) : (
        <button
          type="button"
          onClick={() => {
            setSaid('');
            setAsking(true);
            queueMicrotask(() => confirmButton.current?.focus());
          }}
        >
          {t('clearButton')}
        </button>
      )}
      <p role="status" aria-live="polite">
        {said}
      </p>
    </section>
  );
}

const root = document.getElementById('app');
if (root) render(<App />, root);
