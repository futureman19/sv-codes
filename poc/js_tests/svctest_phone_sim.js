// Diagnostic harness: run shipping docs/js/decoder.js findAnchors +
// decodeImageData over the phone-sim fixtures. Node, from anywhere.
const path = require('path');
const fs = require('fs');
const REPO = path.resolve(__dirname, '..', '..');
const SVDec = require(path.join(REPO, 'docs/js/decoder.js'));
const DIR = process.env.SV_PHONE_SIM_DIR || (require('os').tmpdir() + '/sv_phone_sim');
const meta = JSON.parse(fs.readFileSync(path.join(DIR, 'meta.json'), 'utf8'));

// StreamScanner needs the inlay demo authority key used by make_sticker.py
// — read it from the inlay fixtures meta (same golden authority).
const inlayMeta = JSON.parse(fs.readFileSync(path.join(REPO, 'poc/fixtures_inlay/meta.json'), 'utf8'));

for (const c of meta.cases) {
  const data = new Uint8Array(fs.readFileSync(path.join(DIR, c.file)));
  let anchors = null, err = null;
  try { anchors = SVDec.findAnchors(data, c.width, c.height); } catch (e) { err = e.message; }
  let bits = null, bitsErr = null;
  try { bits = SVDec.decodeImageData(data, c.width, c.height); } catch (e) { bitsErr = e.message; }
  let solve = 'n/a';
  if (bits) {
    try {
      const sc = new SVDec.StreamScanner(inlayMeta.authority_pubkey);
      const res = sc.feedBits(bits);
      solve = res ? `SOLVED sig=${res.sig} payload="${Buffer.from(res.env.payload).toString('utf8').slice(0, 40)}"` : 'bits but no solve frame 1';
    } catch (e) { solve = 'solve error: ' + e.message; }
  }
  console.log(`${c.file}: anchors=${anchors ? 'FOUND' : 'MISSED'}${err ? ' err=' + err : ''} decode=${bits ? bits.length + ' bits' : 'NULL'}${bitsErr ? ' err=' + bitsErr : ''} ${solve}`);
}
