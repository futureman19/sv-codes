// svctest_inlay.js — SV-0005 inlay JS decoder harness.
// Decodes poc/fixtures_inlay/*.rgba with docs/js/decoder.js; asserts
// bit-exact equality + full stream decode + signature verify, plus an
// SV-0001 64-grid cross-format regression.
// Run: node poc/js_tests/svctest_inlay.js   (from anywhere)
// RE-RUN with the full decoder battery after ANY docs/js/decoder.js change.
const path = require('path');
const fs = require('fs');
const REPO = path.resolve(__dirname, '..', '..');
const SVDec = require(path.join(REPO, 'docs/js/decoder.js'));

const FIX = path.join(REPO, 'poc/fixtures_inlay');
const meta = JSON.parse(fs.readFileSync(path.join(FIX, 'meta.json'), 'utf8'));

let pass = 0, fail = 0;
function ok(cond, name){ if (cond) pass++; else { fail++; console.log('FAIL: ' + name); } }

function bitsToHex(bits){
  const out = Buffer.alloc(Math.ceil(bits.length / 8));
  for (let i = 0; i < bits.length; i++) if (bits[i]) out[i >> 3] |= 0x80 >> (i & 7);
  return out.slice(0, bits.length >> 3).toString('hex');
}

for (const c of meta.cases){
  const data = new Uint8Array(fs.readFileSync(path.join(FIX, c.file)));
  const bits = SVDec.decodeImageData(data, c.width, c.height);
  ok(bits !== null, `${c.file}: decode non-null`);
  if (!bits) continue;
  ok(bits.length === meta.frame_bits, `${c.file}: bit length ${bits.length} == ${meta.frame_bits}`);
  ok(bitsToHex(bits) === c.expect_bits_hex, `${c.file}: bits exact vs fixture`);
  // FRESH StreamScanner per decode (camera state must never mix)
  const sc = new SVDec.StreamScanner(meta.authority_pubkey);
  const res = sc.feedBits(bits);
  ok(res !== null, `${c.file}: stream solves frame 1`);
  if (res){
    const text = Buffer.from(res.env.payload).toString('utf8');
    ok(text === c.payload && res.sig === 'valid' && res.issuer === meta.authority_pubkey,
       `${c.file}: payload + sig VALID + issuer match`);
  } else fail++;
}

// Cross-format regression: SV-0001 64-grid fixture still decodes through the
// same confidence-scored grid selection (2704 bits).
{
  const m1 = JSON.parse(fs.readFileSync(path.join(REPO, 'poc/fixtures/meta.json'), 'utf8'));
  const f = m1.fixtures.find(x => x.file === 'static_clean.rgba');
  const data = new Uint8Array(fs.readFileSync(path.join(REPO, 'poc/fixtures', f.file)));
  const bits = SVDec.decodeImageData(data, f.width, f.height);
  ok(bits !== null && bits.length === 2704 && bitsToHex(bits) === f.expect_bits_hex,
     'SV-0001 static_clean cross-format regression (2704 bits exact)');
}

console.log(`\n${pass}/${pass + fail} passed` + (fail ? ` — ${fail} FAILED` : ''));
process.exit(fail ? 1 : 0);
