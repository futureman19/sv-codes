// svctest_mono.js — SV-0006 mono print profile JS decoder harness.
// Decodes poc/fixtures_mono/*.rgba with docs/js/decoder.js; asserts
// bit-exact equality + full stream decode + signature verify, mirror
// rejection, and chromatic cross-format non-interference.
// Run: node poc/js_tests/svctest_mono.js   (from anywhere)
// RE-RUN with the full decoder battery after ANY docs/js/decoder.js change.
const path = require('path');
const fs = require('fs');
const REPO = path.resolve(__dirname, '..', '..');
const SVDec = require(path.join(REPO, 'docs/js/decoder.js'));

const FIX = path.join(REPO, 'poc/fixtures_mono');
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
  ok(bits !== null, `${c.file}: decode non-null (${c.note})`);
  if (!bits) continue;
  ok(bits.length === meta.frame_bits, `${c.file}: bit length ${bits.length} == ${meta.frame_bits}`);
  ok(bitsToHex(bits) === meta.expect_bits_hex, `${c.file}: bits exact vs fixture`);
  const sc = new SVDec.StreamScanner(meta.authority_pubkey);   // FRESH per decode
  const res = sc.feedBits(bits);
  ok(res !== null, `${c.file}: stream solves frame 1`);
  if (res){
    const text = Buffer.from(res.env.payload).toString('utf8');
    ok(text === meta.payload && res.sig === 'valid' && res.issuer === meta.authority_pubkey,
       `${c.file}: payload + sig VALID + issuer match`);
  } else fail++;
}

// negatives: mirrored mono must be rejected by the core-weight check
for (const c of meta.negatives){
  const data = new Uint8Array(fs.readFileSync(path.join(FIX, c.file)));
  const bits = SVDec.decodeMonoImageData(data, c.width, c.height);
  ok(bits === null, `${c.file}: rejected (${c.note})`);
}

// cross-format: the mono path must not fire on a chromatic SV-0001 fixture,
// and the chromatic path must still decode it (non-interference both ways)
const chromMeta = JSON.parse(fs.readFileSync(path.join(REPO, 'poc/fixtures/meta.json'), 'utf8'));
const cc = chromMeta.fixtures[0];
const cdata = new Uint8Array(fs.readFileSync(path.join(REPO, 'poc/fixtures', cc.file)));
ok(SVDec.decodeMonoImageData(cdata, cc.width, cc.height) === null, 'chromatic fixture: mono path silent');
const cbits = SVDec.decodeImageData(cdata, cc.width, cc.height);
ok(cbits !== null && bitsToHex(cbits) === cc.expect_bits_hex, 'chromatic fixture: still decodes bit-exact');

// encoder.js <-> decoder.js mono parity: render via the SITE encoder
// (canvas shim), decode via the site decoder — the live demo toggle path
global.SVC = require(path.join(REPO, 'docs/js/svc.js'));
const SVEnc = eval(fs.readFileSync(path.join(REPO, 'docs/js/encoder.js'), 'utf8') + '; SVEnc');
{
  const SIZE = 640, GRID = 64;
  const buf = new Uint8Array(SIZE * SIZE * 4);
  function hexToRgb(h){ return [parseInt(h.slice(1,3),16), parseInt(h.slice(3,5),16), parseInt(h.slice(5,7),16)]; }
  const shim = {
    width: SIZE,
    getContext(){
      let style = [0,0,0];
      return {
        set fillStyle(v){ style = hexToRgb(v); },
        fillRect(x, y, w, h){
          const x0 = Math.round(x), y0 = Math.round(y);
          const x1 = Math.min(SIZE, Math.round(x + w)), y1 = Math.min(SIZE, Math.round(y + h));
          for (let yy = Math.max(0, y0); yy < y1; yy++)
            for (let xx = Math.max(0, x0); xx < x1; xx++){
              const p = (yy * SIZE + xx) * 4;
              buf[p] = style[0]; buf[p+1] = style[1]; buf[p+2] = style[2]; buf[p+3] = 255;
            }
        }
      };
    }
  };
  // bits: reuse the fixture frame (pack via svc)
  const frameBits = new Uint8Array(meta.frame_bits);
  const hexBuf = Buffer.from(meta.expect_bits_hex, 'hex');
  for (let i = 0; i < meta.frame_bits; i++) frameBits[i] = (hexBuf[i >> 3] >> (7 - (i & 7))) & 1;
  SVEnc.drawFrame(shim, frameBits, { mono: true });
  const mbits = SVDec.decodeImageData(buf, SIZE, SIZE);
  ok(mbits !== null, 'encoder.js mono render: decoder.js finds it');
  ok(mbits !== null && bitsToHex(mbits) === meta.expect_bits_hex, 'encoder.js mono render: bit-exact roundtrip');
  // chromatic still fine through the shim
  SVEnc.drawFrame(shim, frameBits, {});
  const cbits2 = SVDec.decodeImageData(buf, SIZE, SIZE);
  ok(cbits2 !== null && bitsToHex(cbits2) === meta.expect_bits_hex, 'encoder.js chromatic render: bit-exact roundtrip');
}

console.log(`${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
