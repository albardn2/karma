/** @jest-environment node */
const crypto = require('crypto');
const { release, makeToken, makeClient } = require('../app-store-release');

// A small stand-in for App Store Connect that records every write
function apple({ versions = [], submissions = [], items = [], builds = [['VALID']], attached } = {}) {
  const writes = [];
  let poll = 0;
  const api = async (method, path, data) => {
    if (method !== 'GET') writes.push([method, path, data]);
    if (path.startsWith('/v1/apps/')) return { data: versions };
    if (path.startsWith('/v1/builds')) {
      const [state] = builds[Math.min(poll++, builds.length - 1)];
      return { data: state ? [{ id: 'b1', attributes: { processingState: state } }] : [] };
    }
    if (path.startsWith('/v1/reviewSubmissions?')) return { data: submissions };
    if (path.includes('/items?')) return { data: items };
    if (path.includes('/appStoreVersionLocalizations?')) {
      return { data: ['en-US', 'ar-SA'].map((locale) => ({ id: locale, attributes: { locale } })) };
    }
    if (method === 'GET' && path.endsWith('/build')) return { data: { id: attached } };
    if (method === 'GET') return { data: { id: 'v', attributes: { appVersionState: 'READY_FOR_REVIEW' } } };
    if (method === 'POST' && path === '/v1/appStoreVersions') return { data: { id: 'new' } };
    if (method === 'POST' && path === '/v1/reviewSubmissions') return { data: { id: 's1' } };
    return { data: { id: 'x', attributes: { state: 'WAITING_FOR_REVIEW' } } };
  };
  return { api, writes };
}
const v = (versionString, appVersionState, id = versionString) => ({ id, attributes: { versionString, appVersionState } });
const live = v('1.3.0', 'READY_FOR_DISTRIBUTION');
const run = (a, more = {}) => release({
  api: a.api, appId: '1', version: '1.3.1', buildNumber: '0.60', notesEn: 'EN', notesAr: 'AR',
  releaseType: 'AFTER_APPROVAL', checkOnly: false, log: () => {}, sleep: async () => {}, ...more,
});
const paths = (a) => a.writes.map(([m, p]) => `${m} ${p}`);
const submitted = (a) => a.writes.some(([, , d]) => d.attributes?.submitted === true);

test('a new version is created, filled in and submitted, in that order', async () => {
  const a = apple({ versions: [live] });
  await expect(run(a)).resolves.toBe('submitted');
  expect(paths(a)).toEqual([
    'POST /v1/appStoreVersions',
    'PATCH /v1/appStoreVersions/new/relationships/build',
    'PATCH /v1/appStoreVersionLocalizations/en-US',
    'PATCH /v1/appStoreVersionLocalizations/ar-SA',
    'POST /v1/reviewSubmissions',
    'POST /v1/reviewSubmissionItems',
    'PATCH /v1/reviewSubmissions/s1',
  ]);
  expect(a.writes[0][2].attributes).toEqual({ platform: 'IOS', versionString: '1.3.1', releaseType: 'AFTER_APPROVAL' });
  expect(a.writes[2][2].attributes.whatsNew).toBe('EN');
  expect(a.writes[3][2].attributes.whatsNew).toBe('AR');
  expect(submitted(a)).toBe(true);
});

test('a version already open is reused', async () => {
  const a = apple({ versions: [live, v('1.3.1', 'REJECTED')] });
  await run(a);
  expect(paths(a)[0]).toBe('PATCH /v1/appStoreVersions/1.3.1');
  expect(submitted(a)).toBe(true);
});

test('waits while Apple receives and processes the build', async () => {
  const a = apple({ versions: [live], builds: [[null], ['PROCESSING'], ['VALID']] });
  await expect(run(a)).resolves.toBe('submitted');
});

test('check-only changes nothing', async () => {
  const a = apple({ versions: [live] });
  await expect(run(a, { checkOnly: true })).resolves.toBe('checked');
  expect(a.writes).toEqual([]);
});

test.each([
  ['a live version number', { versions: [live] }, { version: '1.3.0' }, /already approved or live/],
  ['a version in review', { versions: [v('1.3.1', 'IN_REVIEW')] }, {}, /IN_REVIEW/],
  ['another open version', { versions: [live, v('1.4.0', 'PREPARE_FOR_SUBMISSION')] }, {}, /1\.4\.0 is already open/],
  ['another submission', { submissions: [{ id: 's', attributes: { state: 'UNRESOLVED_ISSUES' } }] }, {}, /UNRESOLVED_ISSUES/],
  ['a missing build', { builds: [[null]] }, { maxPolls: 2 }, /not on App Store Connect/],
  ['a broken build', { builds: [['INVALID']] }, {}, /INVALID/],
])('refuses %s without changing anything', async (_name, state, more, message) => {
  const a = apple(state);
  await expect(run(a, more)).rejects.toThrow(message);
  expect(a.writes).toEqual([]);
});

describe('an unsent submission left behind', () => {
  const open = [{ id: 's0', attributes: { state: 'READY_FOR_REVIEW' } }];
  const item = (id) => ({ attributes: { state: 'READY_FOR_REVIEW' }, relationships: { appStoreVersion: { data: id ? { id } : null } } });
  const versions = [live, v('1.3.1', 'READY_FOR_REVIEW')];

  test('is finished by a rerun', async () => {
    const a = apple({ versions, submissions: open, items: [item('1.3.1')], attached: 'b1' });
    await run(a);
    expect(paths(a)).toEqual(['PATCH /v1/reviewSubmissions/s0']);
  });
  test('is refused when it holds a different build', async () => {
    const a = apple({ versions, submissions: open, items: [item('1.3.1')], attached: 'b0' });
    await expect(run(a)).rejects.toThrow(/different build/);
    expect(a.writes).toEqual([]);
  });
  test('is not sent when it holds something else', async () => {
    const a = apple({ versions: [live], submissions: open, items: [item(null)] });
    await expect(run(a)).rejects.toThrow(/other items/);
    expect(submitted(a)).toBe(false);
  });
});

describe('requests', () => {
  const { privateKey, publicKey } = crypto.generateKeyPairSync('ec', { namedCurve: 'P-256' });
  const credentials = { keyId: 'K', issuerId: 'I', privateKey: privateKey.export({ type: 'pkcs8', format: 'pem' }) };
  afterEach(() => jest.restoreAllMocks());

  test('the token verifies and expires within 20 minutes', () => {
    const [h, p, s] = makeToken(credentials).split('.');
    const ok = crypto.verify('sha256', Buffer.from(`${h}.${p}`), { key: publicKey, dsaEncoding: 'ieee-p1363' }, Buffer.from(s, 'base64url'));
    expect(ok).toBe(true);
    const { iat, exp, aud } = JSON.parse(Buffer.from(p, 'base64url'));
    expect(aud).toBe('appstoreconnect-v1');
    expect(exp - iat).toBeLessThanOrEqual(1200);
  });
  test('an Apple error names what is missing', async () => {
    const body = { errors: [{ detail: 'Not ready', meta: { associatedErrors: { '/v1/x': [{ detail: 'A screenshot is missing' }] } } }] };
    jest.spyOn(global, 'fetch').mockResolvedValue({ ok: false, status: 409, text: async () => JSON.stringify(body) });
    await expect(makeClient(credentials)('POST', '/v1/y?z=1', {})).rejects.toThrow('Apple answered 409 to POST /v1/y: Not ready | A screenshot is missing');
  });
});
