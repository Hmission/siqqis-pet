/**
 * 硅炁控制台 — Markdown 渲染（使用全局 marked / hljs / DOMPurify）
 */

declare global {
  interface Window {
    marked?: { parse: (text: string) => string; setOptions: (opts: Record<string, unknown>) => void };
    _copyCode?: (btn: HTMLButtonElement) => void;
  }
}

export function initMarked(): void {
  if (typeof (window as unknown as { marked?: unknown }).marked !== 'undefined') {
    (window as unknown as { marked: { setOptions: (o: Record<string, unknown>) => void } }).marked.setOptions({
      breaks: true,
      gfm: true,
    });
  }
}

interface HljsApi {
  highlight: (code: string, opts: { language: string }) => { value: string };
  highlightAuto: (code: string) => { value: string };
  getLanguage: (lang: string) => unknown;
}

function highlightCode(html: string): string {
  const hljs = (window as unknown as { hljs?: HljsApi }).hljs;
  if (typeof hljs === 'undefined') return html;
  return html
    .replace(/<pre><code class="language-(\w+)">([\s\S]*?)<\/code><\/pre>/g, (match, lang, code) => {
      try {
        const decoded = code
          .replace(/&amp;/g, '&')
          .replace(/&lt;/g, '<')
          .replace(/&gt;/g, '>')
          .replace(/&quot;/g, '"');
        if (hljs.getLanguage(lang)) {
          const highlighted = hljs.highlight(decoded, { language: lang }).value;
          return '<pre><code class="hljs language-' + lang + '">' + highlighted + '</code></pre>';
        }
      } catch {
        /* ignore */
      }
      return match;
    })
    .replace(/<pre><code>([\s\S]*?)<\/code><\/pre>/g, (match, code) => {
      try {
        const decoded = code
          .replace(/&amp;/g, '&')
          .replace(/&lt;/g, '<')
          .replace(/&gt;/g, '>')
          .replace(/&quot;/g, '"');
        const highlighted = hljs.highlightAuto(decoded).value;
        return '<pre><code class="hljs">' + highlighted + '</code></pre>';
      } catch {
        /* ignore */
      }
      return match;
    });
}

function addCodeCopyBtn(html: string): string {
  return html.replace(
    /<pre><code(.*?)>([\s\S]*?)<\/code><\/pre>/g,
    (match, attrs, code) => {
      const m = attrs.match(/language-(\w+)/);
      const lang = m ? m[1] : '';
      const label = lang ? '<span class="code-lang">' + lang + '</span>' : '';
      return (
        '<div class="code-block-wrapper">' +
        '<div class="code-block-header">' +
        label +
        '<button class="code-copy-btn" onclick="window._copyCode(this)">复制</button></div>' +
        '<pre><code' +
        attrs +
        '>' +
        code +
        '</code></pre></div>'
      );
    }
  );
}

function fallbackCopy(text: string, btn: HTMLButtonElement): void {
  const ta = document.createElement('textarea');
  ta.value = text;
  ta.style.cssText = 'position:fixed;left:-9999px;';
  document.body.appendChild(ta);
  ta.select();
  try {
    document.execCommand('copy');
    btn.textContent = '✓ 已复制';
    setTimeout(() => {
      btn.textContent = '复制';
    }, 1500);
  } catch {
    /* ignore */
  }
  document.body.removeChild(ta);
}

export function setupCopyCodeHandler(): void {
  (window as unknown as { _copyCode: (btn: HTMLButtonElement) => void })._copyCode = (btn: HTMLButtonElement) => {
    const pre = btn.closest('.code-block-wrapper')?.querySelector('pre code');
    if (!pre) return;
    const text = pre.textContent || (pre as HTMLElement).innerText || '';
    if (navigator.clipboard?.writeText) {
      navigator.clipboard
        .writeText(text)
        .then(() => {
          btn.textContent = '✓ 已复制';
          setTimeout(() => {
            btn.textContent = '复制';
          }, 1500);
        })
        .catch(() => fallbackCopy(text, btn));
    } else {
      fallbackCopy(text, btn);
    }
  };
}

export function renderMarkdown(text: string): string {
  if (!text) return '';
  try {
    const marked = (window as unknown as { marked?: { parse: (t: string) => string } }).marked;
    if (typeof marked !== 'undefined') {
      let html = marked.parse(text);
      html = highlightCode(html);
      html = addCodeCopyBtn(html);
      const DOMPurify = (window as unknown as { DOMPurify?: { sanitize: (html: string, opts: Record<string, unknown>) => string } }).DOMPurify;
      if (typeof DOMPurify !== 'undefined') {
        return DOMPurify.sanitize(html, {
          ADD_ATTR: ['class', 'onclick', 'data-code'],
          ADD_TAGS: ['button'],
        });
      }
      return html;
    }
  } catch (e) {
    console.warn('Markdown render error:', e);
  }
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/\n/g, '<br>');
}
