import { useEffect, useMemo, useState, type ReactNode } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { Highlight, themes } from 'prism-react-renderer';
import Papa from 'papaparse';
import readXlsxFile, { type Sheet } from 'read-excel-file/browser';
import { AlertTriangle, Image as ImageIcon, Info } from 'lucide-react';
import type { SkillFile } from '../api/types';
import { useTheme } from '../state/AppState';

const MAX_TABLE_ROWS = 200;
const MAX_IMAGE_BYTES = 8 * 1024 * 1024;
const MAX_HEX_BYTES = 256;

const IMAGE_TYPES: Record<string, string> = {
  png: 'image/png',
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  gif: 'image/gif',
  webp: 'image/webp',
  bmp: 'image/bmp',
  svg: 'image/svg+xml',
};

const LANGUAGE_ALIASES: Record<string, string> = {
  py: 'python',
  pyw: 'python',
  js: 'javascript',
  mjs: 'javascript',
  cjs: 'javascript',
  jsx: 'jsx',
  ts: 'typescript',
  tsx: 'tsx',
  md: 'markdown',
  yml: 'yaml',
  sh: 'bash',
  shell: 'bash',
  zsh: 'bash',
  htm: 'markup',
  html: 'markup',
  xml: 'markup',
  svg: 'markup',
  cs: 'csharp',
  rs: 'rust',
  rb: 'ruby',
  kt: 'kotlin',
  kts: 'kotlin',
  cc: 'cpp',
  cxx: 'cpp',
  cpp: 'cpp',
  hpp: 'cpp',
  h: 'c',
  pl: 'perl',
};

const CODE_EXTENSIONS = new Set([
  'py', 'pyw', 'js', 'mjs', 'cjs', 'jsx', 'ts', 'tsx', 'json', 'jsonc', 'yml', 'yaml', 'toml',
  'ini', 'cfg', 'conf', 'env', 'sql', 'sh', 'bash', 'zsh', 'c', 'h', 'cc', 'cpp', 'cxx', 'hpp',
  'java', 'kt', 'kts', 'go', 'rs', 'rb', 'php', 'cs', 'swift', 'scss', 'less', 'css', 'html', 'htm',
  'xml', 'svg', 'graphql', 'gql', 'lua', 'r', 'pl', 'dockerfile', 'makefile',
]);

const IMAGE_EXTENSIONS = new Set(Object.keys(IMAGE_TYPES));
const BINARY_EXTENSIONS = new Set(['pdf', 'zip', 'gz', 'tar', 'tgz', '7z', 'xls', 'doc', 'docx', 'ppt', 'pptx', 'woff', 'woff2', 'ttf', 'otf', 'mp3', 'mp4', 'wav', 'mov', 'avi']);

function extensionOf(path: string): string {
  const name = path.split('/').pop() ?? path;
  const dot = name.lastIndexOf('.');
  return dot > 0 ? name.slice(dot + 1).toLowerCase() : '';
}

function basename(path: string): string {
  return path.split('/').pop() ?? path;
}

function decodeBase64(content: string): Uint8Array {
  const binary = atob(content.replace(/\s+/g, ''));
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) {
    bytes[index] = binary.charCodeAt(index);
  }
  return bytes;
}

