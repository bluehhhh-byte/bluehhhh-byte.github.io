// 사용: node tools/build-pages.mjs   (작품을 추가·수정한 뒤, 배포 전에 한 번)
// 1) book/{id}.html — 카톡·문자에 링크를 보내면 표지·소개가 뜨는 미리보기 페이지 (열면 서재의 그 작품 창으로 이동)
// 2) covers/og/{id}.jpg — 미리보기용 JPG 표지 (webp를 못 읽는 앱 대비, Python Pillow 필요)
// 3) book-stats.js — 작품별 읽기 시간(본문 글자 수 ÷ 분당 500자)·듣기 시간(남자 목소리 1.3배 기준)·첫 문장·장 제목을 공개 리더에서 계산
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { spawnSync } from 'node:child_process';

const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1')), '..');
const SITE = 'https://bluehhhh-byte.github.io';
const LIB = path.join(ROOT, 'books'); // 서재 본체는 /books/ 아래. 공유 미리보기 book/{id}.html은 사이트 루트에 둔다(예전 링크 유지)
const CHARS_PER_MIN = 500;
const MALE_RATE = 1.3;

const ctx = { window: {} };
vm.runInNewContext(fs.readFileSync(path.join(LIB, 'books.js'), 'utf8'), ctx);
const BOOKS = ctx.window.BOOKS;
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

// 리더 원고(novel-data.js)에서 읽기 시간·첫 문장·장 제목을 함께 뽑는다
async function readInfo(b) {
  const r = await fetch(SITE + b.url + 'novel-data.js');
  if (!r.ok) throw new Error(`${b.title}: novel-data.js ${r.status}`);
  const c = { window: {} };
  vm.runInNewContext(await r.text(), c);
  const chs = c.window.NOVEL_DATA.chapters;
  const chars = chs.flatMap((ch) => ch.paragraphs).join('').replace(/\s/g, '').length;
  // 첫 문장: 장면 번호(S#)·자막 지시·대사(이름 : )를 건너뛴 첫 서술 문단의 첫 문장. books.js의 firstLine이 있으면 그것을 쓴다
  const para = chs[0].paragraphs.find((x) => !/^S#\d/.test(x) && !/^자막\s*—/.test(x) && !/^[^:]{1,24} : /.test(x)) || '';
  const sentence = (para.match(/^.+?[.!?…](?=\s|$)(?:\s.+?[.!?…](?=\s|$))?/) || [para])[0];
  return {
    read: Math.max(1, Math.round(chars / CHARS_PER_MIN)),
    firstLine: b.firstLine || (sentence.length > 80 ? sentence.split(/(?<=[.!?…])\s/)[0] : sentence),
    chapters: chs.map((ch) => ch.subtitle)
  };
}

async function listenMinutes(b) {
  if (!b.audio) return null;
  // 오디오는 audio/d(드라마판 또는 소설 낭독) 하나뿐이고 기본 속도 1.0배라 실제 길이 그대로 쓴다
  const r = await fetch(SITE + b.url + 'audio/d/cues.json');
  if (!r.ok) return null;
  const cues = await r.json();
  const sec = Object.values(cues.chapters).reduce((s, ch) => s + (ch.duration || 0), 0);
  return Math.max(1, Math.round(sec / 60));
}

function ogPage(b) {
  const url = `${SITE}/book/${b.id}.html`;
  const img = `${SITE}/books/covers/og/${b.id}.jpg`;
  const title = `${b.title}${b.subtitle ? ' — ' + b.subtitle : ''} · 단편선`;
  const desc = b.synopsis;
  return `<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(title)}</title>
<meta name="description" content="${esc(desc)}">
<link rel="canonical" href="${url}">
<meta property="og:type" content="book">
<meta property="og:site_name" content="단편선">
<meta property="og:title" content="${esc(title)}">
<meta property="og:description" content="${esc(desc)}">
<meta property="og:url" content="${url}">
<meta property="og:image" content="${img}">
<meta property="og:image:width" content="600">
<meta property="og:image:height" content="900">
<meta name="twitter:card" content="summary">
<meta http-equiv="refresh" content="0; url=/books/#${b.id}">
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#070a16;color:#e8e2d2;font-family:sans-serif}a{color:#f2dca3}</style>
</head>
<body><p><a href="/books/#${b.id}">「${esc(b.title)}」 서재에서 보기</a></p>
<script>location.replace('/books/#${b.id}');</script>
</body>
</html>
`;
}

const stats = {};
// 이전 book-stats.js 값(리더에 못 닿을 때 쓰는 백업)
const prevStats = (() => {
  try { const c = { window: {} }; vm.runInNewContext(fs.readFileSync(path.join(LIB, 'book-stats.js'), 'utf8'), c); return c.window.BOOK_STATS || {}; }
  catch (e) { return {}; }
})();
fs.mkdirSync(path.join(ROOT, 'book'), { recursive: true });
fs.mkdirSync(path.join(LIB, 'covers', 'og'), { recursive: true });
for (const b of BOOKS) {
  // 리더에 닿지 않으면(예: 비공개로 내린 작품) 이전에 만든 값을 그대로 쓴다
  let info, listen;
  try {
    [info, listen] = await Promise.all([readInfo(b), listenMinutes(b)]);
  } catch (e) {
    const prev = prevStats[b.id];
    if (!prev) throw e;
    console.warn(`! ${b.title}: 리더에 닿지 않아 이전 값을 씁니다 (${e.message})`);
    info = { read: prev.read, firstLine: prev.firstLine, chapters: prev.chapters };
    listen = prev.listen;
  }
  const read = info.read;
  stats[b.id] = { read, listen, firstLine: info.firstLine, chapters: info.chapters };
  fs.writeFileSync(path.join(ROOT, 'book', `${b.id}.html`), ogPage(b));
  const src = path.join(LIB, b.cover), dst = path.join(LIB, 'covers', 'og', `${b.id}.jpg`);
  const py = spawnSync('python', ['-c', 'import sys;from PIL import Image;Image.open(sys.argv[1]).convert("RGB").save(sys.argv[2],"JPEG",quality=85)', src, dst]);
  if (py.status !== 0) throw new Error(`${b.title}: 표지 JPG 변환 실패 ${py.stderr}`);
  console.log(`✓ ${b.title}: 읽기 ${read}분${listen ? ` · 듣기 ${listen}분` : ''} · “${info.firstLine}” · ${info.chapters.length}장`);
}
fs.writeFileSync(path.join(LIB, 'book-stats.js'),
  `// tools/build-pages.mjs가 만든 파일 — 손으로 고치지 말 것\nwindow.BOOK_STATS = ${JSON.stringify(stats, null, 2)};\n`);
// 질문 창(tools/ask-worker)이 읽는 작품 목록 — 새 작품을 넣고 이 도구를 돌리면 질문 창도 그 작품을 안다
fs.writeFileSync(path.join(LIB, 'library.json'), JSON.stringify(BOOKS.map((b) => ({
  id: b.id, title: b.title, subtitle: b.subtitle || '', format: b.format, genre: b.genre, year: b.year,
  url: b.url, bible: b.bible || '', synopsis: b.synopsis, note: b.note || '', browseTags: b.browseTags || [], themes: b.themes || [], tags: b.tags || []
})), null, 2) + '\n');
