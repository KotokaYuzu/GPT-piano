(() => {
  'use strict';
  const web = window.chrome.webview;
  let requestId = 0, session = null, pendingStart = false, eventBuffer = [], planVersion = 0;
  let refreshTimer = 0, output, help, planError = '', pendingSeek = false, alive = true;
  let interval = 0, lastPosition = 0, lastTick = 0, seekingFrom = 0, attackCount = 0;
  const calls = new Map();
  const trace = [];
  const controls = ['start','test','edition','section','delay','rVel','rSpd','rTr','addBtn','pathBtn','outMode'];
  let synthInfo = { ready: false, name: 'SalC5Light', error: null };
  let floatingVisible = false;
  const phase = value => { S.phase = value; document.body.dataset.phase = value; syncControls(); };
  const status = text => { $('status').textContent = text; };
  function fire(op, args = {}) {
    if (!alive) return;
    try { web.postMessage({id: 0, op, args}); } catch {}
  }
  pianoAudio.noteOn = (midi, velocity = 82) => {
    if (S.outputMode === 'builtin' || S.mouseSound) fire('synthNoteOn', {midi, velocity});
  };
  pianoAudio.noteOff = midi => {
    if (S.outputMode === 'builtin' || S.mouseSound) fire('synthNoteOff', {midi});
  };
  pianoAudio.setSustain = (on, momentary = false) => fire('synthSustain', {on: Boolean(on), momentary: Boolean(momentary)});
  pianoAudio.setVolume = volume => fire('synthVolume', {volume: Number(volume)});
  pianoAudio.panic = (immediate = false) => fire('synthPanic', {immediate: Boolean(immediate)});
  pianoAudio.manualNotes = notes => {
    if (floatingVisible && S.phase === 'idle') void send('manualNotes', {notes}).catch(() => {});
  };
  function send(op, args = {}, files) {
    return new Promise((resolve, reject) => {
      if (!alive) return reject(Error('演奏引擎已关闭。'));
      const id = ++requestId;
      calls.set(id, {resolve, reject});
      try {
        if (files) web.postMessageWithAdditionalObjects({id, op, args}, files);
        else web.postMessage({id, op, args});
      } catch (error) { calls.delete(id); reject(error); }
    });
  }
  function args(extra = {}) {
    const {song, edition, section, velocity, speed, volume, transpose, skip, melody, delay, board, outputMode} = S;
    // In built-in mode, always compute the harmonic pedal timeline so the UI sustain toggle works live mid-song.
    const pedal = outputMode === 'builtin' ? true : board;
    return {song, edition, section, velocity, speed, volume, transpose, skip, melody, delay, pedal, outputMode, ...extra};
  }
  function syncControls() {
    const busy = S.phase !== 'idle';
    for (const id of controls) $(id).disabled = busy || !alive;
    // Built-in synth supports live volume adjustment during playback.
    $('rVol').disabled = !alive || (busy && S.outputMode !== 'builtin');
    $('sheetBtn').disabled = !alive || S.songs.length === 0;
    document.querySelectorAll('#playDock [data-out-mode]').forEach(btn => { btn.disabled = busy || !alive; });
    $('edition').disabled ||= S.songs.length === 0;
    $('start').disabled ||= Boolean(planError) || !S.plan;
    $('stop').disabled = !busy;
    $('swSkip').setAttribute('aria-disabled', String(busy || !S.plan?.shortIntro));
    $('swMel').setAttribute('aria-disabled', String(busy || !S.plan?.melody));
    $('swBoard').setAttribute('aria-disabled', String(busy && S.outputMode !== 'builtin'));
  }
  let spectrumKey = null;
  function syncSpectrumCapture() {
    const enabled = !document.hidden && S.bars === 'on';
    const mode = S.outputMode === 'freepiano' ? 'freepiano' : 'builtin';
    const path = mode === 'freepiano' && enabled && output?.exists ? output.path : null;
    const key = `${mode}|${enabled ? 1 : 0}|${path || ''}`;
    if (key === spectrumKey) return;
    spectrumKey = key;
    void send('audioSpectrum', {mode, enabled, path}).catch(() => {});
  }
  new MutationObserver(() => {
    syncSpectrumCapture();
    fire('syncSheetTheme', {theme: S.theme});
  }).observe(document.body, {attributeFilter: ['data-bars', 'data-output', 'data-theme']});
  document.addEventListener('visibilitychange', syncSpectrumCapture);
  function showOutput(value) {
    if (value) output = value;
    syncSpectrumCapture();
    if (S.outputMode === 'builtin') {
      $('outMeta').textContent = synthInfo.error
        ? '内置音源加载失败 · ' + synthInfo.error
        : synthInfo.ready
          ? '当前输出 · 内置原声钢琴（' + synthInfo.name + ' · 就绪）'
          : '当前输出 · 正在加载内置原声钢琴…';
    } else if (output) {
      $('outMeta').textContent = !output.exists ? '尚未找到 FreePiano，请选择路径' : '当前输出 · FreePiano（' + (output.opened ? '已打开' : '未打开') + '）';
      $('pathBtn').title = output.path;
    }
  }
  function idleStartLabel() {
    return S.outputMode === 'builtin' ? '▶ 立即开始演奏' : '▶ 开始弹奏 · ' + S.delay + ' 秒后开始';
  }
  function idleStatusText() {
    return S.outputMode === 'builtin'
      ? '已就绪。可直接敲键盘 / 点琴键手弹，或点击开始自动演奏。'
      : '已就绪。开始后由 FreePiano 发声。';
  }
  onOutputModeChanged = () => {
    pianoAudio.panic(false);
    showOutput();
    $('start').textContent = idleStartLabel();
    void refresh(false);
  };
  function options(select, values, selected) {
    $(select).replaceChildren(...values.map(value => new Option(value, value, false, value === selected)));
  }
  function showSong() {
    const song = activeSong(), plan = S.plan;
    $('title').textContent = song.title;
    $('who').textContent = [song.author && '谱源 · '+song.author, plan.count+' 个音符', (S.melody && plan.melody ? '纯旋律' : '完整声部'), Math.round(plan.bpm)+' BPM'].filter(Boolean).join('  ·  ');
    options('edition', song.editions, S.edition);
    options('section', ['从头开始', ...new Set(plan.sectionNames)], S.section);
    $('refBtn').disabled = !song.url;
    $('refBtn').style.opacity = $('refBtn').disabled ? '.45' : '1';
    renderTicks(); paintKeyLabels(); paintSeek(true); syncControls();
  }
  async function refresh(reset = false) {
    const version = ++planVersion;
    clearTimeout(refreshTimer);
    const song = activeSong();
    if (!song.editions.includes(S.edition)) S.edition = song.editions[0];
    planError = '正在读取曲谱…';
    syncControls();
    try {
      const plan = await send('plan', args());
      if (version !== planVersion || S.phase !== 'idle') return;
      S.plan = plan;
      S.seek = reset ? 0 : clamp(S.seek, 0, plan.duration);
      planError = plan.problem;
      showSong();
      status(planError || idleStatusText());
      void syncStandaloneSheet(false);
    } catch (error) {
      if (version === planVersion) { planError = error.message; syncControls(); status(planError); }
    }
  }
  function withUi(operation) {
    return async () => { try { await operation(); } catch (error) { status(error.message); } };
  }
  function showProgress(now = performance.now()) {
    if (seekDrag || pendingSeek || S.phase !== 'playing') return;
    S.seek = Math.min(run.duration, lastPosition + (now - lastTick) / 1000);
    paintSeek();
    paintSection(S.seek);
  }
  function endPlay(text, completed) {
    clearInterval(interval); interval = 0;
    session = null; pendingSeek = false; pendingStart = false;
    const diagnostic = S.diag;
    S.diag = false;
    S.seek = diagnostic ? seekingFrom : completed ? S.plan.duration : S.seek;
    if (run) paintPlaybackPitches(new Set());
    // The preview finish helper restores buttons and clears held playback keys.
    finish(text, false);
    if (diagnostic) paintKeyLabels();
    syncControls();
  }
  function receive(message) {
    const {event, data} = message;
    if (event === 'floatingPianoVisibility') {
      floatingVisible = Boolean(data);
      markFloatingPiano(data);
      return;
    }
    if (event === 'synthStatus') {
      synthInfo = data || synthInfo;
      pianoAudio.setSustain(effectiveSustain());
      pianoAudio.setVolume(S.volume);
      showOutput();
      return;
    }
    if (event === 'sheetMelodyRequest') {
      void openStandaloneSheet(Boolean(data), true);
      return;
    }
    if (event === 'audioSpectrum') {
      receiveAudioSpectrum(data);
      return;
    }
    if (event === 'engineClosed') {
      alive = false;
      for (const call of calls.values()) call.reject(Error('演奏引擎已退出，请重启演奏台。'));
      calls.clear();
      if (S.plan) endPlay('演奏引擎已退出，请重启演奏台。', false);
      else status('演奏引擎已退出，请重启演奏台。');
      syncControls();
      return;
    }
    if (pendingStart) { eventBuffer.push(message); return; }
    if (message.session !== session || session === null) return;
    if (window.verifyDesktop) trace.push(event);
    if (event === 'finished') {
      endPlay(data.status === 'completed' ? '演奏完成。' : data.detail || '已停止。可以从当前位置继续。', data.status === 'completed');
      return;
    }
    if (S.phase === 'stopping') return;
    if (event === 'started') {
      pendingSeek = false;
      lastPosition = data;
      lastTick = performance.now();
      phase('playing');
      $('cd').classList.remove('on');
      $('start').textContent = '正在弹奏…';
      status(S.outputMode === 'builtin'
        ? '正在由内置原声钢琴（' + synthInfo.name + '）发声。按 Pause 或点击停止可结束。'
        : '正在由 FreePiano 发声。按 Pause 或点击停止可结束。');
      if (S.outputMode === 'freepiano') showOutput({...output, opened:true});
      if (S.metro) startMetro();
      clearInterval(interval);
      interval = setInterval(showProgress, 45);
    } else if (event === 'countdown') {
      phase('countdown');
      $('cdNum').textContent = data;
      $('cd').classList.add('on');
      $('start').textContent = data+' 秒后开始…';
      status('倒计时结束会切到 FreePiano。');
    } else if (event === 'switching' || event === 'manual_setup') {
      $('cd').classList.remove('on');
      $('start').textContent = event === 'manual_setup' ? '等待调节 · 1 秒…' : '正在加载演奏映射…';
      status(event === 'manual_setup' ? '留 1 秒在 FreePiano 调节。' : '正在切到 FreePiano 并加载映射。');
    } else if (event === 'keys' && !pendingSeek) {
      livePitches = data;
      paintPlaybackPitches(new Set(data));
    } else if (event === 'progress' && !pendingSeek) {
      attackCount += data[2].length;
      $('combo').textContent = '已弹 '+attackCount+' 音';
    }
  }
  web.addEventListener('message', ({data}) => {
    if (data.event) return receive(data);
    const call = calls.get(data.id);
    if (!call) return;
    calls.delete(data.id);
    if (Object.hasOwn(data,'error')) call.reject(Error(data.error));
    else call.resolve(data.result);
  });
  async function play(diagnostic) {
    if (S.phase !== 'idle' || !S.plan || (!diagnostic && planError)) return;
    seekingFrom = S.seek;
    attackCount = 0;
    pendingStart = true;
    phase('preparing');
    $('start').classList.add('busy');
    $('start').textContent = '正在准备演奏…';
    status(S.outputMode === 'builtin' ? '正在启动内置原声钢琴…' : '正在准备 FreePiano。');
    try {
      const result = await send('start', args({diagnostic, offset:S.seek}));
      run = result.plan;
      session = result.session;
      S.diag = diagnostic;
      if (diagnostic) { S.seek = 0; paintKeyLabels(run); paintSeek(true); }
      pendingStart = false;
      for (const event of eventBuffer.splice(0)) receive(event);
    } catch (error) { eventBuffer = []; endPlay(error.message, false); }
  }
  async function stop() {
    if (S.phase === 'idle' || S.phase === 'stopping') return;
    showProgress();
    phase('stopping');
    $('cd').classList.remove('on');
    status('正在松开琴键并停止…');
    try { await send('stop'); } catch (error) { endPlay(error.message, false); }
  }
  async function commitSeek() {
    if (S.phase !== 'playing' || S.diag) return;
    pendingSeek = true;
    stopMetro();
    paintPlaybackPitches(new Set());
    try {
      if (!await send('seek', {session, offset:S.seek})) pendingSeek = false;
    } catch (error) { pendingSeek = false; status(error.message); }
  }
  seekTo = value => {
    if (!S.plan || S.diag || !['idle','playing'].includes(S.phase)) return;
    const playing = S.phase === 'playing';
    S.seek = clamp(value, 0, playing ? run.duration : S.plan.duration);
    paintSeek(true);
    if (playing) {
      paintSection(S.seek);
      if (!seekDrag) void commitSeek();
    }
  };
  async function holdForDrag() {
    if (!seekDrag || S.phase !== 'playing' || S.diag) return;
    pendingSeek = true;
    stopMetro();
    paintPlaybackPitches(new Set());
    try { await send('hold', {session}); }
    catch (error) { pendingSeek = false; status(error.message); }
  }
  track.addEventListener('pointerdown', holdForDrag);
  for (const event of ['pointerup','pointercancel','lostpointercapture']) {
    let dragging = false;
    track.addEventListener(event, () => { dragging = Boolean(seekDrag); }, true);
    track.addEventListener(event, () => { if (dragging) void commitSeek(); });
  }
  startRun = play;
  $('stop').onclick = stop;
  $('songs').onclick = event => {
    const gear = event.target.closest('[data-gear]');
    if (gear) {
      openSongSettings(gear.dataset.gear);
      return;
    }
    const button = event.target.closest('[data-id]');
    if (!button) return;
    if (event.target.closest('[data-fav]')) {
      const id = button.dataset.id;
      S.fav = S.fav.includes(id) ? S.fav.filter(value => value !== id) : [...S.fav,id];
      save(); renderSongs(); markUI();
      return;
    }
    if (S.phase !== 'idle') { status('请先停止当前演奏。'); return; }
    S.song = button.dataset.id; S.section = '从头开始'; S.edition = activeSong().editions[0];
    S.melody = false;
    save(); markUI(); renderSongs(); void refresh(true);
  };
  onHiddenSongsChanged = switched => {
    if (switched) void refresh(true);
  };
  removeImportedSong = async songId => {
    const result = await send('removeSong', {id: songId});
    S.songs = result.songs;
    S.fav = S.fav.filter(value => value !== songId);
    S.hidden = (S.hidden || []).filter(value => value !== songId);
    const remain = visibleSongs();
    const wasActive = S.song === songId;
    if (wasActive && remain.length) {
      S.song = remain[0].id;
      S.section = '从头开始';
      S.edition = activeSong().editions[0];
      S.melody = false;
    }
    save(); markUI(); renderSongs();
    updateLibBadge(result.removed?.length || 0);
    if (wasActive && remain.length) await refresh(true);
    status('已从歌单移除《' + result.title + '》（电脑上的原文件未被删除，可在左下角设置中尝试恢复）。');
  };
  fetchRemovedSongs = () => send('listRemoved');
  restoreRemovedSong = async songId => {
    const result = await send('restoreRemoved', {id: songId});
    S.songs = result.songs;
    save(); markUI(); renderSongs();
    updateLibBadge(result.removed?.length || 0);
    status(result.restoredCount ? '已从原文件恢复导入曲目。' : (result.warnings?.[0] || '曲目已在歌单中。'));
  };
  forgetRemovedSong = async songId => {
    const list = await send('forgetRemoved', {id: songId});
    updateLibBadge(list.length);
    return list;
  };
  $('edition').onchange = event => { S.edition = event.target.value; S.section = '从头开始'; save(); void refresh(true); };
  $('section').onchange = event => { S.section = event.target.value; save(); void refresh(true); };
  for (const [id,key] of [['swSkip','skip'],['swMel','melody'],['swBoard','board']]) {
    $(id).onclick = () => {
      if ($(id).getAttribute('aria-disabled') === 'true') return;
      if (key === 'board' && S.outputMode === 'builtin') {
        setSustainEnabled(!S.sustain);
        return;
      }
      S[key] = !S[key]; save(); markUI();
      $('swBoard').classList.toggle('on',S.board);
      if (key !== 'board') void refresh(true);
    };
  }
  function updateSlider(id, label, name, fmt) {
    slider(id,label,name,fmt, () => {
      clearTimeout(refreshTimer);
      planError = '正在读取曲谱…'; syncControls();
      refreshTimer = setTimeout(refresh, 100);
    });
  }
  const imported = result => {
    if (!result) return;
    S.songs = result.songs;
    renderSongs();
    status(result.count ? '已导入 '+result.count+' 首曲谱。' : '没有添加曲谱。');
    if (result.warnings.length) openModal('导入曲谱', result.warnings.join('\n'));
  };
  importFiles = async files => {
    if (S.phase !== 'idle' || !files.length) return;
    try { imported(await send('dropFiles', {}, [...files])); } catch (error) { status(error.message); }
  };
  $('fpBtn').onclick = withUi(async () => {
    const button = $('fpBtn');
    button.disabled = true;
    try { markFloatingPiano(await send('toggleFloatingPiano')); }
    finally { button.disabled = false; }
  });
  $('addBtn').onclick = withUi(async () => imported(await send('pickFiles')));
  $('pathBtn').onclick = withUi(async () => { const result = await send('pickOutput'); if (result) showOutput(result); });
  $('openBtn').onclick = withUi(async () => showOutput(await send('open')));
  $('guide').onclick = () => openModal('曲谱格式说明', help);
  $('refBtn').onclick = withUi(async () => send('external', {url:activeSong().url}));
  let sheetWindowMelody = null;
  async function openStandaloneSheet(melodyOnly, bringToFront) {
    if (!S.songs.length) return;
    const useMelody = melodyOnly === null ? Boolean(S.melody) : Boolean(melodyOnly);
    sheetWindowMelody = useMelody;
    const sheet = await send('scoreSheet', args({melody: useMelody}));
    await send('openSheetWindow', {sheet, theme: S.theme, bringToFront});
  }
  async function syncStandaloneSheet(bringToFront = false) {
    try { await openStandaloneSheet(null, bringToFront); } catch {}
  }
  loadScoreSheet = melodyOnly => send('scoreSheet', args({melody: Boolean(melodyOnly)}));
  $('sheetBtn').onclick = withUi(async () => openStandaloneSheet(null, true));
  document.addEventListener('keydown', event => {
    if (event.code === 'Pause' || (event.code === 'Space' && S.phase !== 'idle' && document.activeElement !== keyboard.canvas && !event.target.closest('input,button,select,textarea'))) {
      event.preventDefault(); event.stopImmediatePropagation();
      void stop();
    }
  }, true);
  async function boot() {
    const init = await send('init');
    S.songs = init.songs;
    help = init.guide;
    const first = !localStorage.getItem(settingsKey);
    if (first) {
      for (const key of ['speed','velocity','volume','transpose','delay']) {
        if (Number.isFinite(init.settings[key])) S[key] = init.settings[key];
      }
      if (typeof init.settings.short_intro === 'boolean') S.skip = init.settings.short_intro;
      S.board = Boolean(init.settings.pedal);
    }
    showOutput(init.output);
    const vis = visibleSongs();
    if (!vis.some(song => song.id === S.song) && vis.length) S.song = vis[0].id;
    else if (!S.songs.some(song => song.id === S.song)) S.song = S.songs[0].id;
    void send('listRemoved').then(list => updateLibBadge(list.length)).catch(() => {});
    S.section = '从头开始';
    options('delay',[...new Set([2,3,5,8,10,15,S.delay])].sort((a,b)=>a-b).map(String),String(S.delay));
    updateSlider('rSpd','vSpd','speed',v=>v+'%');
    updateSlider('rTr','vTr','transpose',v=>(v>0?'+':'')+v);
    slider('rVel','vVel','velocity',v=>v+'%');
    slider('rVol','vVol','volume',String, () => pianoAudio.setVolume(S.volume));
    try { synthInfo = await send('synthStatus'); } catch {}
    pianoAudio.setSustain(effectiveSustain());
    pianoAudio.setVolume(S.volume);
    showOutput();
    markUI(); $('swBoard').classList.toggle('on', S.board);
    $('start').textContent = idleStartLabel();
    renderSongs(); await refresh(true);
    document.body.classList.remove('initializing');
    if (init.warning) status(init.warning);
    if (window.verifyDesktop) await verifyDesktopApp(init);
  }
  async function verifyDesktopApp(init) {
    const report = {songs:init.songs.length, output:init.output, title:$('title').textContent};
    const assert = (condition,message) => { if (!condition) throw Error(message); };
    const wait = ms => new Promise(resolve => setTimeout(resolve,ms));
    const until = async (predicate,message) => {
      for (let i=0; i<150; i++) { if (predicate()) return; await wait(100); }
      throw Error(message + ' · '+$('status').textContent);
    };
    try {
      const gl = document.createElement('canvas').getContext('webgl2', {powerPreference:'high-performance', failIfMajorPerformanceCaveat:true});
      const ext = gl?.getExtension('WEBGL_debug_renderer_info');
      report.renderer = ext && gl.getParameter(ext.UNMASKED_RENDERER_WEBGL);
      gl?.getExtension('WEBGL_lose_context')?.loseContext();
      assert(init.songs.length >= 2 && S.plan.duration > 1, '曲库或预览计划不完整');
      const result = await send('verifyImport');
      assert(result.count === 1,'导入测试谱失败');
      imported(result);
      assert((await send('verifyImport')).count === 0,'重复导入检查失败');
      assert(!$('fkBtn') && !$('fpBand'), '旧占位窗仍在页面中');
      await until(() => synthInfo.ready, '内置原声钢琴音源未就绪');
      report.synth = synthInfo;
      // Verify manual keymap switching & sustain toggle
      assert(S.outputMode === 'builtin' && S.playKeymap === 'autopiano', '默认应为内置钢琴 + 网页版键位');
      setPlayKeymap('freepiano');
      assert($('piano').querySelector('[data-p="60"] i').textContent === 'Q', 'FreePiano 键位未刷新到琴键');
      setPlayKeymap('autopiano');
      assert($('piano').querySelector('[data-p="60"] i').textContent === 't' && $('piano').querySelector('[data-p="61"] i').textContent === 'T', '网页版键位未刷新到琴键');
      // Verify live manual keyboard note triggers built-in synth & spectrum
      dispatchEvent(new KeyboardEvent('keydown', {code:'KeyT', key:'t'}));
      await wait(160);
      dispatchEvent(new KeyboardEvent('keyup', {code:'KeyT', key:'t'}));
      assert(await send('toggleFloatingPiano'), '原生悬浮钢琴打开失败');
      await until(()=>$('fpBtn').getAttribute('aria-pressed') === 'true', '悬浮钢琴按钮未同步');
      S.delay = 2;
      await play(false);
      await until(()=> S.phase === 'playing','实际演奏未启动');
      await until(()=> attackCount > 0,'没有收到演奏音符');
      await until(()=> desktopBands.some(value => value === 1) && barV.some(value => value > .68), '内置原声钢琴的实际音频未显示出足够清晰的频谱');
      report.realAudioSpectrumPeak = Math.max(...desktopBands);
      report.renderedSpectrumPeak = Math.max(...barV);
      await send('verifySpectrumFrame');
      let previous = trace.filter(event=>event==='started').length;
      seekDrag = {id: -1};
      await holdForDrag();
      seekTo(Math.min(9, run.duration/3));
      const dragPosition = S.seek;
      await wait(350);
      assert(S.seek === dragPosition && keyboard.progress > 0,'拖动期间进度不应漂移');
      seekDrag = null;
      await commitSeek();
      await until(()=>trace.filter(event=>event==='started').length > previous,'拖动进度后未恢复');
      assert(S.seek > 5 && keyboard.progress > 0,'进度灯未同步');
      await stop();
      await until(()=>S.phase==='idle','停止后未收尾');
      assert(!keyboardKeys.some(key=>key.down),'停止后仍有键帽按下');
      pianoAudio.panic(true);
      await until(()=> !barV.some(value => value > 0), '静音后的频谱未归零');
      assert((await send('toggleFloatingPiano')) === false, '原生悬浮钢琴关闭失败');
      await until(()=>$('fpBtn').getAttribute('aria-pressed') === 'false', '悬浮钢琴关闭状态未同步');
      report.floatingPiano = 'passed';
      report.playback = 'passed'; report.events = trace;
    } catch (error) { report.error = error.stack || error.message; report.events = trace; if (S.phase !== 'idle') await stop(); }
    document.querySelector('[data-tab="lib"]').click();
    await wait(250);
    await send('verifyReport', report);
  }
  boot().catch(error => {
    status(error.message);
    if (window.verifyDesktop) void send('verifyReport',{error:error.message});
  });
})();
