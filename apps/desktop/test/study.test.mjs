import assert from 'node:assert/strict';
import { test } from 'node:test';
import { notesMarkdown } from '../src/shared/desktop.ts';
import { readStudy } from '../src/main/lesson-library.mts';

const notes = {
  kind: 'notes', created_at: '2026-12-05T00:00:00+00:00',
  has_pdf: true,
  content: {
    latex: '\\documentclass{article}',
    title: 'Stacks', summary: 'A stack is LIFO.',
    key_points: [{ text: 'Last in, first out.', document_id: 'doc-1', page: 2 }],
    worked_example: { problem: 'Push 1, 2; pop.', steps: ['Push 1', 'Push 2', 'Pop gives 2'], answer: '2', document_id: 'doc-1', page: 3 },
  },
};

test('notes copy as Markdown with page citations (CA-712)', () => {
  const study = readStudy('notes', notes);
  const markdown = notesMarkdown(study.content, () => 'Lecture 3');
  assert.equal(markdown, [
    '# Stacks', '', 'A stack is LIFO.', '', '## Key points', '', '- Last in, first out. (Lecture 3, p. 2)', '',
    '## Worked example', '', '**Problem:** Push 1, 2; pop. (Lecture 3, p. 3)', '', '1. Push 1', '2. Push 2', '3. Pop gives 2', '',
    '**Answer:** 2', '',
  ].join('\n'));
});

test('readStudy maps quizzes and rejects malformed bodies (CA-712)', () => {
  const quiz = { kind: 'quiz', created_at: 'x', content: { questions: [
    { prompt: 'Which leaves first?', choices: ['1', '2', '3', '4'], answer_index: 1, explanation: 'LIFO.', document_id: 'doc-1', page: 2 },
  ] } };
  assert.equal(readStudy('quiz', quiz).content.questions[0].answerIndex, 1);
  assert.throws(() => readStudy('quiz', { ...quiz, content: { questions: [{ ...quiz.content.questions[0], answer_index: 4 }] } }));
  assert.throws(() => readStudy('notes', quiz));
  assert.throws(() => readStudy('notes', { ...notes, content: { ...notes.content, key_points: [{ text: 'x', document_id: '../x', page: 1 }] } }));
});

test('typeset notes keep their LaTeX and PDF flag (CA-716)', () => {
  const study = readStudy('notes', notes);
  assert.equal(study.hasPdf, true);
  assert.equal(study.content.latex, '\\documentclass{article}');
  const plain = readStudy('notes', { ...notes, has_pdf: undefined, content: { ...notes.content, latex: null } });
  assert.equal(plain.hasPdf, false);
  assert.equal(plain.content.latex, null);
});
