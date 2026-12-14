// 사용: node tools/check-books.mjs
// 온라인 확인: node tools/check-books.mjs --online
// 엄격 모드(경고도 실패 처리): node tools/check-books.mjs --strict
// 실패한 작품은 한국어 오류를 출력하고 종료 코드 1을 반환합니다.
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const lib = path.join(root, 'books'); // 서재 본체 폴더
const booksPath = path.join(lib, 'books.js');
const statsPath = path.join(lib, 'book-stats.js');
const online = process.argv.includes('--online');
const strict = process.argv.includes('--strict');
const errors = [];
const warnings = [];
const seen = { id: new Map(), key: new Map(), url: new Map() };
// status(선택): 'unfinished'면 미완성 서재(종이 서재)에만 보인다
const required = ['id', 'title', 'genre', 'format', 'chapters', 'audio', 'year', 'url', 'cover', 'key', 'tags', 'synopsis'];

// 의도적으로 id와 url/cover/key 슬러그가 다른 작품 예외 허용 목록
const SLUG_ALIASES = {
  naranhi: ['side-by-side'],
  whereabouts: ['whereabouts-of-what-we-loved'],
  'cold-reader': ['last-bloodline'],
};

function issue(list, i, message) { list.push(`  ${i + 1}번 작품: ${message}`); }
function duplicateCheck(field, value, i) {
  if (typeof value !== 'string' || !value) return;
  if (seen[field].has(value)) {
    issue(errors, i, `중복 ${field}: ${value} (다른 작품과 겹침)`);
    issue(errors, seen[field].get(value), `중복 ${field}: ${value} (다른 작품과 겹침)`);
  } else seen[field].set(value, i);
}

function loadWindowGlobal(filePath, globalKey) {
  const source = fs.readFileSync(filePath, 'utf8');
  const sandbox = Object.create(null);
  sandbox.window = Object.create(null);
  vm.runInNewContext(source, sandbox, { timeout: 1000, filename: path.basename(filePath) });
  return sandbox.window[globalKey];
}

let books;
try {
  books = loadWindowGlobal(booksPath, 'BOOKS');
  if (!Array.isArray(books)) throw new Error('window.BOOKS가 배열이 아닙니다.');
} catch (e) {
  console.error(`books.js 읽기 실패: ${e.message}`);
  process.exit(1);
}

let bookStats = null;
if (fs.existsSync(statsPath)) {
  try {
    bookStats = loadWindowGlobal(statsPath, 'BOOK_STATS');
    if (!bookStats || typeof bookStats !== 'object' || Array.isArray(bookStats)) {
      throw new Error('window.BOOK_STATS가 객체가 아닙니다.');
    }
  } catch (e) {
    console.error(`book-stats.js 읽기 실패: ${e.message}`);
    process.exit(1);
  }
}

