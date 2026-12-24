import React, { useMemo } from 'react';
import { Link } from 'react-router-dom';
import { cx } from './format';

/**
 * A deliberately small, safe Markdown renderer.
 *
 * Every token becomes React text or a React element — nothing is injected as
 * HTML. Links are restricted to http(s), mailto, in-app paths and fragments.
 * Supported: headings, paragraphs, bold, italic, inline code, fenced code,
 * lists, blockquotes, horizontal rules, tables and links.
 */

type Inline = (text: string, keyPrefix: string) => React.ReactNode[];

function isSafeHref(href: string): boolean {
  return /^(https?:\/\/|mailto:|\/|#)/i.test(href);
}

function linkProps(href: string): { href?: string; to?: string; target?: string; rel?: string } {
  if (href.startsWith('/')) return { to: href };
  if (href.startsWith('#')) return { href };
  return { href, target: '_blank', rel: 'noopener noreferrer' };
}

const inline: Inline = (text, keyPrefix) => {
  const pattern = /(`[^`\n]+`|\*\*[^*]+\*\*|__[^_]+__|\*[^*\n]+\*|_[^_\n]+_|!?\[[^\]]*\]\([^)\s]+\)|https?:\/\/[^\s<)]+)/g;
  const out: React.ReactNode[] = [];
  let last = 0;
  let match: RegExpExecArray | null;
  let n = 0;
  const key = () => `${keyPrefix}-${n++}`;

  while ((match = pattern.exec(text)) !== null) {
    if (match.index > last) out.push(text.slice(last, match.index));
    const token = match[0];
    last = match.index + token.length;

    if (token.startsWith('`') && token.endsWith('`')) {
      out.push(<code key={key()}>{token.slice(1, -1)}</code>);
      continue;
    }
    if (token.startsWith('**') || token.startsWith('__')) {
      out.push(<strong key={key()}>{inline(token.slice(2, -2), key())}</strong>);
      continue;
    }
    if (token.startsWith('*') || token.startsWith('_')) {
      out.push(<em key={key()}>{inline(token.slice(1, -1), key())}</em>);
      continue;
    }
    const linkMatch = /^(!?)\[([^\]]*)\]\(([^)\s]+)\)$/.exec(token);
    if (linkMatch) {
      const [, bang, label, href] = linkMatch;
      if (!isSafeHref(href)) {
        out.push(text.slice(match.index, match.index + token.length));
        continue;
      }
      const content = inline(label || href, key()) ;
      const props = linkProps(href);
      if (props.to) {
        out.push(
          <Link key={key()} to={props.to}>
            {bang ? 'Image: ' : null}
            {content}
          </Link>,
        );
      } else {
        out.push(
          <a key={key()} href={props.href} target={props.target} rel={props.rel}>
            {bang ? 'Image: ' : null}
            {content}
          </a>,
        );
      }
      continue;
    }
    if (/^https?:\/\//.test(token)) {
      out.push(
        <a key={key()} href={token} target="_blank" rel="noopener noreferrer">
          {token}
        </a>,
      );
      continue;
    }
    out.push(token);
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
};

function isFence(line: string): boolean {
  return /^\s*```/.test(line);
}

function isHeading(line: string): boolean {
  return /^#{1,6}\s+\S/.test(line);
}

function isHr(line: string): boolean {
  return /^\s*([-*_])(\s*\1){2,}\s*$/.test(line);
}

function isQuote(line: string): boolean {
  return /^\s*>\s?/.test(line);
}

function isUnordered(line: string): boolean {
  return /^\s*[-*+]\s+/.test(line);
}

function isOrdered(line: string): boolean {
  return /^\s*\d+[.)]\s+/.test(line);
}

function splitRow(row: string): string[] {
  return row
    .trim()
    .replace(/^\|/, '')
    .replace(/\|$/, '')
    .split('|')
    .map((cell) => cell.trim());
}

function isTableSeparator(line: string | undefined): boolean {
  return Boolean(line && /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(line) && line.includes('-'));
}

