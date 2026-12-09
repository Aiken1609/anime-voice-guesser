// Video scene di form kontribusi: kontributor hanya mengunggah.
// Video dari perangkat dibuka di browser (tidak diunggah utuh). Kontributor
// menandai voice line (0,5 dtk s.d. 1 menit) dan, kalau mau, akhir scene.
// Scene mulai di detik voice line dan maksimal 1 menit. Bagian itu direkam
// ulang kecil (480p) dengan MediaRecorder -> video_file. Audio voice line
// diambil dari suara asli video selama perekaman (PCM tanpa kompresi, sample
// rate dan kanal asli) dan disimpan lossless sebagai FLAC (static/flac.js) ->
// audio_file, jadi kualitasnya tidak turun.
// Kirim ulang: klip yang tersimpan dipakai lagi, atau dipotong ulang. Audio
// yang dipotong ulang diambil dari FLAC lama selama masih di dalam rentangnya
// (tetap lossless); hanya yang benar-benar berubah yang dikirim.
(function () {
  const editor = document.getElementById('trimEditor');
  if (!editor) return;
  const form = editor.closest('form');
  const MAX_CLIP = 60;           // detik, sama dengan server (VIDEO_MAX_SECONDS, AUDIO_MAX_SECONDS)
  const MIN_LINE = 0.5;          // detik, sama dengan server (AUDIO_MIN_SECONDS)
  const MAX_HEIGHT = 480;
  const FPS = 30;
  const MAX_CHANNELS = 2;
  // Menyalin suara yang sedang diputar apa adanya (blok 128 sampel per kanal)
  const TAP = "registerProcessor('pcm-tap', class extends AudioWorkletProcessor {"
    + "process(inputs) { const i = inputs[0]; if (i && i.length) this.port.postMessage(i.map((ch) => ch.slice(0))); return true; } });";

  const source = document.getElementById('trimSource');
  const video = document.getElementById('trimVideo');
  const errorBox = document.getElementById('trimError');
  const playBtn = document.getElementById('trimPlay');
  const cutBtn = document.getElementById('trimCut');
  const progressBox = document.getElementById('trimProgress');
  const progress = progressBox.querySelector('progress');
  const status = document.getElementById('trimStatus');
  const sceneStart = document.getElementById('sceneStart');
  const preview = document.getElementById('clipPreview');
  const previewVideo = preview.querySelector('video');
  const previewAudio = preview.querySelector('audio');
  const clearBtn = document.getElementById('clipClear');
  const videoFile = form.elements.video_file;
  const audioFile = form.elements.audio_file;
  const sourceTime = form.elements.source_time;
  const stored = document.getElementById('storedClip');
  const recutBtn = document.getElementById('storedRecut');
  const audioOnlyNote = document.getElementById('clipAudioOnly');
  const storedSeconds = stored ? Number(stored.dataset.audioSeconds) || 0 : 0;
  const inputs = {};
  editor.querySelectorAll('[data-trim]').forEach((el) => { inputs[el.dataset.trim] = el; });
  const lengths = {};
  editor.querySelectorAll('[data-trim-length]').forEach((el) => { lengths[el.dataset.trimLength] = el; });

  let sourceUrl = '';
  let busy = false;
  let stopAt = null;
  let cut = null;           // {c, d, b}: bagian yang sudah dipotong dan terlampir
  let previewUrls = [];
  let autoTime = '';        // nilai "Waktu" yang diisi otomatis (boleh ditimpa lagi)
  let statusKey = '', statusVars = {};
  let fromStored = false;   // editor memuat klip yang tersimpan, bukan file baru

  const supported = typeof MediaRecorder !== 'undefined' && !!HTMLCanvasElement.prototype.captureStream
    && typeof DataTransfer !== 'undefined' && !!(window.AudioContext || window.webkitAudioContext)
    && typeof AudioWorkletNode !== 'undefined' && typeof window.encodeFlac === 'function';

  function showError(key) {
    errorBox.dataset.key = key || '';
    errorBox.textContent = key ? t(key, {max: MAX_CLIP}) : '';
    errorBox.hidden = !key;
  }
  function setStatus(key, vars) {
    statusKey = key; statusVars = vars || {};
    status.textContent = key ? t(key, statusVars) : '';
  }

  // "1:23.4" atau "83.4" -> 83.4
  function parse(text) {
    const s = String(text || '').trim().replace(',', '.');
    if (!s) return null;
    const m = s.match(/^(?:(\d+):)?(\d+(?:\.\d+)?)$/);
    if (!m) return NaN;
    return (m[1] ? Number(m[1]) * 60 : 0) + Number(m[2]);
  }
  function fmt(sec) {
    const m = Math.floor(sec / 60);
    return m + ':' + (sec - m * 60).toFixed(1).padStart(4, '0');
  }
  // 754.3 -> "12:34" (kolom "Waktu" hanya menerima detik bulat)
  function clock(sec) {
    sec = Math.floor(sec);
    const h = Math.floor(sec / 3600), m = Math.floor(sec / 60) % 60, s = sec % 60;
    const two = (n) => String(n).padStart(2, '0');
    return h ? h + ':' + two(m) + ':' + two(s) : m + ':' + two(s);
  }
  const ok = (x) => x !== null && isFinite(x);

  // c, d = voice line; b = akhir scene (kosong = akhir voice line). Scene = [c, b].
  function check() {
    const c = parse(inputs['line-start'].value), d = parse(inputs['line-end'].value);
    const e = parse(inputs['scene-end'].value);
    const dur = isFinite(video.duration) ? video.duration : 0;
    const lineOk = ok(c) && ok(d) && c >= 0 && d - c >= MIN_LINE && d - c <= MAX_CLIP + 0.05 && (!dur || d <= dur + 0.05);
    const b = e === null ? d : e;
    const sceneOk = lineOk && ok(b) && b >= d - 0.05 && b - c <= MAX_CLIP + 0.05 && (!dur || b <= dur + 0.05);
    lengths.line.textContent = lineOk ? t('contribTrimLength', {s: (d - c).toFixed(1)}) : '';
    lengths.scene.textContent = sceneOk ? t('contribTrimLength', {s: (b - c).toFixed(1)}) : '';
    // Scene mulai = voice line mulai; "Waktu" di episode ikut, kecuali sudah diubah sendiri
    sceneStart.value = ok(c) && c >= 0 ? fmt(c) : '';
    if (!fromStored && ok(c) && c >= 0 && (!sourceTime.value.trim() || sourceTime.value === autoTime)) {
      sourceTime.value = autoTime = clock(c);
    }
    return { c, d, b, lineOk, sceneOk };
  }

  function setFile(input, file) {
    const dt = new DataTransfer();
    if (file) dt.items.add(file);
    input.files = dt.files;
  }

  function dropClip() {
    setFile(videoFile, null);
    setFile(audioFile, null);
    cut = null;
    preview.hidden = true;
    [previewVideo, previewAudio].forEach((m) => { m.removeAttribute('src'); m.load(); });
    previewUrls.forEach((u) => URL.revokeObjectURL(u));
    previewUrls = [];
    previewVideo.hidden = false;
    audioOnlyNote.hidden = true;
    if (stored) stored.hidden = false;
  }

  // Lampirkan hasil potongan. clip = null: scene yang tersimpan tetap dipakai.
  function attach(clip, flac, range) {
    dropClip();
    if (clip) {
      const ext = clip.type === 'video/mp4' ? '.mp4' : '.webm';
      setFile(videoFile, new File([clip], 'scene-clip' + ext, { type: clip.type }));
      previewUrls.push(URL.createObjectURL(clip));
      previewVideo.src = previewUrls[0];
    }
    setFile(audioFile, new File([flac], 'voice-line.flac', { type: 'audio/flac' }));
    previewUrls.push(URL.createObjectURL(flac));
    previewAudio.src = previewUrls[previewUrls.length - 1];
    previewVideo.hidden = !clip;
    audioOnlyNote.hidden = !!clip;
    cut = range;
    preview.hidden = false;
    if (stored) stored.hidden = true;
    setStatus('contribTrimDone', {mb: ((clip || flac).size / 1048576).toFixed(1)});
  }

  async function fetchOk(url) {
    const res = await fetch(url);
    if (!res.ok) throw new Error('HTTP ' + res.status);
    return res;
  }

  // ---------------------------------------------------------------- buka video
  source.addEventListener('change', () => {
    showError('');
    setStatus('');
    if (sourceUrl) { URL.revokeObjectURL(sourceUrl); sourceUrl = ''; }
    const file = source.files && source.files[0];
    fromStored = false;
    if (cut) dropClip();                        // potongan dari video lain tidak berlaku
    if (!file) { editor.hidden = true; video.removeAttribute('src'); video.load(); return; }
    if (!supported) { editor.hidden = true; showError('errTrimUnsupported'); return; }
    Object.values(inputs).forEach((el) => { el.value = ''; });
    sourceUrl = URL.createObjectURL(file);
    video.src = sourceUrl;
    editor.hidden = false;
  });
  // Kirim ulang: muat klip scene yang tersimpan ke alat potong (tidak diunggah ulang)
  if (recutBtn) recutBtn.addEventListener('click', async () => {
    if (busy) return;
    showError('');
    setStatus('');
    if (!supported) { showError('errTrimUnsupported'); return; }
    setBusy(true);
    try {
      const blob = await (await fetchOk(stored.dataset.video)).blob();
      if (sourceUrl) URL.revokeObjectURL(sourceUrl);
      if (cut) dropClip();
      source.value = '';
      fromStored = true;
      Object.values(inputs).forEach((el) => { el.value = ''; });
      sourceUrl = URL.createObjectURL(blob);
      video.src = sourceUrl;
      editor.hidden = false;
    } catch (err) {
      showError('errTrimLoad');
    } finally {
      setBusy(false);
    }
  });

  video.addEventListener('loadedmetadata', () => {
    if (!video.videoWidth) { editor.hidden = true; showError('errTrimLoad'); return; }
    const dur = isFinite(video.duration) && video.duration ? video.duration : 0;
    inputs['line-start'].value = fmt(0);
    if (fromStored) {
      // Klip lama mulai di voice line; tandai seperti kiriman sebelumnya
      const lineEnd = Math.min(storedSeconds || dur || 5, dur || Infinity);
      inputs['line-end'].value = fmt(lineEnd);
      inputs['scene-end'].value = dur - lineEnd > 0.05 ? fmt(dur) : '';
    } else {
      inputs['line-end'].value = fmt(Math.min(dur || 5, 5));
    }
    check();
  });
  video.addEventListener('error', () => {
    if (video.getAttribute('src')) { editor.hidden = true; showError('errTrimLoad'); }
  });

  // ---------------------------------------------------------------- pilih bagian
  Object.values(inputs).forEach((el) => {
    el.addEventListener('input', () => {
      showError('');
      const { c, d, b } = check();
      // Bagian berubah setelah dipotong: potongannya tidak cocok lagi
      if (cut && (c !== cut.c || d !== cut.d || b !== cut.b)) {
        dropClip();
        setStatus('contribClipStale');
      }
    });
    // "7" -> "0:07.0" setelah selesai mengetik
    el.addEventListener('blur', () => { const v = parse(el.value); if (ok(v)) { el.value = fmt(v); check(); } });
  });
  editor.querySelectorAll('[data-trim-now]').forEach((btn) => btn.addEventListener('click', () => {
    const el = inputs[btn.dataset.trimNow];
    el.value = fmt(video.currentTime || 0);
    el.dispatchEvent(new Event('input'));
  }));
  function rangeError({ lineOk }) { return lineOk ? 'errTrimScene' : 'errTrimLine'; }
  playBtn.addEventListener('click', () => {
    const r = check();
    if (!r.sceneOk) { showError(rangeError(r)); return; }
    stopAt = r.b;
    video.currentTime = r.c;
    video.play().catch(() => {});
  });
  video.addEventListener('timeupdate', () => {
    if (stopAt !== null && video.currentTime >= stopAt) { video.pause(); stopAt = null; }
  });
  video.addEventListener('seeking', () => { if (video.paused) stopAt = null; });

  // ---------------------------------------------------------------- potong
  const once = (el, name) => new Promise((resolve, reject) => {
    el.addEventListener(name, resolve, { once: true });
    el.addEventListener('error', () => reject(new Error(name)), { once: true });
  });

  function pickType() {
    const types = ['video/webm;codecs=vp9,opus', 'video/webm;codecs=vp8,opus', 'video/webm',
                   'video/mp4;codecs=avc1.42E01E,mp4a.40.2', 'video/mp4'];
    return types.find((x) => MediaRecorder.isTypeSupported(x)) || '';
  }

  // Rekam ulang [a, b] jadi video kecil (real-time, tidak terdengar), sambil
  // menyalin suara aslinya. Hasil: {clip, pcm: [blok [kanal Float32Array]], rate}
  async function record(a, b) {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    const audioCtx = new Ctx();               // dibuat saat klik: boleh memutar suara
    const v = document.createElement('video');
    v.playsInline = true;
    v.preload = 'auto';
    v.src = sourceUrl;
    try {
      await once(v, 'loadedmetadata');
      const scale = Math.min(1, MAX_HEIGHT / v.videoHeight);
      const canvas = document.createElement('canvas');
      canvas.width = Math.max(2, Math.round(v.videoWidth * scale / 2) * 2);
      canvas.height = Math.max(2, Math.round(v.videoHeight * scale / 2) * 2);
      const ctx = canvas.getContext('2d');
      // Suara lewat Web Audio ke perekam saja: tidak terdengar saat memotong
      const dest = audioCtx.createMediaStreamDestination();
      const sound = audioCtx.createMediaElementSource(v);
      sound.connect(dest);
      // Salinan PCM untuk audio voice line (tanpa kompresi). Keluarannya ke
      // speaker lewat gain 0, hanya supaya node-nya tetap diproses.
      const tapUrl = URL.createObjectURL(new Blob([TAP], { type: 'text/javascript' }));
      await audioCtx.audioWorklet.addModule(tapUrl);
      URL.revokeObjectURL(tapUrl);
      const tap = new AudioWorkletNode(audioCtx, 'pcm-tap');
      const mute = audioCtx.createGain();
      mute.gain.value = 0;
      sound.connect(tap).connect(mute).connect(audioCtx.destination);
      const pcm = [];
      let collecting = false;
      tap.port.onmessage = (e) => { if (collecting) pcm.push(e.data); };
      v.addEventListener('playing', () => { collecting = true; }, { once: true });   // blok pertama = detik a
      const stream = new MediaStream([...canvas.captureStream(FPS).getVideoTracks(), ...dest.stream.getAudioTracks()]);
      const type = pickType();
      const recorder = new MediaRecorder(stream, Object.assign(
        { videoBitsPerSecond: 1000000, audioBitsPerSecond: 160000 }, type ? { mimeType: type } : {}));
      const chunks = [];
      recorder.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };

      v.currentTime = a;
      await once(v, 'seeked');
      ctx.drawImage(v, 0, 0, canvas.width, canvas.height);
      let done = false;
      let finish;
      const finished = new Promise((resolve) => { finish = resolve; });
      const draw = () => {
        if (done) return;
        ctx.drawImage(v, 0, 0, canvas.width, canvas.height);
        const p = Math.round(Math.min(1, Math.max(0, (v.currentTime - a) / (b - a))) * 100);
        progress.value = p;
        setStatus('contribTrimWorking', {p});
        if (v.currentTime >= b || v.ended) finish();
        else if (v.requestVideoFrameCallback) v.requestVideoFrameCallback(draw);
        else requestAnimationFrame(draw);
      };
      const stopped = new Promise((resolve) => { recorder.onstop = resolve; });
      await audioCtx.resume();
      recorder.start(250);
      const started = performance.now();
      await v.play();
      draw();
      // Cadangan kalau frame berhenti datang (tab di belakang, dll.)
      const guard = setInterval(() => { if (v.currentTime >= b || v.ended) finish(); }, 200);
      await finished;
      done = true;
      collecting = false;
      clearInterval(guard);
      v.pause();
      recorder.stop();
      await stopped;
      const seconds = (performance.now() - started) / 1000;
      let blob = new Blob(chunks, { type: (recorder.mimeType || type || 'video/webm').split(';')[0] });
      if (blob.type === 'video/webm') blob = await withWebmDuration(blob, Math.min(seconds, b - a) * 1000);
      return { clip: blob, pcm, rate: audioCtx.sampleRate };
    } finally {
      audioCtx.close();
      v.removeAttribute('src'); v.load();
    }
  }

  // Perekam browser tidak menulis durasi di WebM: tambahkan elemen Duration
  // supaya pemutar bisa menggeser waktu dan server bisa membaca panjangnya.
  async function withWebmDuration(blob, ms) {
    const head = new Uint8Array(await blob.slice(0, 65536).arrayBuffer());
    const vint = (pos, keep) => {
      const first = head[pos];
      let len = 1;
      while (len <= 8 && !(first & (0x80 >> (len - 1)))) len++;
      let value = keep ? first : first & (0xff >> len);
      for (let i = 1; i < len; i++) value = value * 256 + head[pos + i];
      return { value, len };
    };
    try {
      let pos = 0;
      let id = vint(pos, true), size = vint(pos + id.len, false);
      pos += id.len + size.len + size.value;                    // header EBML
      id = vint(pos, true);
      if (id.value !== 0x18538067) return blob;                  // Segment
      const segSize = vint(pos + id.len, false);
      const segSizeAt = pos + id.len;
      pos += id.len + segSize.len;
      while (pos < head.length - 8) {
        id = vint(pos, true);
        size = vint(pos + id.len, false);
        if (id.value === 0x1549A966) break;                      // Info
        pos += id.len + size.len + size.value;
      }
      if (id.value !== 0x1549A966) return blob;
      const infoSizeAt = pos + id.len, infoStart = infoSizeAt + size.len, infoEnd = infoStart + size.value;
      let scale = 1000000, p = infoStart;
      while (p < infoEnd) {
        const cid = vint(p, true), csize = vint(p + cid.len, false), body = p + cid.len + csize.len;
        if (cid.value === 0x4489) return blob;                   // sudah ada Duration
        if (cid.value === 0x2AD7B1) { scale = 0; for (let i = 0; i < csize.value; i++) scale = scale * 256 + head[body + i]; }
        p = body + csize.value;
      }
      const el = new Uint8Array(11);
      el.set([0x44, 0x89, 0x88]);
      new DataView(el.buffer).setFloat64(3, ms * 1e6 / scale);
      const writeSize = (at, len, value) => {                    // panjang vint tetap sama
        if (value >= Math.pow(2, 7 * len) - 1) throw new Error('size');
        for (let i = len - 1; i >= 0; i--) { head[at + i] = value % 256; value = Math.floor(value / 256); }
        head[at] |= 0x80 >> (len - 1);
      };
      writeSize(infoSizeAt, size.len, size.value + el.length);
      const unknown = segSize.value === Math.pow(2, 7 * segSize.len) - 1;
      if (!unknown) writeSize(segSizeAt, segSize.len, segSize.value + el.length);
      return new Blob([head.slice(0, infoEnd), el, head.slice(infoEnd), blob.slice(head.length)], { type: blob.type });
    } catch (err) {
      return blob;   // tetap bisa dipakai; server menghitung durasi dari isinya
    }
  }

  // Salinan PCM (blok-blok dari perekaman) -> FLAC 16-bit (lossless, kira-kira
  // separuh ukuran WAV), bagian [from, to] detik. Sample rate dan kanal (maks. 2)
  // sama dengan suara asli video.
  function pcmFlac(blocks, rate, from, to) {
    const count = Math.max(1, Math.min(MAX_CHANNELS, ...blocks.map((blk) => blk.length)));
    const total = blocks.reduce((n, blk) => n + (blk[0] ? blk[0].length : 0), 0);
    const start = Math.min(total, Math.max(0, Math.round(from * rate)));
    const end = Math.min(total, Math.max(start, Math.round(to * rate)));
    const channels = Array.from({ length: count }, () => new Int16Array(end - start));
    let frame = 0;
    for (const blk of blocks) {
      const n = blk[0] ? blk[0].length : 0;
      for (let i = 0; i < n; i++, frame++) {
        if (frame < start || frame >= end) continue;
        for (let ch = 0; ch < count; ch++) {
          const x = Math.max(-1, Math.min(1, (blk[ch] || blk[0])[i]));   // mono sumber: kanal yang sama
          channels[ch][frame - start] = x < 0 ? x * 0x8000 : x * 0x7fff;
        }
      }
    }
    return encodeFlac(channels, rate);
  }

  function setBusy(on) {
    busy = on;
    cutBtn.disabled = playBtn.disabled = source.disabled = on;
    if (recutBtn) recutBtn.disabled = on;
  }

  // Sample rate dari header FLAC (STREAMINFO), 0 kalau bukan FLAC
  function flacRate(b) {
    if (b.length < 21 || b[0] !== 0x66 || b[1] !== 0x4c || b[2] !== 0x61 || b[3] !== 0x43) return 0;
    return (b[18] << 12) | (b[19] << 4) | (b[20] >> 4);
  }

  // Bagian [from, to] detik dari FLAC yang tersimpan, tetap lossless
  // (16-bit -> float -> 16-bit kembali persis; browser membagi positif dengan
  // 32767 dan negatif dengan 32768). null kalau tidak bisa.
  async function sliceStoredAudio(from, to) {
    try {
      const buf = await (await fetchOk(stored.dataset.audio)).arrayBuffer();
      const rate = flacRate(new Uint8Array(buf, 0, Math.min(buf.byteLength, 64)));
      if (!rate) return null;
      const Ctx = window.AudioContext || window.webkitAudioContext;
      const ctx = new Ctx({ sampleRate: rate });
      try {
        const audio = await ctx.decodeAudioData(buf);
        const start = Math.max(0, Math.round(from * rate));
        const end = Math.min(audio.length, Math.round(to * rate));
        if (end - start < MIN_LINE * rate - 1) return null;
        const channels = [];
        for (let ch = 0; ch < Math.min(MAX_CHANNELS, audio.numberOfChannels); ch++) {
          const src = audio.getChannelData(ch).subarray(start, end);
          const out = new Int16Array(src.length);
          for (let i = 0; i < src.length; i++) { const x = src[i]; out[i] = Math.max(-32768, Math.min(32767, Math.round(x < 0 ? x * 32768 : x * 32767))); }
          channels.push(out);
        }
        return encodeFlac(channels, rate);
      } finally {
        ctx.close();
      }
    } catch (err) {
      return null;
    }
  }

  // Potong ulang dari klip yang tersimpan: kirim hanya yang berubah
  async function cutStored({ c, d, b }) {
    const dur = video.duration;
    const sceneChanged = c > 0.05 || Math.abs(b - dur) > 0.15;
    if (!sceneChanged && Math.abs(d - storedSeconds) <= 0.05) {
      dropClip();
      setStatus('contribClipUnchanged');
      return;
    }
    let flac = d <= storedSeconds + 0.05 ? await sliceStoredAudio(c, Math.min(d, storedSeconds)) : null;
    let clip = null;
    if (sceneChanged || !flac) {
      const rec = await record(c, b);
      if (sceneChanged) clip = rec.clip;
      if (!flac) { setStatus('contribTrimAudio'); flac = pcmFlac(rec.pcm, rec.rate, 0, d - c); }
    }
    attach(clip, flac, { c, d, b });
  }

  cutBtn.addEventListener('click', async () => {
    if (busy) return;
    const r = check();
    if (!r.sceneOk) { showError(rangeError(r)); inputs[r.lineOk ? 'scene-end' : 'line-start'].focus(); return; }
    const { c, d, b } = r;
    showError('');
    setBusy(true);
    video.pause();
    progressBox.hidden = false;
    progress.value = 0;
    setStatus('contribTrimWorking', {p: 0});
    try {
      if (fromStored) {
        await cutStored(r);
      } else {
        const { clip, pcm, rate } = await record(c, b);
        setStatus('contribTrimAudio');
        attach(clip, pcmFlac(pcm, rate, 0, d - c), { c, d, b });   // rekaman mulai di voice line
      }
    } catch (err) {
      setStatus('');
      showError('errTrimFailed');
    } finally {
      progressBox.hidden = true;
      setBusy(false);
    }
  });

  clearBtn.addEventListener('click', () => {
    dropClip();
    setStatus('');
    cutBtn.focus();
  });

  form.addEventListener('submit', (e) => {
    if (busy) { e.preventDefault(); return; }
    if (stored && !source.files.length) return;   // kirim ulang: file lama dipakai kalau tidak diganti
    if (!videoFile.files.length || !audioFile.files.length) {   // belum dipotong
      e.preventDefault();
      showError(source.files.length ? 'errClipMissing' : 'errVideoMissing');
      errorBox.scrollIntoView({ block: 'center' });
      (editor.hidden ? source : cutBtn).focus({ preventScroll: true });
    }
  });

  I18N.onChange(() => {
    if (errorBox.dataset.key) errorBox.textContent = t(errorBox.dataset.key, {max: MAX_CLIP});
    if (statusKey) status.textContent = t(statusKey, statusVars);
    check();
  });
})();
