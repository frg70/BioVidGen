import type { CribaQuestion } from '../contracts/criba';

export interface Routed {
  question: CribaQuestion;
  arg?: string;
}

const fold = (s: string) =>
  s
    .normalize('NFKD')
    .replace(/\p{M}/gu, '')
    .toLowerCase();

// First match wins: CITED_BY comes before BUILDS_ON ("citan" contains "cita"). Cues are accent-free, lower case.
const RULES: [CribaQuestion, RegExp][] = [
  ['CONNECTIONS', /conexion|conecta|mis articulos|biblioteca|connection/],
  ['CITED_BY', /lo citan|le citan|citado por|quien(es)? (lo )?cita|cited by|who cites|citing/],
  ['BUILDS_ON', /se basa|se apoya|basado en|referencias|cita[ns]? (el|al|a)|builds? on|cites|references/],
  ['RELATED', /relacionad|parecid|similar|related/],
  ['FIELD', /\bcampo\b|\barea\b|disciplina|\bfield\b|\btopic\b/],
  ['DESIGN', /dise[n]o|tipo de estudio|tipo de investigacion|\bdesign\b|study type|kind of study/],
  ['SAMPLE', /muestra|participante|pacientes|cuant[oa]s|sujetos|\bsample\b|participants|how many/],
  ['STATISTICS', /estadistic|prueba|analisis|regresion|statistic|analysis|regression/],
  ['COI', /conflict|financ|patrocin|fondos|interes|funding|funded|sponsor/],
  ['LIMITATIONS', /limitac|limitation|debilidad|sesgo|\bbias\b|weakness/],
  ['ASSUMED', /conocimiento previo|necesito saber|antes de leer|supone|asume|prerrequisit|prerequisit|background|assume/],
  ['GAP', /hueco|vacio|laguna|no se sabe|\bgap\b|unknown/],
  ['AIM', /objetivo|proposito|se propus|hipotesis|\baim\b|objective|purpose|hypothes/],
  ['CONTRIBUTION', /aporta|contribu|hallazgo|que encontr|novedad|contribution|finding|what.*(new|add)/],
];

const ACRONYM_CUE = /significa|siglas|quiere decir|stands? for|\bmean/;
const ACRONYM = /\b([A-Za-z]*[A-Z][A-Za-z0-9-]*[A-Z0-9][A-Za-z0-9-]*)\b/u;
const QUOTED = /["«“']([^"»”']{2,100})["»”']/u;
const STOP = new Set(
  (
    'sobre como cuando donde para porque entre desde hasta tiene tienen hablan habla dice dicen esta este estos estas ' +
    'articulo estudio busca buscar menciona mencionan what does about where which there their paper study mention'
  ).split(' '),
);

/**
 * VW1 question box: the student's own words → one of the criba questions the paper graph answers (KG1).
 * Deterministic and local; free-form answers by a model come with ADR-0013. Null when nothing can be asked.
 */
export function routeQuestion(text: string): Routed | null {
  const raw = text.trim().slice(0, 300);
  if (!raw) return null;
  const quoted = QUOTED.exec(raw)?.[1]?.trim();
  if (quoted) return { question: 'MENTIONS', arg: quoted };
  const folded = fold(raw);
  if (ACRONYM_CUE.test(folded)) {
    const acronym = ACRONYM.exec(raw)?.[1];
    if (acronym) return { question: 'ABBREVIATION', arg: acronym.slice(0, 100) };
  }
  for (const [question, cue] of RULES) if (cue.test(folded)) return { question };
  const words = raw.match(/[\p{L}\p{N}-]{4,}/gu) ?? [];
  const term = words.filter((w) => !STOP.has(fold(w))).sort((a, b) => b.length - a.length)[0];
  return term ? { question: 'MENTIONS', arg: term.slice(0, 100) } : null;
}
