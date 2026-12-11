import { render } from 'preact';
import { useEffect, useRef, useState } from 'preact/hooks';
import { browser } from 'wxt/browser';
import { AI_SUMMARIES_KEY, createDefaultBackendClient, type ProviderInfo } from '../../src/backend/client';
import { clearDb, openDb } from '../../src/core/db/index';
import { t, type MessageKey } from '../../src/core/i18n';
import { newRunId } from '../../src/core/runid';
import { PRIVACY_ROWS } from '../../src/settings/privacy';

/**
 * VW3: what leaves the computer, the AI provider key (D44, D45: OpenRouter, kept by the backend in the OS keychain),
 * and clearing the extension's own data.
 */
const TOKEN_KEY = 'backendToken'; // the pairing token (rule 2): chrome.storage.local only
const backend = createDefaultBackendClient({
  get: async () => (await browser.storage.local.get(TOKEN_KEY))[TOKEN_KEY],
  set: (token) => browser.storage.local.set({ [TOKEN_KEY]: token }),
});
function App() {
  return (
    <main>
      <h1>{t('optionsTitle')}</h1>
      <Privacy />
      <ProviderKey />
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

function ProviderKey() {
  const [info, setInfo] = useState<ProviderInfo | 'off' | null>(null);
  const [key, setKey] = useState('');
  const [ack, setAck] = useState(false);
  const [said, setSaid] = useState<MessageKey | null>(null);
  const [ai, setAi] = useState(false);
  useEffect(() => {
    void browser.storage.local.get(AI_SUMMARIES_KEY).then((got) => setAi(got[AI_SUMMARIES_KEY] === true));
  }, []);
  const toggleAi = (on: boolean) => {
    setAi(on);
    void browser.storage.local.set({ [AI_SUMMARIES_KEY]: on });
  };
  const load = async () => {
    const got = await backend.provider(newRunId());
    setInfo(got.ok ? got.value : 'off');
  };
  useEffect(() => {
    void load();
  }, []);
  const save = async (e: Event) => {
    e.preventDefault();
    const got = await backend.saveKey(key.trim(), ack, newRunId());
    setKey(''); // the key leaves the page as soon as it is sent
    if (got.ok) {
      setSaid('keySaved');
      await load();
    } else setSaid(got.code === 'BAD_KEY' ? 'keyBad' : got.code === 'KEYCHAIN_UNAVAILABLE' ? 'keyKeychain' : 'keyOff');
  };
  const remove = async () => {
    const got = await backend.deleteKey(newRunId());
    setSaid(got.ok ? 'keyRemoved' : 'keyOff');
    await load();
  };
  return (
    <section aria-labelledby="providers-title">
      <h2 id="providers-title">{t('optionsProvidersTitle')}</h2>
      <p>{t('keyIntro')}</p>
      <p>
        <input id="ai-summaries" type="checkbox" checked={ai} onChange={(e) => toggleAi(e.currentTarget.checked)} aria-describedby="ai-summaries-note" />{' '}
        <label for="ai-summaries">{t('aiSummariesLabel')}</label>
      </p>
      <p id="ai-summaries-note">{t('aiSummariesNote')}</p>
      {info === 'off' ? <p>{t('keyNeedsBackend')}</p> : null}
      {info !== null && info !== 'off' && info.keySet ? (
        <p>
          {t('keyIsSet')}{' '}
          <button type="button" onClick={() => void remove()}>
            {t('keyRemove')}
          </button>
        </p>
      ) : null}
      {info !== null && info !== 'off' && !info.keySet ? (
        <form onSubmit={(e) => void save(e)}>
          <p>
            <label for="provider-key">{t('keyLabel')}</label>{' '}
            <input id="provider-key" type="password" autoComplete="off" spellcheck={false} value={key} onInput={(e) => setKey(e.currentTarget.value)} required />
          </p>
          <p>
            <input id="provider-ack" type="checkbox" checked={ack} onChange={(e) => setAck(e.currentTarget.checked)} required />{' '}
            <label for="provider-ack">{t('keyAck')}</label>
          </p>
          <p>
            <button type="submit" disabled={!ack || key.trim() === ''}>
              {t('keySave')}
            </button>{' '}
            <a href="https://openrouter.ai/keys" target="_blank" rel="noreferrer">
              {t('keyWhere')}
            </a>
          </p>
        </form>
      ) : null}
      <p role="status" aria-live="polite">
        {said ? t(said) : ''}
      </p>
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
