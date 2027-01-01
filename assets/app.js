/* GOMAZING Music — catalogue player (no dependencies). */
(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const audio = new Audio();
  audio.preload = 'metadata';

  const els = {
    trackList: $('trackList'),
    trackCount: $('trackCount'),
    trackSearch: $('trackSearch'),
    emptyState: $('emptyState'),
    playerBar: $('playerBar'),
    btnPlay: $('btnPlay'),
    btnPrev: $('btnPrev'),
    btnNext: $('btnNext'),
    btnShuffle: $('btnShuffle'),
    btnRepeat: $('btnRepeat'),
    playIconUse: $('playIconUse'),
    nowCover: $('nowCover'),
    nowTitle: $('nowTitle'),
    nowArtist: $('nowArtist'),
    seek: $('seek'),
    timeCur: $('timeCur'),
    timeDur: $('timeDur'),
    volume: $('volume'),
    volumeWrap: document.querySelector('.volume'),
    toast: $('toast'),
    repoLink: $('repoLink'),
    heroListen: $('heroListen'),
  };

  const STORE = 'gomazing-music-v1';
  const DEFAULT_TITLE = 'GOMAZING Music — музыка сервера';

  const state = {
    tracks: [],
    filtered: [],
    current: -1,
    playing: false,
    shuffle: false,
    repeat: 0,
    queue: [],
    queuePos: 0,
    volume: 0.8,
    query: '',
    seeking: false,
    loaded: false,
  };

  /* ---------- helpers ---------- */

  const fmtTime = (value) => {
    let sec = Number(value);
    if (!Number.isFinite(sec) || sec < 0) sec = 0;
    sec = Math.floor(sec);
    return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, '0')}`;
  };

  const pluralTracks = (n) => {
    const m10 = n % 10;
    const m100 = n % 100;
    if (m10 === 1 && m100 !== 11) return 'трек';
    if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return 'трека';
    return 'треков';
  };

  const coverBackground = (track) => {
    const h = ((Number(track.id) || 1) * 47 + 212) % 360;
    return `radial-gradient(circle at 30% 25%, hsl(${h} 100% 78% / .95), transparent 56%),` +
      `linear-gradient(135deg, hsl(${h} 82% 48%), hsl(${(h + 72) % 360} 90% 54%) 52%, hsl(${(h + 152) % 360} 85% 42%))`;
  };

  let toastTimer = 0;
  const showToast = (text) => {
    els.toast.textContent = text;
    els.toast.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => els.toast.classList.remove('show'), 3400);
  };

  const savePrefs = () => {
    try {
      localStorage.setItem(STORE, JSON.stringify({
        volume: state.volume,
        shuffle: state.shuffle,
        repeat: state.repeat,
      }));
    } catch (err) { /* private mode / storage disabled */ }
  };

  const loadPrefs = () => {
    try {
      const saved = JSON.parse(localStorage.getItem(STORE) || '{}');
      if (typeof saved.volume === 'number' && Number.isFinite(saved.volume)) {
        state.volume = Math.min(1, Math.max(0, saved.volume));
      }
      if (typeof saved.shuffle === 'boolean') state.shuffle = saved.shuffle;
      if ([0, 1, 2].includes(saved.repeat)) state.repeat = saved.repeat;
    } catch (err) { /* ignore broken prefs */ }
  };

  /* ---------- UI sync ---------- */

  const applyVolume = () => {
    audio.volume = Math.min(1, Math.max(0, state.volume));
    const percent = Math.round(state.volume * 100);
    els.volume.value = String(percent);
    els.volume.style.setProperty('--p', percent + '%');
    els.volume.setAttribute('aria-valuetext', percent + '%');
    els.volumeWrap.classList.toggle('is-muted', percent === 0);
  };

  const syncModeButtons = () => {
    els.btnShuffle.classList.toggle('is-on', state.shuffle);
    els.btnShuffle.setAttribute('aria-pressed', state.shuffle ? 'true' : 'false');
    els.btnShuffle.title = state.shuffle ? 'Перемешивание: включено' : 'Перемешивание: выключено';

    const names = ['выключен', 'повтор всех', 'повтор одного'];
    els.btnRepeat.classList.toggle('is-on', state.repeat !== 0);
    els.btnRepeat.classList.toggle('mode-one', state.repeat === 2);
    els.btnRepeat.title = 'Повтор: ' + names[state.repeat];
    els.btnRepeat.setAttribute('aria-label', 'Повтор: ' + names[state.repeat]);
  };

  const syncPlayButton = () => {
    els.playIconUse.setAttribute('href', state.playing ? '#i-pause' : '#i-play');
    const label = state.playing ? 'Пауза' : 'Воспроизвести';
    els.btnPlay.setAttribute('aria-label', label);
    els.btnPlay.title = label + ' (Пробел)';
  };

  const syncNowPlaying = () => {
    const track = state.tracks[state.current];
    if (!track) {
      els.nowTitle.textContent = '—';
      els.nowArtist.textContent = 'Выбери трек';
      els.nowCover.style.background = '';
      document.title = DEFAULT_TITLE;
      return;
    }
    els.nowTitle.textContent = track.title;
    els.nowArtist.textContent = track.artist || 'GOMAZING';
    els.nowCover.style.background = coverBackground(track);
    const duration = Number.isFinite(audio.duration) && audio.duration > 0
      ? audio.duration
      : track.duration_ms / 1000;
    els.timeDur.textContent = fmtTime(duration);
    document.title = (state.playing ? '▶ ' : '') + track.title + ' — GOMAZING Music';
  };

  const syncTimeline = () => {
    const track = state.tracks[state.current];
    const duration = Number.isFinite(audio.duration) && audio.duration > 0
      ? audio.duration
      : track ? track.duration_ms / 1000 : 0;
    const current = Number.isFinite(audio.currentTime) ? audio.currentTime : 0;
    els.timeDur.textContent = fmtTime(duration);
    els.timeCur.textContent = fmtTime(current);
    if (!state.seeking) {
      const ratio = duration > 0 ? Math.min(1, Math.max(0, current / duration)) : 0;
      els.seek.value = String(Math.round(ratio * 1000));
      els.seek.style.setProperty('--p', (ratio * 100) + '%');
    }
    els.seek.setAttribute('aria-valuetext', `${fmtTime(current)} из ${fmtTime(duration)}`);
  };

  const updateMediaSession = (track) => {
    if (!('mediaSession' in navigator) || typeof MediaMetadata === 'undefined') return;
    try {
      if (track) {
        navigator.mediaSession.metadata = new MediaMetadata({
          title: track.title,
          artist: track.artist || 'GOMAZING',
          album: 'GOMAZING Music',
        });
      }
      navigator.mediaSession.playbackState = state.playing ? 'playing' : (track ? 'paused' : 'none');
    } catch (err) { /* not critical */ }
  };

  /* ---------- rendering ---------- */

  const renderTracks = () => {
    const total = state.tracks.length;
    const items = state.filtered;
    els.trackCount.textContent = state.query
      ? `Найдено ${items.length} из ${total}`
      : `${total} ${pluralTracks(total)}`;

    els.trackList.textContent = '';

    if (state.loaded && total === 0) {
      els.emptyState.hidden = false;
      els.emptyState.innerHTML =
        '<strong>Каталог пока пуст.</strong><br>Добавь MP3 в папку <code>music/</code> и запись в <code>tools/catalog.json</code> — после публикации трек появится здесь и в игре.';
      return;
    }
    if (!items.length) {
      els.emptyState.hidden = false;
      els.emptyState.textContent = 'По запросу ничего не нашлось. Попробуй другое название или исполнителя.';
      return;
    }
    els.emptyState.hidden = true;

    const frag = document.createDocumentFragment();
    for (const idx of items) {
      const track = state.tracks[idx];
      const active = idx === state.current;
      const isPlaying = active && state.playing;

      const li = document.createElement('li');
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'track' + (active ? ' active' : '') + (isPlaying ? ' playing' : '');
      btn.setAttribute('aria-label',
        `${isPlaying ? 'Пауза' : 'Воспроизвести'}: ${track.title} — ${track.artist || 'без исполнителя'}`);

      const play = document.createElement('span');
      play.className = 'track-play';
      play.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><use href="${isPlaying ? '#i-pause' : '#i-play'}"></use></svg>`;

      const info = document.createElement('span');
      info.className = 'track-info';
      const title = document.createElement('span');
      title.className = 'track-title';
      title.textContent = track.title;
      const artist = document.createElement('span');
      artist.className = 'track-artist';
      artist.textContent = track.artist || 'GOMAZING';
      info.append(title, artist);

      const idBadge = document.createElement('span');
      idBadge.className = 'track-id';
      idBadge.textContent = '#' + track.id;

      const dur = document.createElement('span');
      dur.className = 'track-dur';
      dur.textContent = fmtTime(track.duration_ms / 1000);

      btn.append(play, info, idBadge, dur);
      btn.addEventListener('click', () => {
        if (idx === state.current) togglePlay();
        else playIndex(idx);
      });

      li.append(btn);
      frag.append(li);
    }
    els.trackList.append(frag);
  };

  /* ---------- queue and playback ---------- */

  const shuffled = (arr) => {
    const copy = arr.slice();
    for (let i = copy.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [copy[i], copy[j]] = [copy[j], copy[i]];
    }
    return copy;
  };

  const rebuildQueue = (keepCurrent) => {
    if (!state.shuffle) {
      state.queue = state.tracks.map((_, i) => i);
      state.queuePos = Math.max(0, state.current);
      return;
    }
    const current = keepCurrent ? state.current : -1;
    let rest = state.tracks.map((_, i) => i).filter((i) => i !== current);
    rest = shuffled(rest);
    state.queue = current >= 0 ? [current, ...rest] : rest;
    state.queuePos = 0;
  };

  const srcFor = (track) => {
    let src = track.src;
    if (track.rev) src += (src.includes('?') ? '&' : '?') + 'v=' + encodeURIComponent(track.rev);
    return src;
  };

  const markPlaybackChanged = () => {
    syncPlayButton();
    syncNowPlaying();
    updateMediaSession(state.tracks[state.current]);
    renderTracks();
  };

  const playIndex = (index, autoplay = true) => {
    if (index < 0 || index >= state.tracks.length) return;
    const track = state.tracks[index];
    const sameSource = state.current === index && !!audio.src;

    state.current = index;
    if (!sameSource) {
      audio.src = srcFor(track);
      audio.load();
      updateMediaSession(track);
    } else if (audio.ended) {
      try { audio.currentTime = 0; } catch (err) { /* ignore */ }
    }

    if (state.shuffle) {
      const pos = state.queue.indexOf(index);
      if (pos < 0) rebuildQueue(true);
      state.queuePos = Math.max(0, state.queue.indexOf(index));
    } else {
      state.queue = state.tracks.map((_, i) => i);
      state.queuePos = index;
    }

    syncNowPlaying();
    syncTimeline();
    renderTracks();

    if (autoplay) {
      const promise = audio.play();
      if (promise && typeof promise.catch === 'function') {
        promise.catch(() => {
          // Autoplay policy or a media error: the 'play' event will not fire.
          showToast('Не удалось включить воспроизведение. Нажми Play ещё раз.');
          state.playing = false;
          markPlaybackChanged();
        });
      }
    }
  };

  const togglePlay = () => {
    if (!state.tracks.length) return;
    if (state.current < 0) {
      playIndex(0);
      return;
    }
    if (audio.paused) {
      if (audio.ended) {
        try { audio.currentTime = 0; } catch (err) { /* ignore */ }
      }
      const promise = audio.play();
      if (promise && typeof promise.catch === 'function') {
        promise.catch(() => showToast('Не удалось включить воспроизведение. Нажми Play ещё раз.'));
      }
    } else {
      audio.pause();
    }
  };

  const stopAtEnd = () => {
    audio.pause();
    try { audio.currentTime = 0; } catch (err) { /* ignore */ }
    state.playing = false;
    markPlaybackChanged();
    syncTimeline();
  };

  const next = (auto = false) => {
    const total = state.tracks.length;
    if (!total) return;
    if (state.current < 0) {
      playIndex(0);
      return;
    }

    if (state.shuffle) {
      if (state.queuePos + 1 < state.queue.length) {
        state.queuePos += 1;
        playIndex(state.queue[state.queuePos]);
        return;
      }
      if (auto && state.repeat === 0) {
        stopAtEnd();
        return;
      }
      const fresh = shuffled(state.tracks.map((_, i) => i));
      if (total > 1 && fresh[0] === state.current) {
        [fresh[0], fresh[1]] = [fresh[1], fresh[0]];
      }
      state.queue = fresh;
      state.queuePos = 0;
      playIndex(fresh[0]);
      return;
    }

    let index = state.current + 1;
    if (index >= total) {
      if (auto && state.repeat === 0) {
        stopAtEnd();
        return;
      }
      index = 0;
    }
    playIndex(index);
  };

  const prev = () => {
    const total = state.tracks.length;
    if (!total) return;
    if (state.current < 0) return;
    if (audio.currentTime > 3) {
      audio.currentTime = 0;
      syncTimeline();
      return;
    }
    if (state.shuffle) {
      if (state.queuePos > 0) state.queuePos -= 1;
      else state.queuePos = Math.max(0, state.queue.length - 1);
      playIndex(state.queue[state.queuePos]);
      return;
    }
    playIndex((state.current - 1 + total) % total);
  };

  /* ---------- events ---------- */

  audio.addEventListener('play', () => {
    state.playing = true;
    markPlaybackChanged();
  });
  audio.addEventListener('pause', () => {
    state.playing = false;
    markPlaybackChanged();
  });
  audio.addEventListener('ended', () => {
    if (state.repeat === 2) {
      try { audio.currentTime = 0; } catch (err) { /* ignore */ }
      const promise = audio.play();
      if (promise && typeof promise.catch === 'function') promise.catch(() => {});
      return;
    }
    next(true);
  });
  audio.addEventListener('timeupdate', syncTimeline);
  audio.addEventListener('durationchange', syncTimeline);
  audio.addEventListener('loadedmetadata', syncTimeline);
  audio.addEventListener('error', () => {
    if (!audio.src) return;
    const track = state.tracks[state.current];
    showToast(`Не удалось загрузить трек${track ? ' «' + track.title + '»' : ''}. Проверь соединение и обнови страницу.`);
    state.playing = false;
    markPlaybackChanged();
  });

  els.btnPlay.addEventListener('click', togglePlay);
  els.btnNext.addEventListener('click', () => next(false));
  els.btnPrev.addEventListener('click', prev);

  els.btnShuffle.addEventListener('click', () => {
    state.shuffle = !state.shuffle;
    rebuildQueue(true);
    savePrefs();
    syncModeButtons();
  });

  els.btnRepeat.addEventListener('click', () => {
    state.repeat = (state.repeat + 1) % 3;
    savePrefs();
    syncModeButtons();
  });

  els.volume.addEventListener('input', () => {
    state.volume = Math.min(1, Math.max(0, Number(els.volume.value) / 100));
    applyVolume();
    savePrefs();
  });

  els.seek.addEventListener('pointerdown', () => { state.seeking = true; });
  window.addEventListener('pointerup', () => {
    if (state.seeking) {
      state.seeking = false;
      syncTimeline();
    }
  });
  els.seek.addEventListener('input', () => {
    const track = state.tracks[state.current];
    const duration = Number.isFinite(audio.duration) && audio.duration > 0
      ? audio.duration
      : track ? track.duration_ms / 1000 : 0;
    const ratio = Number(els.seek.value) / 1000;
    els.seek.style.setProperty('--p', (ratio * 100) + '%');
    if (duration > 0 && audio.readyState > 0) {
      audio.currentTime = ratio * duration;
      els.timeCur.textContent = fmtTime(ratio * duration);
    }
  });
  els.seek.addEventListener('change', () => {
    state.seeking = false;
    syncTimeline();
  });

  els.trackSearch.addEventListener('input', () => {
    state.query = els.trackSearch.value.trim().toLowerCase();
    applyFilter();
    renderTracks();
  });

  els.heroListen.addEventListener('click', () => {
    if (!state.loaded || !state.tracks.length) return;
    if (state.current < 0) playIndex(0);
    else if (audio.paused) togglePlay();
  });

  document.addEventListener('keydown', (event) => {
    if (event.code !== 'Space' || event.ctrlKey || event.metaKey || event.altKey) return;
    const target = event.target;
    const tag = target && target.tagName ? target.tagName : '';
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || tag === 'BUTTON' || tag === 'A') return;
    if (target && target.isContentEditable) return;
    if (!state.loaded || !state.tracks.length) return;
    event.preventDefault();
    togglePlay();
  });

  if ('mediaSession' in navigator) {
    try {
      navigator.mediaSession.setActionHandler('play', () => togglePlay());
      navigator.mediaSession.setActionHandler('pause', () => audio.pause());
      navigator.mediaSession.setActionHandler('previoustrack', () => prev());
      navigator.mediaSession.setActionHandler('nexttrack', () => next(false));
      navigator.mediaSession.setActionHandler('seekto', (details) => {
        if (typeof details.seekTime === 'number' && Number.isFinite(audio.duration)) {
          audio.currentTime = Math.min(audio.duration, Math.max(0, details.seekTime));
        }
      });
    } catch (err) { /* not critical */ }
  }

  const applyFilter = () => {
    if (!state.query) {
      state.filtered = state.tracks.map((_, i) => i);
      return;
    }
    state.filtered = state.tracks
      .map((_, i) => i)
      .filter((i) => {
        const track = state.tracks[i];
        return `${track.title} ${track.artist || ''}`.toLowerCase().includes(state.query);
      });
  };

  const initRepoLink = () => {
    const host = location.hostname;
    const parts = location.pathname.split('/').filter(Boolean);
    if (host.endsWith('.github.io')) {
      const owner = host.split('.')[0];
      const repo = parts.length ? parts[0] : owner + '.github.io';
      els.repoLink.href = `https://github.com/${owner}/${repo}`;
    } else {
      els.repoLink.hidden = true;
    }
  };

  const loadCatalog = async () => {
    try {
      const response = await fetch('tracks.json', { cache: 'no-store' });
      if (!response.ok) throw new Error('HTTP ' + response.status);
      const data = await response.json();
      const list = Array.isArray(data.tracks) ? data.tracks : [];
      state.tracks = list
        .filter((track) => track && typeof track.src === 'string' && typeof track.title === 'string')
        .map((track, i) => ({
          id: Number.isFinite(Number(track.id)) ? Number(track.id) : i + 1,
          title: String(track.title),
          artist: track.artist ? String(track.artist) : '',
          duration_ms: Number(track.duration_ms) > 0 ? Number(track.duration_ms) : 0,
          src: String(track.src),
          rev: track.rev ? String(track.rev) : '',
        }));
    } catch (err) {
      state.tracks = [];
      state.filtered = [];
      state.loaded = true;
      els.trackCount.textContent = 'нет данных';
      els.emptyState.hidden = false;
      els.emptyState.innerHTML =
        '<strong>Не удалось загрузить каталог.</strong><br>Проверь, что файл <code>tracks.json</code> опубликован рядом с сайтом, и обнови страницу.';
      return;
    }

    state.loaded = true;
    applyFilter();
    if (state.shuffle) rebuildQueue(false);
    else {
      state.queue = state.tracks.map((_, i) => i);
      state.queuePos = 0;
    }
    renderTracks();
    syncModeButtons();
    syncPlayButton();
    syncNowPlaying();
    syncTimeline();
    if (state.tracks.length) {
      els.playerBar.hidden = false;
      document.body.classList.add('has-player');
    }
    updateMediaSession(null);
  };

  /* ---------- boot ---------- */

  initRepoLink();
  loadPrefs();
  applyVolume();
  syncModeButtons();
  syncPlayButton();
  loadCatalog();
})();
