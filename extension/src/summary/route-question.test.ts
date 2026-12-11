import fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import { CRIBA_QUESTIONS } from '../contracts/criba';
import { routeQuestion } from './route-question';

describe('VW1 question box: typed questions → criba questions (deterministic, until ADR-0013 free-form)', () => {
  it('KGQ routes Spanish and English wording to the fixed question that answers it', () => {
    const cases: [string, string][] = [
      ['¿Qué tipo de estudio es?', 'DESIGN'],
      ['what is the study design', 'DESIGN'],
      ['¿Cuántos pacientes participaron?', 'SAMPLE'],
      ['¿Qué pruebas estadísticas usaron?', 'STATISTICS'],
      ['¿quién lo financió?', 'COI'],
      ['¿Cuál es el objetivo del estudio?', 'AIM'],
      ['¿Qué aporta este artículo?', 'CONTRIBUTION'],
      ['¿Qué limitaciones tiene?', 'LIMITATIONS'],
      ['¿Qué necesito saber antes de leerlo?', 'ASSUMED'],
      ['¿Qué artículos lo citan?', 'CITED_BY'],
      ['¿En qué trabajos se basa?', 'BUILDS_ON'],
      ['artículos parecidos', 'RELATED'],
      ['¿en qué campo está?', 'FIELD'],
      ['¿qué hueco de conocimiento atiende?', 'GAP'],
    ];
    for (const [text, q] of cases) expect(routeQuestion(text)?.question, text).toBe(q);
  });

  it('KGQ an acronym question asks ABBREVIATION with the acronym', () => {
    expect(routeQuestion('¿Qué significa HbA1c?')).toEqual({ question: 'ABBREVIATION', arg: 'HbA1c' });
    expect(routeQuestion('what does RCT stand for')).toEqual({ question: 'ABBREVIATION', arg: 'RCT' });
  });

  it('KGQ anything else searches where the paper mentions its key term; a quoted term wins', () => {
    expect(routeQuestion('¿Hablan de la metformina?')).toEqual({ question: 'MENTIONS', arg: 'metformina' });
    expect(routeQuestion('busca "presión arterial"')).toEqual({ question: 'MENTIONS', arg: 'presión arterial' });
    expect(routeQuestion('¿y eso?')).toBeNull();
    expect(routeQuestion('   ')).toBeNull();
  });

  it('KGQ never throws and only returns known questions with a bounded argument', () => {
    fc.assert(
      fc.property(fc.string({ maxLength: 300 }), (text) => {
        const r = routeQuestion(text);
        if (r === null) return;
        expect(CRIBA_QUESTIONS).toContain(r.question);
        if (r.arg !== undefined) {
          expect(r.arg.length).toBeGreaterThan(0);
          expect(r.arg.length).toBeLessThanOrEqual(100);
        }
      }),
    );
  });
});
