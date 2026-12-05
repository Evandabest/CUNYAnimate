import assert from 'node:assert/strict';
import { test } from 'node:test';
import { mergeSetCookies } from '@cunyanimate/brightspace/cookies';

const host = 'brightspace.cuny.edu';
const now = Date.parse('2026-12-05T00:00:00Z');
const base = [
  { name: 'd2lSessionVal', value: 'old', path: '/', expires: null },
  { name: 'd2lSecureSessionVal', value: 'secure', path: '/', expires: null },
];

test('rotated tenant cookies replace their old values', () => {
  const next = mergeSetCookies(base, ['d2lSessionVal=new; Path=/; HttpOnly; Secure'], host, now);
  assert.deepEqual(next.find(c => c.name === 'd2lSessionVal'), { name: 'd2lSessionVal', value: 'new', path: '/', expires: null });
  assert.equal(next.length, 2);
});

test('max-age and expires set or remove cookies', () => {
  const kept = mergeSetCookies(base, ['extra=1; Max-Age=60; Path=/d2l'], host, now);
  assert.deepEqual(kept.at(-1), { name: 'extra', value: '1', path: '/d2l', expires: now / 1000 + 60 });
  const gone = mergeSetCookies(base, ['d2lSessionVal=; Expires=Thu, 01 Jan 1970 00:00:00 GMT; Path=/'], host, now);
  assert.deepEqual(gone.map(c => c.name), ['d2lSecureSessionVal']);
});

test('unchanged, foreign-domain and malformed cookies change nothing', () => {
  assert.equal(mergeSetCookies(base, ['d2lSessionVal=old; Path=/'], host, now), null);
  assert.equal(mergeSetCookies(base, ['tracker=1; Domain=example.com'], host, now), null);
  assert.equal(mergeSetCookies(base, ['=nameless', 'bad name=1'], host, now), null);
  assert.notEqual(mergeSetCookies(base, ['x=1; Domain=.brightspace.cuny.edu'], host, now), null);
});