function isTableStart(lines: string[], i: number): boolean {
  return lines[i]?.includes('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1]);
}

function startsBlock(lines: string[], i: number): boolean {
  const line = lines[i];
  if (line === undefined) return true;
  return isFence(line) || isHeading(line) || isHr(line) || isQuote(line) || isUnordered(line) || isOrdered(line) || isTableStart(lines, i);
}

export interface MarkdownProps {
  text: string | null | undefined;
  className?: string;
}

export function Markdown({ text, className }: MarkdownProps) {
  const lines = useMemo(() => String(text ?? '').replace(/\r\n/g, '\n').replace(/\r/g, '\n').split('\n'), [text]);
  const nodes: React.ReactNode[] = [];
  let i = 0;
  let key = 0;
  const nextKey = () => `md-${key++}`;

  while (i < lines.length) {
    const line = lines[i];

    if (isFence(line)) {
      const code: string[] = [];
      i += 1;
      while (i < lines.length && !/^\s*```/.test(lines[i])) {
        code.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1;
      nodes.push(
        <pre key={nextKey()} className="md-code">
          <code>{code.join('\n')}</code>
        </pre>,
      );
      continue;
    }

    if (!line.trim()) {
      i += 1;
      continue;
    }

    if (isHeading(line)) {
      const match = /^(#{1,6})\s+(.*)$/.exec(line);
      if (match) {
        const level = Math.min(match[1].length, 4);
        const Tag = `h${level}` as 'h1' | 'h2' | 'h3' | 'h4';
        nodes.push(
          <Tag key={nextKey()} className={`md-heading md-h${level}`}>
            {inline(match[2], nextKey())}
          </Tag>,
        );
      }
      i += 1;
      continue;
    }

    if (isHr(line)) {
      nodes.push(<hr key={nextKey()} className="md-hr" />);
      i += 1;
      continue;
    }

    if (isQuote(line)) {
      const quote: string[] = [];
      while (i < lines.length && isQuote(lines[i])) {
        quote.push(lines[i].replace(/^\s*>\s?/, ''));
        i += 1;
      }
      nodes.push(
        <blockquote key={nextKey()} className="md-quote">
          <p>{inline(quote.join('\n'), nextKey())}</p>
        </blockquote>,
      );
      continue;
    }

    if (isTableStart(lines, i)) {
      const header = splitRow(lines[i]);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].trim() && lines[i].includes('|')) {
        rows.push(splitRow(lines[i]));
        i += 1;
      }
      nodes.push(
        <div key={nextKey()} className="md-table-wrap">
          <table className="md-table">
            <thead>
              <tr>
                {header.map((cell, idx) => (
                  <th key={idx}>{inline(cell, `${nextKey()}-th${idx}`)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, rowIdx) => (
                <tr key={rowIdx}>
                  {header.map((_, cellIdx) => (
                    <td key={cellIdx}>{inline(row[cellIdx] ?? '', `${nextKey()}-td${rowIdx}-${cellIdx}`)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
      continue;
    }

    if (isUnordered(line) || isOrdered(line)) {
      const ordered = isOrdered(line);
      const test = ordered ? isOrdered : isUnordered;
      const items: string[] = [];
      while (i < lines.length && test(lines[i])) {
        const itemLine = lines[i].replace(ordered ? /^\s*\d+[.)]\s+/ : /^\s*[-*+]\s+/, '');
        items.push(itemLine);
        i += 1;
        // absorb wrapped continuation lines (non-block, indented or plain)
        while (i < lines.length && lines[i].trim() && !test(lines[i]) && !startsBlock(lines, i) && /^\s{2,}/.test(lines[i])) {
          items[items.length - 1] += `\n${lines[i].trim()}`;
          i += 1;
        }
      }
      const ListTag = ordered ? 'ol' : 'ul';
      nodes.push(
        <ListTag key={nextKey()} className={ordered ? 'md-list md-ol' : 'md-list md-ul'}>
          {items.map((item, idx) => (
            <li key={idx}>{inline(item, `${nextKey()}-li${idx}`)}</li>
          ))}
        </ListTag>,
      );
      continue;
    }

    // Paragraph: gather until a blank line or the start of another block.
    const paragraph: string[] = [];
    while (i < lines.length && lines[i].trim() && !startsBlock(lines, i)) {
      paragraph.push(lines[i]);
      i += 1;
    }
    if (paragraph.length === 0) {
      // Unknown/unhandled construct: emit the raw line defensively.
      paragraph.push(lines[i]);
      i += 1;
    }
    nodes.push(
      <p key={nextKey()} className="md-p">
        {inline(paragraph.join('\n'), nextKey())}
      </p>,
    );
  }

  return <div className={cx('markdown', className)}>{nodes}</div>;
}
