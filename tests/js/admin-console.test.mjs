// Pure helpers of the Admin Console. node tests/js/admin-console.test.mjs
import assert from 'node:assert/strict';
const noop = () => {};
globalThis.localStorage = { getItem: () => null, setItem: noop, removeItem: noop };
globalThis.document = { documentElement: { dataset: {} }, getElementById: () => null, addEventListener: noop, body: { dataset: {} }, createElement: () => ({}) };
globalThis.window = { addEventListener: noop, dispatchEvent: noop, matchMedia: () => ({ matches: false }) };
globalThis.location = { hash: '' }; globalThis.history = { replaceState: noop };
const { actionLabel, initials, PRIORITY, ACTION_LABEL, googleBadge, CHECK_MARK, CHECK_WORD, emailBadge, EMAIL_PRESETS } = await import('../../static/js/admin-console.js');
let n = 0; const t = (name, fn) => { fn(); n++; console.log('ok -', name); };
t('every logged action has a readable label', () => {
  for (const a of ['admin.login', 'admin.password_change', 'user.disable', 'user.enable', 'announcement.create', 'announcement.update', 'announcement.publish', 'announcement.unpublish', 'announcement.delete', 'notification.send', 'ai.key_save', 'ai.model', 'ai.key_test', 'ai.key_remove', 'google.config', 'google.test', 'google.remove']) assert.ok(ACTION_LABEL[a], a);
  assert.equal(actionLabel('user.disable'), 'Deactivated a user account'); assert.equal(actionLabel('some.new_action'), 'some new action');
});
t('avatar initials', () => { assert.equal(initials('Sucheth Dsouza'), 'SD'); assert.equal(initials('root'), 'R'); assert.equal(initials(''), '?'); });
t('priorities map to the three server levels', () => { assert.deepEqual(Object.keys(PRIORITY), ['info', 'warning', 'critical']); assert.equal(PRIORITY.critical[0], 'Urgent'); });
t('google badge reflects whether the SAVED credentials are known to work', () => {
  assert.deepEqual(googleBadge(null), ['Not set up', '']); assert.deepEqual(googleBadge({ clientId: '' }), ['Not set up', '']);
  assert.deepEqual(googleBadge({ clientId: 'x', lastCheck: null }), ['Not tested', 'warn']);
  assert.deepEqual(googleBadge({ clientId: 'x', lastCheck: { ok: true, matchesSaved: false } }), ['Changed since last test', 'warn']);
  assert.deepEqual(googleBadge({ clientId: 'x', lastCheck: { ok: true, matchesSaved: true } }), ['Working', 'pos']);
  assert.deepEqual(googleBadge({ clientId: 'x', lastCheck: { ok: false, matchesSaved: true } }), ['Check failed', 'neg']);
});
t('every check status has a mark and a spoken word', () => { for (const k of ['pass', 'fail', 'warn', 'info', 'skip']) { assert.ok(CHECK_MARK[k]); assert.ok(CHECK_WORD[k]); } });
t('email badge: not set up / not tested / working / failed delivery wins over an older passing test', () => {
  assert.deepEqual(emailBadge({ configured: false }), ['Not set up', 'neg']);
  assert.deepEqual(emailBadge({ configured: true, enabled: false }), ['Reset emails off', 'warn']);
  assert.deepEqual(emailBadge({ configured: true, enabled: true }), ['Not tested', 'warn']);
  assert.deepEqual(emailBadge({ configured: true, enabled: true, lastTest: { ok: true, at: '2026-01-01T00:00:00Z' } }), ['Working', 'pos']);
  assert.deepEqual(emailBadge({ configured: true, enabled: true, lastTest: { ok: true, at: '2026-01-01T00:00:00Z' }, lastSend: { ok: false, at: '2026-02-01T00:00:00Z' } }), ['Last email failed', 'neg']);
  assert.ok(EMAIL_PRESETS.gmail.host === 'smtp.gmail.com' && EMAIL_PRESETS.gmail.port === 587);
});
console.log(`${n} groups passed`); process.exit(0);