export function skillFileByteSize(file: SkillFile): number {
  if (file.encoding === 'base64') {
    try {
      return atob(file.content.replace(/\s+/g, '')).length;
    } catch {
      return Math.ceil((file.content.length * 3) / 4);
    }
  }
  return new TextEncoder().encode(file.content).length;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function plural(count: number, word: string): string {
  return `${count.toLocaleString()} ${word}${count === 1 ? '' : 's'}`;
}

function prismLanguage(raw: string | undefined): string {
  const key = (raw ?? '').toLowerCase();
  return LANGUAGE_ALIASES[key] ?? (key || 'text');
}

function codeLanguage(path: string): string {
  const name = basename(path).toLowerCase();
  if (name === 'dockerfile') return 'docker';
  if (name === 'makefile') return 'makefile';
  return prismLanguage(extensionOf(path));
}

function FileNotice({
  tone = 'info',
  children,
}: {
  tone?: 'info' | 'warning' | 'error';
  children: ReactNode;
}) {
  return (
    <div className={`skill-file-notice is-${tone}`} role={tone === 'error' ? 'alert' : undefined}>
      {tone === 'info' ? <Info size={14} /> : <AlertTriangle size={14} />}
      <div>{children}</div>
    </div>
  );
}

function EmptyPreview() {
  return (
    <div className="skill-file-preview-empty">
      <Info size={18} />
      <p>This file is empty. Use Edit to add content.</p>
    </div>
  );
}

function CodeBlock({
  code,
  language,
  lineNumbers = true,
}: {
  code: string;
  language: string;
  lineNumbers?: boolean;
}) {
  const { theme } = useTheme();
  const prismTheme = theme === 'light' ? themes.vsLight : themes.vsDark;
  return (
    <div className="skill-code-shell">
      <Highlight theme={prismTheme} code={code} language={prismLanguage(language)}>
        {({ className, style, tokens, getLineProps, getTokenProps }) => (
          <pre className={className} style={{ ...style, background: 'transparent' }} aria-label="Code preview">
            {tokens.map((line, index) => (
              <div {...getLineProps({ line })} key={index} className="skill-code-line">
                {lineNumbers && <span className="skill-code-line-no" aria-hidden="true">{index + 1}</span>}
                <span className="skill-code-line-content">
                  {line.map((token, tokenIndex) => (
                    <span {...getTokenProps({ token })} key={tokenIndex} />
                  ))}
                </span>
              </div>
            ))}
          </pre>
        )}
      </Highlight>
    </div>
  );
}

function DataGrid({
  rows,
  sourceLabel,
  warnings = [],
}: {
  rows: string[][];
  sourceLabel: string;
  warnings?: string[];
}) {
  const [firstRowHeader, setFirstRowHeader] = useState(true);
  const columnCount = useMemo(
    () => rows.reduce((max, row) => Math.max(max, row.length), 0),
    [rows],
  );

  if (rows.length === 0 || columnCount === 0) {
    return (
      <div className="skill-file-preview">
        <FileNotice tone="warning">No data rows could be read from this file.</FileNotice>
      </div>
    );
  }

  const header = firstRowHeader
    ? rows[0]
    : Array.from({ length: columnCount }, (_, index) => `Column ${index + 1}`);
  const body = firstRowHeader ? rows.slice(1) : rows;
  const shown = body.slice(0, MAX_TABLE_ROWS);
  const paddedHeader = Array.from({ length: columnCount }, (_, index) => header[index] ?? '');
  const truncated = body.length > shown.length;

  return (
    <div className="skill-grid-preview">
      <div className="skill-grid-toolbar">
        <span className="skill-preview-badge">{sourceLabel}</span>
        <span className="skill-grid-stats">
          {plural(rows.length, 'row')} · {plural(columnCount, 'column')}
        </span>
        <label className="skill-grid-header-toggle">
          <input
            type="checkbox"
            checked={firstRowHeader}
            onChange={(event) => setFirstRowHeader(event.target.checked)}
          />
          First row is header
        </label>
      </div>
      {warnings.length > 0 && (
        <FileNotice tone="warning">
          <ul className="skill-preview-warnings">
            {warnings.map((warning) => <li key={warning}>{warning}</li>)}
          </ul>
        </FileNotice>
      )}
      <div className="skill-grid-scroll" tabIndex={0} aria-label={`${sourceLabel} data table`}>
        <table className="skill-data-grid">
          <caption className="sr-only">{sourceLabel} preview</caption>
          <thead>
            <tr>
              <th scope="col" className="skill-grid-row-number">#</th>
              {paddedHeader.map((cell, index) => (
                <th scope="col" key={index}>{cell || `Column ${index + 1}`}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((row, rowIndex) => (
              <tr key={rowIndex}>
                <td className="skill-grid-row-number">{rowIndex + 1}</td>
                {Array.from({ length: columnCount }, (_, cellIndex) => (
                  <td key={cellIndex}>{row[cellIndex] ?? ''}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {truncated && (
        <p className="skill-grid-footnote">
          Showing the first {MAX_TABLE_ROWS} of {body.length.toLocaleString()} data rows. Download or edit the file to see everything.
        </p>
      )}
    </div>
  );
}

function CsvPreview({ file }: { file: SkillFile }) {
  const parsed = useMemo(
    () => Papa.parse<string[]>(file.content, { skipEmptyLines: 'greedy' }),
    [file.content],
  );
  const rows = useMemo(
    () => parsed.data.map((row) => row.map((cell) => (cell == null ? '' : String(cell)))),
    [parsed.data],
  );
  const warnings = parsed.errors.slice(0, 3).map((error) => (
    error.row === undefined ? error.message : `${error.message} (row ${error.row + 1})`
  ));
  const delimiter = parsed.meta.delimiter === '\t' ? 'TSV' : 'CSV';

  if (!file.content.trim()) return <EmptyPreview />;
  return (
    <div className="skill-file-preview">
      <DataGrid rows={rows} sourceLabel={`${delimiter} · ${basename(file.path)}`} warnings={warnings} />
    </div>
  );
}

function cellText(value: string | number | boolean | Date | null): string {
  if (value == null) return '';
  if (value instanceof Date) return value.toLocaleString();
  return String(value);
}

type ExcelState =
  | { status: 'loading' }
  | { status: 'ready'; sheets: Sheet[] }
  | { status: 'error'; message: string };

function ExcelPreview({ file }: { file: SkillFile }) {
  const [state, setState] = useState<ExcelState>({ status: 'loading' });
  const [sheetIndex, setSheetIndex] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setState({ status: 'loading' });
    setSheetIndex(0);

    if (file.encoding !== 'base64') {
      setState({ status: 'error', message: 'This workbook needs to be uploaded as a binary .xlsx file.' });
      return;
    }

    let bytes: Uint8Array;
    try {
      bytes = decodeBase64(file.content);
    } catch {
      setState({ status: 'error', message: 'The workbook data is not valid base64.' });
      return;
    }

    readXlsxFile(bytes)
      .then((sheets) => {
        if (cancelled) return;
        if (!sheets.length) {
          setState({ status: 'error', message: 'The workbook does not contain any sheets.' });
        } else {
          setState({ status: 'ready', sheets });
        }
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setState({
          status: 'error',
          message: error instanceof Error ? error.message : 'The workbook could not be read.',
        });
      });

    return () => {
      cancelled = true;
    };
  }, [file.path, file.content, file.encoding]);

  if (state.status === 'loading') {
    return <div className="skill-file-preview-empty"><p>Reading workbook…</p></div>;
  }
  if (state.status === 'error') {
    return (
      <div className="skill-file-preview">
        <FileNotice tone="error">
          <strong>Could not read this Excel workbook.</strong>
          <div>{state.message}</div>
          <div>Save it as `.xlsx` and upload it again. Legacy `.xls` files are not supported.</div>
        </FileNotice>
      </div>
    );
  }

  const current = state.sheets[Math.min(sheetIndex, state.sheets.length - 1)];
  const rows = current.data.map((row) => row.map(cellText));

  return (
    <div className="skill-file-preview">
      <div className="skill-sheet-tabs" role="tablist" aria-label="Workbook sheets">
        {state.sheets.map((sheet, index) => (
          <button
            key={`${sheet.sheet}-${index}`}
            type="button"
            role="tab"
            aria-selected={index === Math.min(sheetIndex, state.sheets.length - 1)}
            className={`skill-sheet-tab${index === Math.min(sheetIndex, state.sheets.length - 1) ? ' is-active' : ''}`}
            onClick={() => setSheetIndex(index)}
          >
            {sheet.sheet}
          </button>
        ))}
      </div>
      <DataGrid rows={rows} sourceLabel={`XLSX · ${current.sheet}`} />
    </div>
  );
}

function ImagePreview({ file }: { file: SkillFile }) {
  const [failed, setFailed] = useState(false);
  const [dimensions, setDimensions] = useState<{ width: number; height: number } | null>(null);
  const extension = extensionOf(file.path);
  const mime = IMAGE_TYPES[extension];

  useEffect(() => {
    setFailed(false);
    setDimensions(null);
  }, [file.path, file.content, file.encoding]);

  const src = useMemo(() => {
    if (!mime) return null;
    if (file.encoding === 'base64') return `data:${mime};base64,${file.content.replace(/\s+/g, '')}`;
    if (extension === 'svg') return `data:${mime};charset=utf-8,${encodeURIComponent(file.content)}`;
    return null;
  }, [file.content, file.encoding, extension, mime]);

  if (!mime) {
    return (
      <div className="skill-file-preview">
        <FileNotice tone="warning">The `.${extension || 'unknown'}` image type is not supported.</FileNotice>
      </div>
    );
  }
  if (!src) {
    return (
      <div className="skill-file-preview">
        <FileNotice tone="warning">
          This image is stored as text, but it needs to be uploaded as binary to preview.
        </FileNotice>
      </div>
    );
  }
  if (failed) {
    return (
      <div className="skill-file-preview">
        <FileNotice tone="error">The image could not be decoded. Try uploading it again.</FileNotice>
      </div>
    );
  }

  return (
    <div className="skill-file-preview">
      <div className="skill-image-stage">
        <img
          src={src}
          alt={`Preview of ${file.path}`}
          onLoad={(event) => setDimensions({
            width: event.currentTarget.naturalWidth,
            height: event.currentTarget.naturalHeight,
          })}
          onError={() => setFailed(true)}
        />
      </div>
      <div className="skill-preview-meta">
        <span><ImageIcon size={12} /> {file.path}</span>
        {dimensions && <span>{dimensions.width} × {dimensions.height} px</span>}
        <span>{formatBytes(skillFileByteSize(file))}</span>
      </div>
    </div>
  );
}

function HexPreview({ file }: { file: SkillFile }) {
  const bytes = useMemo(() => {
    try {
      return decodeBase64(file.content);
    } catch {
      return null;
    }
  }, [file.content]);

  if (!bytes) {
    return (
      <div className="skill-file-preview">
        <FileNotice tone="error">The binary file is not valid base64.</FileNotice>
      </div>
    );
  }
  if (bytes.length === 0) return <EmptyPreview />;

  const sample = bytes.slice(0, MAX_HEX_BYTES);
  const lines: string[] = [];
  for (let offset = 0; offset < sample.length; offset += 16) {
    const chunk = sample.slice(offset, offset + 16);
    const hex = Array.from(chunk).map((byte) => byte.toString(16).padStart(2, '0')).join(' ');
    const ascii = Array.from(chunk).map((byte) => (byte >= 32 && byte < 127 ? String.fromCharCode(byte) : '.')).join('');
    lines.push(`${offset.toString(16).padStart(4, '0')}  ${hex.padEnd(47, ' ')}  ${ascii}`);
  }

  return (
    <div className="skill-file-preview">
      <div className="skill-preview-meta">
        <span>{formatBytes(bytes.length)} binary file</span>
        <span>hexadecimal preview of the first {Math.min(bytes.length, MAX_HEX_BYTES)} bytes</span>
      </div>
      <pre className="skill-hex-view" aria-label="Hexadecimal file preview">{lines.join('\n')}</pre>
      {bytes.length > MAX_HEX_BYTES && (
        <p className="skill-grid-footnote">
          {formatBytes(bytes.length - MAX_HEX_BYTES)} not shown. This preview is for inspection only.
        </p>
      )}
    </div>
  );
}

function JsonPreview({ file }: { file: SkillFile }) {
  const parsed = useMemo(() => {
    try {
      return { value: JSON.parse(file.content) as unknown, error: null as string | null };
    } catch (error: unknown) {
      return {
        value: null as unknown,
        error: error instanceof Error ? error.message : 'Invalid JSON',
      };
    }
  }, [file.content]);

  if (!file.content.trim()) return <EmptyPreview />;
  if (parsed.error) {
    return (
      <div className="skill-file-preview">
        <FileNotice tone="error">
          <strong>Invalid JSON.</strong>
          <div>{parsed.error}</div>
          <div>Showing the raw text below instead.</div>
        </FileNotice>
        <CodeBlock code={file.content} language="json" />
      </div>
    );
  }

  return (
    <div className="skill-file-preview">
      <div className="skill-preview-meta">
        <span className="skill-preview-badge">JSON</span>
        <span>Valid · formatted preview</span>
      </div>
      <CodeBlock code={JSON.stringify(parsed.value, null, 2)} language="json" />
    </div>
  );
}

function CodePreview({ file }: { file: SkillFile }) {
  if (!file.content.trim()) return <EmptyPreview />;
  return (
    <div className="skill-file-preview">
      <CodeBlock code={file.content} language={codeLanguage(file.path)} />
    </div>
  );
}

function MarkdownPreview({ content, path }: { content: string; path: string }) {
  if (!content.trim()) return <EmptyPreview />;
  return (
    <div className="skill-file-preview">
      <div className="skill-preview-meta">
        <span className="skill-preview-badge">Markdown preview</span>
        <span>{path}</span>
      </div>
      <article className="skill-markdown-render" aria-label={`Markdown preview of ${path}`}>
        <ReactMarkdown
          remarkPlugins={[remarkGfm]}
          components={{
            a: ({ node: _node, ...props }) => <a {...props} target="_blank" rel="noreferrer noopener" />,
            pre: ({ children }) => <>{children}</>,
            code: ({ node: _node, className, children, ...props }) => {
              const language = /language-([\w-]+)/.exec(className ?? '')?.[1];
              const code = String(children).replace(/\n$/, '');
              if (!language) return <code className={className} {...props}>{children}</code>;
              return (
                <div className="skill-markdown-code-block">
                  <span className="skill-markdown-code-label">{language}</span>
                  <CodeBlock code={code} language={language} lineNumbers={false} />
                </div>
              );
            },
          }}
        >
          {content}
        </ReactMarkdown>
      </article>
    </div>
  );
}

function getPreviewKind(path: string): 'json' | 'csv' | 'xlsx' | 'markdown' | 'image' | 'code' | 'binary' {
  const extension = extensionOf(path);
  const name = basename(path).toLowerCase();
  if (extension === 'json' || name === 'skill.json') return 'json';
  if (extension === 'csv' || extension === 'tsv') return 'csv';
  if (extension === 'xlsx') return 'xlsx';
  if (extension === 'md' || extension === 'markdown') return 'markdown';
  if (IMAGE_EXTENSIONS.has(extension)) return 'image';
  if (CODE_EXTENSIONS.has(extension) || name === 'dockerfile' || name === 'makefile') return 'code';
  return 'binary';
}

export default function SkillFilePreview({ file }: { file: SkillFile }) {
  const kind = getPreviewKind(file.path);

  if (kind === 'xlsx') return <ExcelPreview file={file} />;
  if (kind === 'image') return <ImagePreview file={file} />;
  if (kind === 'json') return <JsonPreview file={file} />;
  if (kind === 'csv') return <CsvPreview file={file} />;

  if (file.encoding === 'base64') {
    if (kind === 'binary' || !BINARY_EXTENSIONS.has(extensionOf(file.path))) {
      return <HexPreview file={file} />;
    }
    return (
      <div className="skill-file-preview">
        <FileNotice tone="info">
          This is a binary `.${extensionOf(file.path)}` file. No inline preview is available for this
          format. Remove it and upload a new file to replace it.
        </FileNotice>
      </div>
    );
  }
  if (kind === 'markdown') return <MarkdownPreview content={file.content} path={file.path} />;
  if (kind === 'code') return <CodePreview file={file} />;
  if (!file.content.trim()) return <EmptyPreview />;

  return (
    <div className="skill-file-preview">
      <div className="skill-preview-meta">
        <span className="skill-preview-badge">Plain text</span>
        <span>{file.path}</span>
      </div>
      <CodeBlock code={file.content} language="text" />
    </div>
  );
}