if (books.length === 0) console.error('작품 목록이 비어 있습니다.');
for (const [i, book] of books.entries()) {
  const start = errors.length;
  if (!book || typeof book !== 'object' || Array.isArray(book)) {
    issue(errors, i, '작품 정보가 객체가 아닙니다.');
  } else {
    for (const field of required) if (!(field in book)) issue(errors, i, `필수 필드 누락: ${field}`);
    for (const field of ['id', 'title', 'genre', 'year']) if (field in book && (typeof book[field] !== 'string' || !book[field].trim())) issue(errors, i, `${field}는 비어 있지 않은 문자열이어야 합니다.`);
    if ('status' in book && book.status !== 'unfinished') issue(errors, i, "status는 'unfinished'만 쓸 수 있습니다.");
    if ('format' in book && !['단편 소설', '단편 시나리오', '단편 희곡'].includes(book.format)) issue(errors, i, "format은 '단편 소설', '단편 시나리오', '단편 희곡' 중 하나여야 합니다.");
    if ('chapters' in book && (!Number.isInteger(book.chapters) || book.chapters <= 0)) issue(errors, i, 'chapters는 양의 정수여야 합니다.');
    if ('audio' in book && typeof book.audio !== 'boolean') issue(errors, i, 'audio는 boolean이어야 합니다.');
    if ('url' in book && (typeof book.url !== 'string' || !book.url.startsWith('/') || !book.url.endsWith('/'))) issue(errors, i, "url은 '/'로 시작하고 끝나야 합니다.");
    if ('cover' in book) {
      if (typeof book.cover !== 'string' || !book.cover.startsWith('covers/') || path.isAbsolute(book.cover) || book.cover.split(/[\\/]/).includes('..')) issue(errors, i, 'cover는 covers/ 아래 경로여야 합니다.');
      else if (!fs.existsSync(path.join(lib, book.cover)) || !fs.statSync(path.join(lib, book.cover)).isFile()) issue(errors, i, `표지 파일이 없습니다: ${book.cover}`);
    }
    if ('key' in book && (typeof book.key !== 'string' || !book.key.endsWith('_progress_v1'))) issue(errors, i, "key는 '_progress_v1'로 끝나야 합니다.");
    if ('tags' in book && (!Array.isArray(book.tags) || book.tags.some(tag => typeof tag !== 'string'))) issue(errors, i, 'tags는 문자열 배열이어야 합니다.');
    if ('synopsis' in book && (typeof book.synopsis !== 'string' || !book.synopsis.trim())) issue(errors, i, 'synopsis는 비어 있지 않은 문자열이어야 합니다.');
    if ('subtitle' in book && typeof book.subtitle !== 'string') issue(errors, i, 'subtitle은 문자열이어야 합니다.');
    if ('adult' in book && typeof book.adult !== 'boolean') issue(errors, i, 'adult는 boolean이어야 합니다.');
    if ('note' in book && (typeof book.note !== 'string' || !book.note.trim())) issue(errors, i, 'note(작가의 말)는 비어 있지 않은 문자열이어야 합니다.');
    if ('bible' in book) {
      const b = book.bible;
      if (typeof b !== 'string' || !b.startsWith('bibles/') || path.isAbsolute(b) || b.split(/[\\/]/).includes('..')) {
        issue(errors, i, "bible은 'bibles/' 아래 상대 경로여야 합니다.");
      } else {
        const biblePath = path.join(lib, b);
        if (!fs.existsSync(biblePath) || !fs.statSync(biblePath).isFile()) {
          issue(errors, i, `설정 바이블 파일이 없습니다: ${b}`);
        } else {
          // 바이블이 다른 작품 것이면 잡아낸다 (work: 블록의 id)
          const workId = (fs.readFileSync(biblePath, 'utf8').match(/^work:\s*\n(?:[ \t]+.*\n)*?[ \t]+id:[ \t]*['"]?([\w-]+)/m) || [])[1];
          if (workId && workId !== book.id) issue(errors, i, `bible 파일의 work.id='${workId}'가 작품 id='${book.id}'와 다릅니다.`);
        }
      }
    }
    for (const field of ['id', 'key', 'url']) if (field in book) duplicateCheck(field, book[field], i);

    // 1. book-stats.js 실제 장 수 일치 검사 (결정론적 게이트)
    if (bookStats && typeof book.id === 'string' && book.id) {
      const stat = bookStats[book.id];
      if (!stat) {
        issue(warnings, i, `book-stats.js에 '${book.id}' 통계가 없습니다 (tools/build-pages.mjs 실행 필요).`);
      } else if (Array.isArray(stat.chapters) && Number.isInteger(book.chapters)) {
        if (book.chapters !== stat.chapters.length) {
          issue(errors, i, `장 수 불일치: books.js chapters=${book.chapters}, book-stats.js 실제 장 수=${stat.chapters.length}`);
        }
      }
    }

    // 2. id / url / cover / key 이름 일관성 검사 (허용된 별칭 제외 시 경고)
    if (typeof book.id === 'string' && book.id) {
      const allowedSlugs = new Set([book.id, ...(SLUG_ALIASES[book.id] || [])]);
      const allowedKeyPrefixes = new Set([...allowedSlugs].map(s => s.replace(/-/g, '_')));

      if (typeof book.url === 'string' && book.url.startsWith('/') && book.url.endsWith('/')) {
        const urlSlug = book.url.slice(1, -1);
        if (!allowedSlugs.has(urlSlug)) {
          issue(warnings, i, `이름 불일치(url): id='${book.id}', url='${book.url}' (의도된 예외면 SLUG_ALIASES에 등록)`);
        }
      }
      if (typeof book.cover === 'string' && book.cover.startsWith('covers/')) {
        const coverSlug = path.basename(book.cover, path.extname(book.cover));
        if (!allowedSlugs.has(coverSlug)) {
          issue(warnings, i, `이름 불일치(cover): id='${book.id}', cover='${book.cover}' (의도된 예외면 SLUG_ALIASES에 등록)`);
        }
      }
      if (typeof book.key === 'string' && book.key.endsWith('_progress_v1')) {
        const keyPrefix = book.key.slice(0, -'_progress_v1'.length);
        if (!allowedKeyPrefixes.has(keyPrefix)) {
          issue(warnings, i, `이름 불일치(key): id='${book.id}', key='${book.key}' (의도된 예외면 SLUG_ALIASES에 등록)`);
        }
      }
    }
  }
  if (errors.length === start) console.log(`✓ ${book?.title ?? `${i + 1}번 작품`}${warnings.some(w => w.startsWith(`  ${i + 1}번 작품:`)) ? ' (경고)' : ''}`);
  else console.log(`✗ ${book?.title ?? `${i + 1}번 작품`}`);
  for (const line of errors.slice(start)) console.log(line);
  for (const line of warnings.filter(w => w.startsWith(`  ${i + 1}번 작품:`))) console.log(line);
}

if (books.length === 0) errors.push('작품 목록이 비어 있습니다.');
if (online) {
  for (const [i, book] of books.entries()) {
    if (typeof book?.url !== 'string' || !book.url.startsWith('/')) continue;
    const checks = [[`${book.url}`, '작품 주소']];
    if (book.audio === true) checks.push([`${book.url}audio/m/cues.json`, '오디오 큐 파일']);
    for (const [suffix, label] of checks) {
      try {
        const response = await fetch(`https://bluehhhh-byte.github.io${suffix}`, { signal: AbortSignal.timeout(15000) });
        if (response.status !== 200) issue(errors, i, `${label} HTTP ${response.status}: ${suffix}`);
      } catch (e) { issue(errors, i, `${label} 확인 실패: ${suffix} (${e.message})`); }
    }
  }
}
if (online) for (const line of errors.filter(line => line.includes('HTTP ') || line.includes('확인 실패:'))) console.log(line);
if (errors.length || (strict && warnings.length)) process.exitCode = 1;

// Summary report
const totalBooks = books.length;
console.log(`\nSummary: ${totalBooks} books checked, ${errors.length} errors, ${warnings.length} warnings`);
