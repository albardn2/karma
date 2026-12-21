/* eslint-env node */
// Sends a build that is already on App Store Connect to Apple's review, through
// the App Store Connect API. `eas submit` stops at TestFlight, so this does the
// rest. Used by .github/workflows/publish-app-store.yml. Node built-ins only.
const crypto = require('crypto');
const fs = require('fs');

const API = 'https://api.appstoreconnect.apple.com';
const EDITABLE = ['PREPARE_FOR_SUBMISSION', 'DEVELOPER_REJECTED', 'REJECTED', 'METADATA_REJECTED', 'INVALID_BINARY'];
const DONE = ['READY_FOR_DISTRIBUTION', 'REPLACED_WITH_NEW_VERSION', 'PROCESSING_FOR_DISTRIBUTION',
  'PENDING_DEVELOPER_RELEASE', 'PENDING_APPLE_RELEASE', 'ACCEPTED'];

function makeToken({ keyId, issuerId, privateKey }) {
  const b64 = (v) => Buffer.from(JSON.stringify(v)).toString('base64url');
  const now = Math.floor(Date.now() / 1000);
  const head = b64({ alg: 'ES256', kid: keyId, typ: 'JWT' });
  // Apple refuses tokens that live longer than 20 minutes
  const body = b64({ iss: issuerId, iat: now, exp: now + 600, aud: 'appstoreconnect-v1' });
  const signature = crypto.sign('sha256', Buffer.from(`${head}.${body}`), { key: privateKey, dsaEncoding: 'ieee-p1363' });
  return `${head}.${body}.${signature.toString('base64url')}`;
}

function makeClient(credentials) {
  return async (method, path, data) => {
    // a new token each time: waiting for Apple to process a build can outlast one
    const res = await fetch(API + path, {
      method,
      headers: { Authorization: `Bearer ${makeToken(credentials)}`, 'Content-Type': 'application/json' },
      body: data ? JSON.stringify({ data }) : undefined,
    });
    const text = await res.text();
    if (res.ok) return text ? JSON.parse(text) : {};
    let errors = [];
    try { errors = JSON.parse(text).errors || []; } catch { /* not JSON */ }
    // what is actually missing (a screenshot, a note) sits in associatedErrors
    const all = errors.flatMap((e) => [e, ...Object.values(e.meta?.associatedErrors || {}).flat()]);
    const why = all.map((e) => e.detail || e.title).join(' | ') || text.slice(0, 300);
    const hint = res.status === 401 || res.status === 403
      ? ' (the App Store Connect API key needs the App Manager or Admin role)' : '';
    throw new Error(`Apple answered ${res.status} to ${method} ${path.split('?')[0]}: ${why}${hint}`);
  };
}

