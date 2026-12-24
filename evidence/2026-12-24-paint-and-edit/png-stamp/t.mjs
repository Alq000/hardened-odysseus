  const CRC = (() => { const t = new Uint32Array(256); for (let n = 0; n < 256; n++) { let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
  const crc32 = (u8) => { let c = 0xffffffff; for (const b of u8) c = CRC[(c ^ b) & 255] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
  function stampPng(u8, key, value) {   // insert a tEXt chunk right after IHDR (signature 8 + IHDR 25 bytes)
    const data = new TextEncoder().encode(key + '\0' + value);
    const chunk = new Uint8Array(12 + data.length), dv = new DataView(chunk.buffer);
    dv.setUint32(0, data.length);
    chunk.set(new TextEncoder().encode('tEXt'), 4); chunk.set(data, 8);
    dv.setUint32(8 + data.length, crc32(chunk.subarray(4, 8 + data.length)));
    const out = new Uint8Array(u8.length + chunk.length);
    out.set(u8.subarray(0, 33)); out.set(chunk, 33); out.set(u8.subarray(33), 33 + chunk.length);
    return new Blob([out], { type: 'image/png' });
  }


import { readFileSync, writeFileSync } from 'node:fs';
const u8 = new Uint8Array(readFileSync('/tmp/stamptest/in.png'));
const b = stampPng(u8, 'titan-edit', 'a1b2c3d4');
writeFileSync('/tmp/stamptest/out.png', Buffer.from(await b.arrayBuffer()));
