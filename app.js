/* 습작들 — 넷플릭스식 서재. 장르 메뉴로 나눠 보기. 소리 없음(무음 원칙). 데이터는 books.js */
(() => {
  'use strict';
  const BOOKS = window.BOOKS || [];
  const GENRES = [...new Set(BOOKS.map((b) => b.genre))];
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  let current = '전체';
  let query = '';
  let activeTag = null;
  const activeFast = { audio: false, format: null };
  const HIDE_ADULT_KEY = 'library_hide_adult_v1';
  let hideAdult = false;
  try {
    hideAdult = localStorage.getItem(HIDE_ADULT_KEY) === 'true';
  } catch (e) {
    hideAdult = false;
  }

  function setHideAdult(val) {
    hideAdult = Boolean(val);
    try {
      localStorage.setItem(HIDE_ADULT_KEY, hideAdult ? 'true' : 'false');
    } catch (e) {}
    render();
  }

  const norm = (s) => (s || '').toString().toLowerCase().replace(/\s+/g, '');

  function matchesBook(b) {
    if (hideAdult && b.adult) return false;
    if (current !== '전체' && b.genre !== current) return false;
    if (activeFast.audio && !b.audio) return false;
    if (activeFast.format === 'novel' && !b.format.includes('소설')) return false;
    if (activeFast.format === 'script' && !b.format.includes('시나리오')) return false;
    if (activeTag && !(b.tags && b.tags.includes(activeTag))) return false;
    if (query) {
      const nq = norm(query);
      const text = [b.title, b.subtitle, b.synopsis, b.genre, b.format, ...(b.tags || [])].join(' ');
      if (!norm(text).includes(nq)) return false;
    }
    return true;
  }

  const isFiltering = () => Boolean(query || activeFast.audio || activeFast.format || activeTag);
  const shown = () => BOOKS.filter(matchesBook);

  // Each reader saves {chapterTitle, pageIndex, totalPages, updatedAt} under its own key on this same origin
  function progress(b) {
    try {
      const p = JSON.parse(localStorage.getItem(b.key) || 'null');
      // 리더가 마지막 '끝' 페이지에 닿으면 finishedAt을 남긴다. 다시 읽기 시작하면 리더가 지운다
      if (p && p.finishedAt) return { done: true, pct: 100, where: '다 읽음', at: p.finishedAt };
      if (!p || !p.totalPages || !(p.pageIndex > 0)) return null;
      return { pct: Math.min(100, Math.round(((p.pageIndex + 1) / p.totalPages) * 100)), where: p.chapterTitle || '', at: p.updatedAt || 0 };
    } catch (e) { return null; }
  }

  const banner = (b) => `<span class="banner ${b.format.includes('시나리오') ? 'is-script' : 'is-novel'}">${esc(b.format)}</span>` +
    (b.adult ? '<span class="age19" title="19세 이상">19</span>' : '');
  // 읽기·듣기 시간은 tools/build-pages.mjs가 만든 book-stats.js에서 (듣기는 남자 목소리 1.3배 기준)
  const STATS = window.BOOK_STATS || {};
  const time = (b) => { const s = STATS[b.id]; return s ? [`읽기 약 ${s.read}분`, s.listen ? `듣기 약 ${s.listen}분` : ''] : []; };
  const meta = (b) => [b.genre, b.format, `${b.chapters}장`, ...time(b), b.year].filter(Boolean).map((s) => `<span class="nw">${esc(s)}</span>`).join('<i>·</i>');

  function readButtons(b) {
    const pr = progress(b);
    if (pr && pr.done) return `<a class="btn btn-play" href="${b.url}?restart=1">↺ 처음부터 다시</a><span class="hint">다 읽음</span>`;
    return `<a class="btn btn-play" href="${b.url}">▶ ${pr ? '이어 읽기' : '읽기'}</a>` +
      (pr ? `<span class="hint">${esc(pr.where)} · ${pr.pct}%</span>` : '');
  }

  function renderMenu() {
    const menuEl = $('menu');
    if (!menuEl) return;
    menuEl.innerHTML = ['전체', ...GENRES].map((g) =>
      `<button type="button" class="chip ${g === current ? 'on' : ''}" data-genre="${esc(g)}" aria-pressed="${g === current}">${esc(g)}</button>`).join('');
  }

  function renderFastFilters() {
    const fastEl = $('fastFilters');
    if (!fastEl) return;
    fastEl.innerHTML = `
      <button type="button" class="chip ${activeFast.audio ? 'on' : ''}" data-fast="audio" aria-pressed="${activeFast.audio}">오디오북</button>
      <button type="button" class="chip ${activeFast.format === 'novel' ? 'on' : ''}" data-fast="novel" aria-pressed="${activeFast.format === 'novel'}">소설</button>
      <button type="button" class="chip ${activeFast.format === 'script' ? 'on' : ''}" data-fast="script" aria-pressed="${activeFast.format === 'script'}">시나리오</button>
      <button type="button" class="chip chip-adult ${hideAdult ? 'on' : ''}" id="toggleAdult" aria-pressed="${hideAdult}">19 숨기기</button>
    `;
  }

  function renderTagFilter() {
    const wrap = $('tagFilterWrap');
    if (!wrap) return;
    if (activeTag) {
      wrap.innerHTML = `<button type="button" class="chip chip-tag on" data-tag-clear aria-label="${esc(activeTag)} 태그 필터 해제">#${esc(activeTag)} <span class="tag-x" aria-hidden="true">✕</span></button>`;
      wrap.classList.remove('hidden');
    } else {
      wrap.innerHTML = '';
      wrap.classList.add('hidden');
    }
  }

  function updateSearchClearBtn() {
    const clearBtn = $('searchClear');
    if (!clearBtn) return;
    if (query) clearBtn.classList.remove('hidden');
    else clearBtn.classList.add('hidden');
  }

  function renderHero() {
    const heroEl = $('hero');
    if (!heroEl) return;
    if (isFiltering()) {
      heroEl.innerHTML = '';
      heroEl.classList.add('hidden');
      return;
    }
    heroEl.classList.remove('hidden');
    const b = shown()[0];
    if (!b) { heroEl.innerHTML = ''; heroEl.classList.add('hidden'); return; }
    heroEl.innerHTML = `
      <div class="hero-bg" style="background-image:url('${b.cover}')"></div>
      <div class="hero-inner">
        <button class="hero-poster" data-book="${b.id}" aria-label="${esc(b.title)} 정보">
          <img src="${b.cover}" alt="" width="600" height="900">${banner(b)}
        </button>
        <div class="hero-text">
          <p class="kicker">${current === '전체' ? '새로 펴냄' : esc(b.genre)}</p>
          <h1 class="hero-title">${esc(b.title)}</h1>
          ${b.subtitle ? `<p class="hero-sub">${esc(b.subtitle)}</p>` : ''}
          <p class="meta">${meta(b)}</p>
          <p class="hero-syn">${esc(b.synopsis)}</p>
          <div class="actions">${readButtons(b)}<button class="btn btn-info" data-book="${b.id}">ⓘ 정보</button></div>
        </div>
      </div>`;
  }

  const card = (b) => `
    <button class="card" data-book="${b.id}" aria-label="${esc(b.title)} — ${esc(b.genre)}, ${esc(b.format)}">
      <img src="${b.cover}" alt="" loading="lazy" width="600" height="900">
      ${banner(b)}
      ${(progress(b) || {}).done ? '<span class="done-badge">다 읽음</span>' : ''}
    </button>`;

  function continueCards(list) {
    return list.map((b) => ({ b, pr: progress(b) })).filter((x) => x.pr && !x.pr.done).sort((x, y) => y.pr.at - x.pr.at).map(({ b, pr }) => `
      <a class="card card-cont" href="${b.url}" aria-label="${esc(b.title)} 이어 읽기, ${pr.pct}%">
        <img src="${b.cover}" alt="" loading="lazy" width="600" height="900">
        ${banner(b)}
        <span class="cont-info"><b>${esc(b.title)}</b>${esc(pr.where)}</span>
        <span class="bar"><i style="width:${pr.pct}%"></i></span>
      </a>`);
  }

  function renderRows() {
    const list = shown();
    const rowsEl = $('rows');
    if (!rowsEl) return;

    if (isFiltering()) {
      if (list.length === 0) {
        rowsEl.innerHTML = `
          <div class="empty-state">
            <p class="empty-msg">찾는 작품이 없어요</p>
            <button type="button" class="btn btn-reset" id="resetBtn">초기화</button>
          </div>`;
        return;
      }
      rowsEl.innerHTML = `
        <section class="row">
          <h2>검색 결과</h2>
          <div class="track">${list.map(card).join('')}</div>
        </section>`;
      return;
    }

    const genres = current === '전체' ? GENRES : [current];
    const rows = [['이어 읽기', continueCards(list)], ...genres.map((g) => [g, list.filter((b) => b.genre === g).map(card)]), ['다 읽은 작품', list.filter((b) => (progress(b) || {}).done).map(card)]];
    rowsEl.innerHTML = rows.filter(([, c]) => c.length).map(([t, c]) =>
      `<section class="row"><h2>${esc(t)}</h2><div class="track">${c.join('')}</div></section>`).join('');
  }

  function render() {
    renderMenu();
    renderFastFilters();
    renderTagFilter();
    renderHero();
    renderRows();
  }

  function openSheet(id) {
    const b = BOOKS.find((x) => x.id === id);
    if (!b) return;

    if (hideAdult && b.adult) {
      $('sheetPanel').innerHTML = `
        <button class="sheet-x" data-close aria-label="닫기">✕</button>
        <div class="adult-notice">
          <div class="adult-notice-badge" aria-hidden="true">19</div>
          <p class="adult-notice-msg" id="sheetTitle">19세 이상 작품이에요. 숨기기를 끄면 볼 수 있어요</p>
          <div class="adult-notice-actions">
            <button type="button" class="btn btn-play" id="revealAdultBtn" data-book="${b.id}">보기</button>
          </div>
        </div>`;
      $('sheet').classList.remove('hidden');
      document.body.classList.add('noscroll');
      const btn = $('revealAdultBtn');
      if (btn) btn.focus();
      if (location.hash !== '#' + id) { history.pushState({ sheet: id }, '', '#' + id); pushed = true; }
      return;
    }

    $('sheetPanel').innerHTML = `
      <button class="sheet-x" data-close aria-label="닫기">✕</button>
      <div class="sheet-head">
        <div class="sheet-poster"><img src="${b.cover}" alt="" width="600" height="900">${banner(b)}</div>
        <div>
          <p class="kicker">${esc(b.genre)}</p>
          <h2 id="sheetTitle" class="sheet-title">${esc(b.title)}</h2>
          ${b.subtitle ? `<p class="hero-sub">${esc(b.subtitle)}</p>` : ''}
          <p class="meta">${meta(b)}</p>
          <div class="actions">${readButtons(b)}</div>
        </div>
      </div>
      <p class="sheet-syn">${esc(b.synopsis)}</p>
      <div class="tags">${b.tags.map((t) => `<button type="button" class="tag-btn" data-tag="${esc(t)}">${esc(t)}</button>`).join('')}</div>
      <p class="share"><button class="btn btn-ghost btn-share" data-share="${b.id}">🔗 링크 복사</button><span class="share-msg" role="status" aria-live="polite"></span></p>`;
    $('sheet').classList.remove('hidden');
    document.body.classList.add('noscroll');
    $('sheetPanel').querySelector('.sheet-x').focus();
    // 작품 주소: /#id — 공유하면 그 작품 정보 창이 바로 열린다. 뒤로 가기로 닫힘
    if (location.hash !== '#' + id) { history.pushState({ sheet: id }, '', '#' + id); pushed = true; }
  }

  let pushed = false;
  function hideSheet() {
    $('sheet').classList.add('hidden');
    document.body.classList.remove('noscroll');
  }
  function closeSheet() {
    if ($('sheet').classList.contains('hidden')) return;
    hideSheet();
    if (pushed) { pushed = false; history.back(); }
    else if (location.hash) history.replaceState(null, '', location.pathname + location.search);
  }
  function handleHash() {
    pushed = false;
    const id = decodeURIComponent(location.hash.slice(1));
    if (id && BOOKS.some((b) => b.id === id)) openSheet(id); else hideSheet();
  }
  window.addEventListener('popstate', handleHash);
  window.addEventListener('hashchange', handleHash);

  async function copyLink(id, btn) {
    const url = location.origin + '/book/' + encodeURIComponent(id) + '.html'; // 미리보기(표지·소개)가 뜨는 주소
    const msg = btn.parentNode.querySelector('.share-msg');
    try { await navigator.clipboard.writeText(url); msg.textContent = '복사했어요'; }
    catch (e) { window.prompt('이 주소를 복사하세요', url); }
    setTimeout(() => { msg.textContent = ''; }, 2000);
  }

  function resetAll() {
    query = '';
    const input = $('searchInput');
    if (input) input.value = '';
    updateSearchClearBtn();
    activeTag = null;
    activeFast.audio = false;
    activeFast.format = null;
    current = '전체';
    render();
    window.scrollTo({ top: 0 });
  }

  document.addEventListener('click', (e) => {
    const sh = e.target.closest('[data-share]');
    if (sh) { copyLink(sh.getAttribute('data-share'), sh); return; }
    const reset = e.target.closest('#resetBtn');
    if (reset) {
      resetAll();
      return;
    }
    const clearSearch = e.target.closest('#searchClear');
    if (clearSearch) {
      query = '';
      const input = $('searchInput');
      if (input) {
        input.value = '';
        input.focus();
      }
      updateSearchClearBtn();
      render();
      return;
    }
    const tagClear = e.target.closest('[data-tag-clear]');
    if (tagClear) {
      activeTag = null;
      render();
      return;
    }
    const adultToggle = e.target.closest('#toggleAdult');
    if (adultToggle) {
      setHideAdult(!hideAdult);
      return;
    }
    const rev = e.target.closest('#revealAdultBtn');
    if (rev) {
      const bookId = rev.getAttribute('data-book');
      setHideAdult(false);
      openSheet(bookId);
      return;
    }
    const tagBtn = e.target.closest('[data-tag]');
    if (tagBtn) {
      activeTag = tagBtn.getAttribute('data-tag');
      closeSheet();
      render();
      window.scrollTo({ top: 0 });
      return;
    }
    const fastBtn = e.target.closest('[data-fast]');
    if (fastBtn) {
      const type = fastBtn.getAttribute('data-fast');
      if (type === 'audio') {
        activeFast.audio = !activeFast.audio;
      } else if (type === 'novel') {
        activeFast.format = activeFast.format === 'novel' ? null : 'novel';
      } else if (type === 'script') {
        activeFast.format = activeFast.format === 'script' ? null : 'script';
      }
      render();
      return;
    }
    const t = e.target.closest('[data-book],[data-close],[data-genre]');
    if (!t) return;
    if (t.hasAttribute('data-genre')) {
      current = t.getAttribute('data-genre');
      render();
      window.scrollTo({ top: 0 });
    } else if (t.hasAttribute('data-close')) {
      closeSheet();
    } else {
      openSheet(t.getAttribute('data-book'));
    }
  });

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      if (!$('sheet').classList.contains('hidden')) {
        closeSheet();
      } else if (query || ($('searchInput') && $('searchInput').value)) {
        query = '';
        const input = $('searchInput');
        if (input) {
          input.value = '';
          input.focus();
        }
        updateSearchClearBtn();
        render();
      }
    }
  });

  const searchInput = $('searchInput');
  if (searchInput) {
    searchInput.addEventListener('input', (e) => {
      query = e.target.value.trim();
      updateSearchClearBtn();
      render();
    });
  }

  // Coming back from a reader (bfcache) → refresh progress
  window.addEventListener('pageshow', render);

  render();
  // 링크로 상세 열기: /#naranhi
  if (location.hash.length > 1) openSheet(decodeURIComponent(location.hash.slice(1))); // 공유 주소로 들어옴: 닫으면 주소만 지움
})();
