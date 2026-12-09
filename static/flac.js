// Encoder FLAC kecil (lossless) untuk audio voice line di form kontribusi.
// encodeFlac([Int16Array per kanal], sampleRate) -> Blob audio/flac.
// 16-bit, 1-2 kanal, blok 4096 sampel. Tiap blok: prediktor "fixed" orde 0-4
// + residu Rice berpartisi; stereo memilih kiri/kanan, kiri/side, side/kanan
// atau mid/side yang paling kecil. Hasilnya bit-exact sama dengan masukannya.
(function () {
  const BLOCK = 4096;
  const BPS = 16;
  const MAX_PARTITION_ORDER = 6;   // partisi terkecil 64 sampel di blok 4096
  const MAX_RICE = 14;              // parameter Rice 4 bit (15 = escape, tidak dipakai)

  const CRC8 = new Uint8Array(256), CRC16 = new Uint16Array(256);
  for (let i = 0; i < 256; i++) {
    let c = i;
    for (let j = 0; j < 8; j++) c = (c & 0x80 ? (c << 1) ^ 0x07 : c << 1) & 0xff;
    CRC8[i] = c;
    let d = i << 8;
    for (let j = 0; j < 8; j++) d = (d & 0x8000 ? (d << 1) ^ 0x8005 : d << 1) & 0xffff;
    CRC16[i] = d;
  }

  class Bits {
    constructor(size) { this.buf = new Uint8Array(size); this.pos = 0; this.acc = 0; this.n = 0; }
    grow() { const b = new Uint8Array(this.buf.length * 2); b.set(this.buf); this.buf = b; }
    // n <= 24 bit, v tak bertanda
    put(v, n) {
      this.acc = (this.acc << n) | (v & ((1 << n) - 1));
      this.n += n;
      while (this.n >= 8) {
        if (this.pos >= this.buf.length) this.grow();
        this.n -= 8;
        this.buf[this.pos++] = (this.acc >>> this.n) & 0xff;
      }
      this.acc &= (1 << this.n) - 1;
    }
    write(v, n) {   // n <= 32
      if (n > 24) { this.put(Math.floor(v / 0x1000000) & ((1 << (n - 24)) - 1), n - 24); n = 24; }
      this.put(v & 0xffffff, n);
    }
    zeros(n) { while (n > 24) { this.put(0, 24); n -= 24; } if (n) this.put(0, n); }
    align() { if (this.n) this.put(0, 8 - this.n); }
  }

  // Residu prediktor fixed orde `order` (indeks < order = 0, tidak dipakai)
  // Residu prediktor fixed orde `order`, langsung di-zigzag (tak bertanda).
  // Indeks < order = 0 (sampel awal ditulis apa adanya). Maks. ~2^21: muat di Int32.
  function residual(x, order, u) {
    const n = x.length;
    u.fill(0, 0, Math.min(order, n));
    const z = (r) => (r >= 0 ? r << 1 : (-r << 1) - 1);
    if (order === 0) for (let i = 0; i < n; i++) u[i] = z(x[i]);
    else if (order === 1) for (let i = 1; i < n; i++) u[i] = z(x[i] - x[i - 1]);
    else if (order === 2) for (let i = 2; i < n; i++) u[i] = z(x[i] - 2 * x[i - 1] + x[i - 2]);
    else if (order === 3) for (let i = 3; i < n; i++) u[i] = z(x[i] - 3 * x[i - 1] + 3 * x[i - 2] - x[i - 3]);
    else for (let i = 4; i < n; i++) u[i] = z(x[i] - 4 * x[i - 1] + 6 * x[i - 2] - 4 * x[i - 3] + x[i - 4]);
    return u;
  }

  // Parameter Rice terbaik (perkiraan) untuk partisi berjumlah `sum` dengan
  // `count` sampel, dan perkiraan jumlah bitnya.
  function riceK(sum, count) {
    if (!count || sum < count) return 0;
    let k = Math.min(MAX_RICE, Math.floor(Math.log2(sum / count)));
    // tetangganya kadang lebih hemat
    if (k > 0 && riceBits(sum, count, k - 1) < riceBits(sum, count, k)) k--;
    else if (k < MAX_RICE && riceBits(sum, count, k + 1) < riceBits(sum, count, k)) k++;
    return k;
  }
  function riceBits(sum, count, k) { return count * (k + 1) + Math.floor(sum / (1 << k)); }

  // Rencana subframe termurah untuk satu kanal blok ini
  function plan(x, bps) {
    const n = x.length;
    let same = true;
    for (let i = 1; i < n; i++) if (x[i] !== x[0]) { same = false; break; }
    if (same) return { type: 'constant', bits: 8 + bps, x, bps };
    let best = { type: 'verbatim', bits: 8 + n * bps, x, bps };
    for (let order = 0; order <= 4 && order < n; order++) {
      const u = residual(x, order, new Int32Array(n));
      // partisi: orde p sah kalau n habis dibagi 2^p dan partisi pertama > order.
      // Jumlah per partisi dihitung sekali di orde terhalus, lalu digabung ke atas.
      let maxP = 0;
      while (maxP < MAX_PARTITION_ORDER && n % (1 << (maxP + 1)) === 0 && (n >> (maxP + 1)) > order) maxP++;
      if (n <= order) continue;
      let sums = new Float64Array(1 << maxP);
      const fine = n >> maxP;
      for (let j = 0, i = 0; j < sums.length; j++) {             // indeks < order bernilai 0
        let sum = 0;
        for (const end = i + fine; i < end; i++) sum += u[i];
        sums[j] = sum;
      }
      let bestBits = Infinity, bestP = 0, bestSums = sums;
      for (let p = maxP; p >= 0; p--) {
        const size = n >> p;
        let bits = 2 + 4;
        for (let j = 0; j < sums.length; j++) {
          const count = j === 0 ? size - order : size;
          bits += 4 + riceBits(sums[j], count, riceK(sums[j], count));
        }
        if (bits < bestBits) { bestBits = bits; bestP = p; bestSums = sums; }
        if (p) {
          const up = new Float64Array(sums.length / 2);
          for (let j = 0; j < up.length; j++) up[j] = sums[2 * j] + sums[2 * j + 1];
          sums = up;
        }
      }
      const bits = 8 + order * bps + bestBits;
      if (bits < best.bits) {
        const size = n >> bestP;
        const ks = Array.from(bestSums, (sum, j) => riceK(sum, j === 0 ? size - order : size));
        best = { type: 'fixed', order, bits, x, bps, part: { p: bestP, ks }, u };
      }
    }
    return best;
  }

  function writeSubframe(w, s) {
    const mask = (v) => v & ((1 << s.bps) - 1);   // bilangan bertanda, komplemen dua
    if (s.type === 'constant') { w.put(0, 8); w.write(mask(s.x[0]), s.bps); return; }
    if (s.type === 'verbatim') { w.put(0b00000010, 8); for (let i = 0; i < s.x.length; i++) w.write(mask(s.x[i]), s.bps); return; }
    w.put((0b001000 | s.order) << 1, 8);
    for (let i = 0; i < s.order; i++) w.write(mask(s.x[i]), s.bps);
    const { p, ks } = s.part;
    w.put(0, 2);                 // Rice, parameter 4 bit
    w.put(p, 4);
    const size = s.x.length >> p;
    for (let j = 0; j < (1 << p); j++) {
      const k = ks[j];
      w.put(k, 4);
      const from = j === 0 ? s.order : j * size, to = (j + 1) * size;
      for (let i = from; i < to; i++) {
        const u = s.u[i];
        const q = u >>> k;
        const low = u & ((1 << k) - 1);
        if (q + 1 + k <= 24) w.put((1 << k) | low, q + 1 + k);
        else { w.zeros(q); w.put(1, 1); if (k) w.put(low, k); }
      }
    }
  }

  function utf8(w, n) {   // nomor frame, "UTF-8" ala FLAC
    if (n < 0x80) { w.put(n, 8); return; }
    let bytes = 2;
    while (n >= Math.pow(2, 5 * bytes + 1)) bytes++;
    const first = (0xff << (8 - bytes)) & 0xff;
    w.put(first | Math.floor(n / Math.pow(2, 6 * (bytes - 1))), 8);
    for (let i = bytes - 2; i >= 0; i--) w.put(0x80 | (Math.floor(n / Math.pow(2, 6 * i)) & 0x3f), 8);
  }

  window.encodeFlac = function (channels, rate) {
    const nch = channels.length;
    const total = channels[0].length;
    const w = new Bits(Math.max(1024, total * nch));   // cadangan; membesar sendiri kalau kurang
    // "fLaC" + STREAMINFO (blok metadata terakhir)
    [0x66, 0x4c, 0x61, 0x43].forEach((b) => w.put(b, 8));
    w.put(0x80, 8); w.write(34, 24);
    const bs = Math.min(BLOCK, Math.max(16, total));
    w.write(bs, 16); w.write(bs, 16);          // ukuran blok min/maks
    w.write(0, 24); w.write(0, 24);            // ukuran frame min/maks: tidak diketahui
    w.write(rate, 20); w.put(nch - 1, 3); w.put(BPS - 1, 5);
    w.put(Math.floor(total / 0x100000000), 4); w.write(total >>> 0, 32);
    for (let i = 0; i < 16; i++) w.put(0, 8);  // MD5: 0 = tidak dihitung

    for (let frame = 0, start = 0; start < total; frame++, start += bs) {
      const n = Math.min(bs, total - start);
      const xs = channels.map((ch) => Int32Array.from(ch.subarray(start, start + n)));
      let assign = nch - 1, subs;
      if (nch === 2) {
        const [l, r] = xs;
        const side = new Int32Array(n), mid = new Int32Array(n);
        for (let i = 0; i < n; i++) { side[i] = l[i] - r[i]; mid[i] = (l[i] + r[i]) >> 1; }
        const L = plan(l, BPS), R = plan(r, BPS), S = plan(side, BPS + 1), M = plan(mid, BPS);
        const options = [[1, [L, R]], [8, [L, S]], [9, [S, R]], [10, [M, S]]];
        [assign, subs] = options.reduce((a, b) => (b[1][0].bits + b[1][1].bits < a[1][0].bits + a[1][1].bits ? b : a));
      } else {
        subs = [plan(xs[0], BPS)];
      }
      const at = w.pos;
      w.put(0xff, 8); w.put(0xf8, 8);          // sinkron, blok ukuran tetap
      w.put(0b0111, 4);                         // ukuran blok: 16 bit di akhir header
      w.put(0, 4);                              // sample rate: dari STREAMINFO
      w.put(assign, 4);
      w.put(0b100, 3); w.put(0, 1);             // 16 bit per sampel
      utf8(w, frame);
      w.write(n - 1, 16);
      let crc = 0;
      for (let i = at; i < w.pos; i++) crc = CRC8[crc ^ w.buf[i]];
      w.put(crc, 8);
      subs.forEach((s) => writeSubframe(w, s));
      w.align();
      let crc16 = 0;
      for (let i = at; i < w.pos; i++) crc16 = ((crc16 << 8) ^ CRC16[(crc16 >> 8) ^ w.buf[i]]) & 0xffff;
      w.write(crc16, 16);
    }
    return new Blob([w.buf.subarray(0, w.pos)], { type: 'audio/flac' });
  };
})();
