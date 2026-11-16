// svctest_gauntlet.js — decode the SV-0005 phone-sim gauntlet frames with the
// production JS decoder; report per-frame bit errors + stream solve + sig.
// Frames: make_gauntlet_inlay.py (poc venv) -> %TEMP%/sv_gauntlet_inlay
// (override with SV_GAUNTLET_DIR). Expect: every degraded frame solves with
// sig VALID and ZERO bit errors; the glare_kill control must decode null.
// Run: node poc/js_tests/svctest_gauntlet.js
const path = require('path');
const fs = require('fs');
const os = require('os');
const REPO = path.resolve(__dirname, '..', '..');
const SVDec = require(path.join(REPO, 'docs/js/decoder.js'));

const DIR = process.env.SV_GAUNTLET_DIR || path.join(os.tmpdir(), 'sv_gauntlet_inlay');
const meta = JSON.parse(fs.readFileSync(path.join(DIR, 'gauntlet_meta.json'), 'utf8'));

function hexToBits(hex, n){
  const buf = Buffer.from(hex, 'hex');
  const bits = new Uint8Array(n);
  for (let i = 0; i < n; i++) bits[i] = (buf[i >> 3] >> (7 - (i & 7))) & 1;
  return bits;
}
const expect = hexToBits(meta.expect_bits_hex, meta.frame_bits);

let pass = 0, fail = 0, totalErrors = 0;
for (const c of meta.cases){
  const data = new Uint8Array(fs.readFileSync(path.join(DIR, c.file)));
  const bits = SVDec.decodeImageData(data, c.width, c.height);
  if (c.expect_null){
    // control frame: decode MUST fail (anchor physically washed out)
    if (bits === null){ pass++; console.log(`ok    ${c.file.padEnd(16)} decode=null as expected  [${c.note}]`); }
    else { fail++; console.log(`FAIL  ${c.file.padEnd(16)} expected null, got ${bits.length} bits  [${c.note}]`); }
    continue;
  }
  if (!bits || bits.length !== expect.length){
    fail++;
    console.log(`FAIL  ${c.file.padEnd(16)} decode=${bits ? bits.length + ' bits' : 'null'}  [${c.note}]`);
    continue;
  }
  let errs = 0;
  for (let i = 0; i < expect.length; i++) if (bits[i] !== expect[i]) errs++;
  totalErrors += errs;
  const sc = new SVDec.StreamScanner(meta.authority_pubkey);   // FRESH scanner per decode
  let res; try { res = sc.feedBits(bits); } catch (e) { res = null; }
  const text = res ? Buffer.from(res.env.payload).toString('utf8') : '';
  const good = res && text === meta.payload && res.sig === 'valid' && errs === 0;
  good ? pass++ : fail++;
  console.log(`${good ? 'ok  ' : 'FAIL'}  ${c.file.padEnd(16)} biterr=${String(errs).padStart(4)}  sig=${res ? res.sig : '-'}  payload=${JSON.stringify(text)}  [${c.note}]`);
}
console.log(`\n${pass}/${pass + fail} frames as expected; total bit errors = ${totalErrors}`);
process.exit(fail ? 1 : 0);
