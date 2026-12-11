import { render } from 'preact';
import './styles.css';
import { t } from '../../src/core/i18n';
import { browser } from 'wxt/browser';
import { AI_SUMMARIES_KEY, createDefaultBackendClient, type BackendResult } from '../../src/backend/client';
import { openDb, requestPersistence } from '../../src/core/db/index';
import { createLogger, createMemorySink, type LogSink } from '../../src/core/log';
import type { Env } from '../../src/core/diagnostics';
import { Diagnostics } from './diagnostics';
import { createDbLogSink } from '../../src/core/log-sink';
import { createMessaging, type RuntimeLike } from '../../src/core/messaging';
import { err, ok } from '../../src/core/result';
import { GetPageContext, PaperDetected } from '../../src/detect/messages';
import { GetPageText } from '../../src/text/messages';
import { createPanelTracker, type PanelState, type TabsLike } from '../../src/detect/panel-tracker';
import { newRunId } from '../../src/core/runid';
import { BackendStatus, type BackendView } from './backend';
import { PaperView, type Check, type Forget, type Lookup } from './paper';
import type { Ask } from './criba';
import type { Summarise } from './summary';

// Composition root. IndexedDB failure falls back to memory-only logging (SVC0 plan §7);
// the banner for that state belongs to VW1.
const root = document.getElementById('app');
const TOKEN_KEY = 'backendToken'; // a secret (rule 2): chrome.storage.local only
const backend = createDefaultBackendClient({
  get: async () => (await browser.storage.local.get(TOKEN_KEY))[TOKEN_KEY],
  set: (token) => browser.storage.local.set({ [TOKEN_KEY]: token }),
});

let panel: PanelState = { tabId: null, page: null, navigation: 0 };
let backendView: BackendView = 'checking';
let studentActed = false;
let actions: { onEnterDoi: (raw: string) => boolean; onClearDoi: () => void } = { onEnterDoi: () => false, onClearDoi: () => undefined };
let backendActions: { onRetry: () => void; onPair: (token: string) => void } = { onRetry: () => undefined, onPair: () => undefined };
let lookupArticle: Lookup | null = null; // one function for the panel's life, so the header asks once per DOI
let checkStatus: Check | null = null;
let askCriba: Ask | null = null;
let summarise: Summarise | null = null;
let forgetPaper: Forget | null = null;
let logSink: LogSink | null = null; // VW5 reads it; set at boot
const env = (): Env => ({
  extension: browser.runtime.getManifest().version,
  browser: (navigator.userAgent.match(/Chrom(?:e|ium)\/[\d.]+/) ?? ['unknown'])[0],
  backend: backendView,
});
function draw() {
  if (!root) return;
  const connected = backendView === 'paired' || backendView === 'checking';
  const backendStatus = <BackendStatus view={backendView} extensionId={browser.runtime.id} moveFocus={studentActed} {...backendActions} />;
  render(
    <PaperView state={panel} {...actions} lookup={backendView === 'paired' ? lookupArticle : null} check={backendView === 'paired' ? checkStatus : null} ask={backendView === 'paired' ? askCriba : null} summarise={backendView === 'paired' ? summarise : null} forget={backendView === 'paired' ? forgetPaper : null}
      connection={connected ? backendStatus : <p class="connection" data-state="off">{t('backendNotConnected')}</p>}
      notice={connected ? null : backendStatus}
    >
      {logSink ? <Diagnostics logs={logSink.list} env={env} /> : null}
    </PaperView>,
    root,
  );
}
draw();

