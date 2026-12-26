// svctest_battery.js — core decoder regression battery (rebuilt 2026-12-26
// after the per-piece NFT harnesses were lost to scratch pruning; committed
// so this never happens again). Covers:
//   - poc/fixtures (SV-0001 static + fountain frames, bit-exact vs meta)
//   - poc/nft/*.rgba (emberlong x2, genesis-001, night-districts 12-15):
//     decode -> stream solve -> sig VALID -> issuer match -> cert piece check
// RE-RUN with the full battery after ANY docs/js/decoder.js change.
// Run: node poc/js_tests/svctest_battery.js   (from anywhere)
const path = require('path');
const fs = require('fs');
const REPO = path.resolve(__dirname, '..', '..');
const SVDec = require(path.join(REPO, 'docs/js/decoder.js'));

let pass = 0, fail = 0;
function ok(cond, name){ if (cond) pass++; else { fail++; console.log('FAIL: ' + name); } }
function bitsToHex(bits){
  const out = Buffer.alloc(Math.ceil(bits.length / 8));
  for (let i = 0; i < bits.length; i++) if (bits[i]) out[i >> 3] |= 0x80 >> (i & 7);
  return out.slice(0, bits.length >> 3).toString('hex');
}
function rgba(f, w, h){ return new Uint8Array(fs.readFileSync(f)); }

// ---------- SV-0001 fixtures ----------
const fm = JSON.parse(fs.readFileSync(path.join(REPO, 'poc/fixtures/meta.json'), 'utf8'));
for (const c of fm.fixtures){
  const data = rgba(path.join(REPO, 'poc/fixtures', c.file), c.width, c.height);
  const bits = SVDec.decodeImageData(data, c.width, c.height);
  ok(bits !== null && bitsToHex(bits) === c.expect_bits_hex, `sv0001 ${c.file}: bit-exact`);
}
{
  const sc = new SVDec.StreamScanner(fm.fountain.authority_pubkey || null);
  let solved = null;
  for (const f of fm.fountain.frames){
    const data = rgba(path.join(REPO, 'poc/fixtures', f.file), f.width, f.height);
    const bits = SVDec.decodeImageData(data, f.width, f.height);
    ok(bits !== null && bitsToHex(bits) === f.expect_bits_hex, `sv0001 fountain ${f.file}: bit-exact`);
    if (bits && !solved) solved = sc.feedBits(bits);
  }
  ok(solved !== null, 'sv0001 fountain: stream solves across frames');
}

// ---------- NFT pieces ----------
const NFT = path.join(REPO, 'poc/nft');
const nftCases = [
  {rgba: 'emberlong-legendary.rgba', json: 'emberlong.json',        piece: null},
  {rgba: 'emberlong-standard.rgba',  json: 'emberlong.json',        piece: null},
  {rgba: 'genesis-001-code.rgba',    json: 'genesis-001-cert.json', piece: null},
  {rgba: 'night-districts-12.rgba',  json: 'night-districts-12.json', piece: 12},
  {rgba: 'night-districts-13.rgba',  json: 'night-districts-13.json', piece: 13},
  {rgba: 'night-districts-14.rgba',  json: 'night-districts-14.json', piece: 14},
  {rgba: 'night-districts-15.rgba',  json: 'night-districts-15.json', piece: 15},
];
for (const c of nftCases){
  const meta = JSON.parse(fs.readFileSync(path.join(NFT, c.json), 'utf8'));
  const issuer = meta.artist_pubkey || meta.issuer_pub || meta.authority_pubkey;
  const data = rgba(path.join(NFT, c.rgba), 1024, 1024);
  const bits = SVDec.decodeImageData(data, 1024, 1024);
  ok(bits !== null, `nft ${c.rgba}: decode non-null`);
  if (!bits) continue;
  const sc = new SVDec.StreamScanner([issuer]);        // FRESH per decode
  const res = sc.feedBits(bits);
  ok(res !== null && res.sig === 'valid' && res.issuer === issuer,
     `nft ${c.rgba}: solve + sig VALID + issuer match`);
  if (res && c.piece !== null){
    let cert = null;
    try { cert = JSON.parse(Buffer.from(res.env.payload).toString('utf8')); } catch (e) {}
    ok(cert && cert.piece === c.piece, `nft ${c.rgba}: cert piece == ${c.piece}`);
  }
}

console.log(`${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