async function release(options) {
  const {
    api, appId, version, buildNumber, notesEn, notesAr, releaseType, checkOnly,
    log = console.log, sleep = (ms) => new Promise((r) => setTimeout(r, ms)), maxPolls = 60,
  } = options;

  const { data: versions } = await api('GET', `/v1/apps/${appId}/appStoreVersions?filter[platform]=IOS&limit=50`);
  const stateOf = (v) => v.attributes.appVersionState;
  let target = versions.find((v) => v.attributes.versionString === version);
  if (target && DONE.includes(stateOf(target))) {
    throw new Error(`Version ${version} is already approved or live, and Apple accepts a version number once. `
      + 'Raise expo.version in expo_app/app.json, build again, then rerun this.');
  }
  if (target && ![...EDITABLE, 'READY_FOR_REVIEW'].includes(stateOf(target))) {
    throw new Error(`Version ${version} is ${stateOf(target)} at Apple, so it cannot be changed now.`);
  }
  // Apple allows one unreleased version at a time; someone may be preparing this one
  const other = versions.find((v) => v !== target && !DONE.includes(stateOf(v)));
  if (other) {
    throw new Error(`Version ${other.attributes.versionString} is already open (${stateOf(other)}). `
      + 'Finish or remove it in App Store Connect first.');
  }

  const { data: submissions } = await api('GET', `/v1/reviewSubmissions?filter[app]=${appId}&filter[platform]=IOS`
    + '&filter[state]=READY_FOR_REVIEW,WAITING_FOR_REVIEW,IN_REVIEW,UNRESOLVED_ISSUES,CANCELING&limit=10');
  const busy = submissions.find((s) => s.attributes.state !== 'READY_FOR_REVIEW');
  if (busy) {
    throw new Error(`Another submission is ${busy.attributes.state} at Apple. Finish it in App Store Connect first.`);
  }

  const findBuild = async () => (await api('GET', `/v1/builds?filter[app]=${appId}`
    + `&filter[version]=${encodeURIComponent(buildNumber)}&filter[preReleaseVersion.version]=${encodeURIComponent(version)}`
    + '&filter[preReleaseVersion.platform]=IOS&limit=1')).data[0];
  let build = await findBuild();
  if (!checkOnly) {
    for (let i = 0; i < maxPolls && (!build || build.attributes.processingState === 'PROCESSING'); i += 1) {
      log(build ? 'Apple is still processing the build...' : 'Waiting for the build to appear at Apple...');
      await sleep(30000);
      build = await findBuild();
    }
  }
  if (!build) throw new Error(`Build ${version} (${buildNumber}) is not on App Store Connect. Was it uploaded to TestFlight?`);
  if (build.attributes.processingState !== 'VALID') {
    throw new Error(`Build ${version} (${buildNumber}) is ${build.attributes.processingState} at Apple.`);
  }
  log(`Build ${version} (${buildNumber}) is ready at Apple.`);
  if (checkOnly) {
    log('Check only: nothing was changed or submitted.');
    return 'checked';
  }

  if (target && stateOf(target) === 'READY_FOR_REVIEW') {
    // an earlier run stopped just before submitting; the version is locked now
    const attached = (await api('GET', `/v1/appStoreVersions/${target.id}/build`)).data;
    if (attached?.id !== build.id) {
      throw new Error(`Version ${version} is waiting to be submitted with a different build. Remove it from the submission in App Store Connect first.`);
    }
  } else {
    if (!target) {
      target = (await api('POST', '/v1/appStoreVersions', {
        type: 'appStoreVersions',
        attributes: { platform: 'IOS', versionString: version, releaseType },
        relationships: { app: { data: { type: 'apps', id: appId } } },
      })).data;
      log(`Created version ${version}.`);
    } else {
      await api('PATCH', `/v1/appStoreVersions/${target.id}`, { type: 'appStoreVersions', id: target.id, attributes: { releaseType } });
    }
    await api('PATCH', `/v1/appStoreVersions/${target.id}/relationships/build`, { type: 'builds', id: build.id });
    const { data: locales } = await api('GET', `/v1/appStoreVersions/${target.id}/appStoreVersionLocalizations?limit=50`);
    for (const l of locales) {
      const whatsNew = l.attributes.locale.startsWith('ar') ? notesAr : notesEn;
      await api('PATCH', `/v1/appStoreVersionLocalizations/${l.id}`, { type: 'appStoreVersionLocalizations', id: l.id, attributes: { whatsNew } });
    }
    log(`Attached the build and set the release notes (${locales.map((l) => l.attributes.locale).join(', ')}).`);
  }

  let submission = submissions[0];
  let added = false;
  if (submission) {
    const { data: items } = await api('GET', `/v1/reviewSubmissions/${submission.id}/items?include=appStoreVersion&limit=50`);
    const active = items.filter((i) => i.attributes?.state !== 'REMOVED');
    added = active.some((i) => i.relationships?.appStoreVersion?.data?.id === target.id);
    // submitting would send these too, and nobody asked for that
    if (active.length > (added ? 1 : 0)) {
      throw new Error('An unsent submission in App Store Connect holds other items. Send or remove them there first.');
    }
  } else {
    submission = (await api('POST', '/v1/reviewSubmissions', {
      type: 'reviewSubmissions',
      attributes: { platform: 'IOS' },
      relationships: { app: { data: { type: 'apps', id: appId } } },
    })).data;
  }
  if (!added) {
    await api('POST', '/v1/reviewSubmissionItems', {
      type: 'reviewSubmissionItems',
      relationships: {
        reviewSubmission: { data: { type: 'reviewSubmissions', id: submission.id } },
        appStoreVersion: { data: { type: 'appStoreVersions', id: target.id } },
      },
    });
  }
  // Apple takes a moment to mark the version ready, and refuses to submit before
  for (let i = 0; i < 20; i += 1) {
    const { data } = await api('GET', `/v1/appStoreVersions/${target.id}`);
    if (stateOf(data) === 'READY_FOR_REVIEW') break;
    await sleep(15000);
  }
  const sent = await api('PATCH', `/v1/reviewSubmissions/${submission.id}`, {
    type: 'reviewSubmissions', id: submission.id, attributes: { submitted: true },
  });
  log(`Submitted version ${version} (${buildNumber}) for review: ${sent.data.attributes.state}.`);
  return 'submitted';
}

module.exports = { release, makeToken, makeClient };

if (require.main === module) {
  const env = process.env;
  release({
    api: makeClient({
      keyId: env.APPLE_API_KEY_ID,
      issuerId: env.APPLE_API_ISSUER_ID,
      privateKey: fs.readFileSync(env.APPLE_API_KEY_PATH, 'utf8'),
    }),
    appId: env.APP_ID,
    version: env.APP_VERSION,
    buildNumber: env.BUILD_NUMBER,
    notesEn: env.NOTES_EN,
    notesAr: env.NOTES_AR,
    releaseType: env.RELEASE === 'manual' ? 'MANUAL' : 'AFTER_APPROVAL',
    checkOnly: env.CHECK_ONLY === 'true',
  }).catch((e) => {
    console.log(`::error::${e.message.replace(/\r?\n/g, ' ')}`);
    process.exit(1);
  });
}