async function boot() {
  const db = await openDb();
  if (db.ok) await requestPersistence();
  logSink = db.ok ? createDbLogSink(db.value) : createMemorySink();
  const log = createLogger(logSink);

  const showBackend = async (op: string, call: (runId: ReturnType<typeof newRunId>) => Promise<BackendResult>) => {
    const runId = newRunId();
    const result = await log.op(runId, op, () => call(runId));
    backendView = result.ok ? 'paired' : result.code;
    draw();
  };
  const messaging = createMessaging(browser.runtime as unknown as RuntimeLike, {
    tabs: { sendMessage: (tabId, message) => browser.tabs.sendMessage(tabId, message) },
  });
  lookupArticle = (doi) => {
    const runId = newRunId();
    return log.op(runId, 'OP3.lookup', () => backend.article(doi, runId));
  };
  checkStatus = (doi) => {
    const runId = newRunId();
    return log.op(runId, 'OP12.check', () => backend.statusCheck(doi, runId));
  };
  // OP4 (D40): the first question about the detected paper sends the page's visible text to the backend, once per
  // tab and DOI, so answers come from the full text. A typed DOI may not be this page's paper: nothing is sent.
  const readPage = async (tabId: number, url: string) => {
    const read = await messaging.sendToTab(GetPageText, tabId, {});
    if (!read.ok) return read;
    // The tab may have moved on since detection: text from another address is not this paper's.
    return read.value.url === url ? ok(read.value.text) : err('PAGE_CHANGED' as const);
  };
  const sent = new Map<string, Promise<unknown>>();
  const sendText = (doi: string): Promise<unknown> => {
    const page = panel.page;
    if (panel.tabId === null || page?.kind !== 'article' || page.doi !== doi || page.doiSource === 'manual') return Promise.resolve();
    const key = `${panel.tabId}|${page.url}|${doi}`;
    const pending = sent.get(key);
    if (pending) return pending;
    const tabId = panel.tabId;
    const runId = newRunId();
    const sending = log.op(runId, 'OP4.text', async () => {
      const read = await readPage(tabId, page.url);
      return read.ok ? backend.text(doi, read.value, runId) : read;
    });
    sent.set(key, sending);
    void sending.then((r) => r.ok || sent.delete(key)); // a failed send is tried again at the next question
    return sending;
  };
  forgetPaper = async (doi) => {
    const runId = newRunId();
    const done = await log.op(runId, 'KG1.forget', () => backend.forget(doi, runId));
    // The backend no longer has this paper's text: the next question sends it again.
    if (done.ok) for (const key of [...sent.keys()]) if (key.endsWith(`|${doi}`)) sent.delete(key);
    return done;
  };
  askCriba = async (doi, question, arg) => {
    await sendText(doi); // a failure leaves the abstract-only graph in place: the answer says so
    const runId = newRunId();
    if (question === 'FREE') return log.op(runId, 'KGQ.ask', () => backend.askFree(doi, arg ?? '', runId)); // ADR-0013
    return log.op(runId, 'KG1.criba', () => backend.criba(doi, question, runId, arg));
  };
  // OP5 (P0 stub) → OP5V: only the detected page's own paper; a typed DOI may not be this page's (rule 1, D40).
  summarise = {
    run: async (doi) => {
      const page = panel.page;
      const tabId = panel.tabId;
      if (tabId === null || page?.kind !== 'article' || page.doi !== doi || page.doiSource === 'manual') return err('NOT_THIS_PAGE');
      const runId = newRunId();
      return log.op(runId, 'OP5.summary', async () => {
        const read = await readPage(tabId, page.url);
        if (!read.ok) return read;
        const ai = (await browser.storage.local.get(AI_SUMMARIES_KEY))[AI_SUMMARIES_KEY] === true; // ADR-0008: off by default
        return backend.summary(doi, read.value, runId, ai);
      });
    },
    sources: async (doi) => {
      const [lookup, check] = [lookupArticle, checkStatus];
      if (!lookup || !check) return { article: null, status: null };
      const [article, status] = await Promise.all([lookup(doi), check(doi)]);
      return { article: article.ok ? article.value.article : null, status: status.ok ? status.value : null };
    },
    exported: (outcome) => {
      const runId = newRunId();
      void log.op(runId, `OP13.export.default.${outcome}`, async () => (outcome === 'NO_STATUS' ? err('NO_STATUS') : ok(undefined)));
    },
  };
  // ADR-0014 B: with no token, or one the backend no longer accepts, the panel asks the backend to pair it. If the
  // backend refuses (BIOVIDGEN_PAIRING=manual), the pairing card shows as before.
  const checkOrPair = async (runId: ReturnType<typeof newRunId>): Promise<BackendResult> => {
    const now = await backend.check(runId);
    if (now.ok || (now.code !== 'UNPAIRED' && now.code !== 'TOKEN_REJECTED')) return now;
    const paired = await backend.autoPair(runId);
    return paired.ok ? paired : now;
  };
  backendActions = {
    onRetry: () => {
      studentActed = true;
      backendView = 'checking';
      draw();
      void showBackend('backend.check', checkOrPair);
    },
    onPair: (token) => void showBackend('backend.pair', (runId) => backend.pair(token, runId)),
  };
  void showBackend('backend.check', checkOrPair);

  const tabs: TabsLike = {
    activeTabId: async () => (await browser.tabs.query({ active: true, currentWindow: true }))[0]?.id,
    onActivated: browser.tabs.onActivated,
    onUpdated: browser.tabs.onUpdated as unknown as TabsLike['onUpdated'],
  };
  const { id: windowId } = await browser.windows.getCurrent();
  const tracker = createPanelTracker({
    tabs,
    windowId: windowId ?? -1,
    request: (tabId) => messaging.sendToTab(GetPageContext, tabId, {}),
    log,
    onChange: (state) => {
      panel = state;
      draw();
    },
  });
  actions = { onEnterDoi: (raw) => tracker.enterDoi(raw), onClearDoi: () => tracker.clearManual() };
  messaging.handle(
    PaperDetected,
    async (detection, sender) => {
      if (sender.tab?.id === undefined) return err('FORBIDDEN_SENDER');
      tracker.accept(detection, sender.tab.id); // a tab that is not the active one is ignored, not an error (OP1-SEC-04)
      return ok({});
    },
    { allow: 'content' },
  );
  draw();
  await tracker.start();
}
void boot();
