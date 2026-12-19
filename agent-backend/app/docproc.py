"""多格式文档解析、文本清洗与结构感知分块。

支持 txt / md / pdf / docx。清洗针对企业文档常见问题：
多余空白、页码、PDF 硬换行断句；分块按“条/段落”边界聚合到目标长度，
超长段落再滑窗硬切并保留重叠，避免语义被截断。
"""
import io
import re

SUPPORTED_EXT = {".txt", ".md", ".pdf", ".docx"}

# 真正的结构性标题：Markdown 标题、第X章/节、短的中文序号标题
TITLE_RE = re.compile(
    r"^\s*(?:"
    r"#{1,6}\s+\S"
    r"|第[一二三四五六七八九十百千0-9]+[章节]\s*\S*"
    r"|[一二三四五六七八九十]+[、.]\s*\S"
    r"|[0-9]+(?:\.[0-9]+){0,2}\s+\S"
    r")"
)
# 条款/列表起始：第X条、1. 、- 、* 等，这些行保留独立换行，不与上一行合并
ITEM_START_RE = re.compile(
    r"^\s*(?:"
    r"第[一二三四五六七八九十百千0-9]+条"
    r"|[0-9]+[.、)]\s*\S"
    r"|[-*•]\s+\S"
    r")"
)
SENTENCE_END = "。！？；：!?;:"
PAGE_NUM_RE = re.compile(r"^\s*(?:第?\s*\d+\s*页(?:\s*/\s*\d+\s*页)?|-?\s*\d+\s*-?)\s*$")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
WORD_RE = re.compile(r"[A-Za-z0-9_]+")


def extract_text(filename: str, data: bytes) -> str:
    name = filename.lower()
    if name.endswith((".txt", ".md")):
        for enc in ("utf-8", "gbk", "latin-1"):
            try:
                return data.decode(enc)
            except UnicodeDecodeError:
                continue
        return data.decode("utf-8", errors="ignore")

    if name.endswith(".pdf"):
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        pages = [(page.extract_text() or "") for page in reader.pages]
        return "\n".join(pages)

    if name.endswith(".docx"):
        import docx

        document = docx.Document(io.BytesIO(data))
        parts = [p.text for p in document.paragraphs]
        for table in document.tables:
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells]
                if any(cells):
                    parts.append(" | ".join(cells))
        return "\n".join(parts)

    raise ValueError(f"不支持的文件类型：{filename}")


def _starts_new_item(line: str) -> bool:
    if TITLE_RE.match(line) or ITEM_START_RE.match(line):
        return True
    return False


def clean_text(text: str) -> str:
    """规范化空白、去页码；仅在“上一行没结束且下一行不是新条款”时合并 PDF 硬换行。"""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    raw_lines = [ln.strip() for ln in text.split("\n")]

    lines: list[str] = []
    for line in raw_lines:
        if not line:
            if lines and lines[-1] != "":
                lines.append("")
            continue
        if PAGE_NUM_RE.match(line):
            continue
        if (
            lines
            and lines[-1]
            and lines[-1] != ""
            and lines[-1][-1] not in SENTENCE_END
            and not _starts_new_item(line)
        ):
            # 上一行看起来是被硬换行截断的句子，拼接（英文断词去掉连字符）
            prev = lines[-1]
            if prev.endswith("-") and re.search(r"[A-Za-z]$", prev[:-1]):
                lines[-1] = prev[:-1] + line
            else:
                lines[-1] = prev + line
        else:
            lines.append(line)

    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def token_estimate(text: str) -> int:
    """粗估 token：中文字按字计，英文按词计。实际用量以模型接口 usage 为准。"""
    return len(CJK_RE.findall(text)) + len(WORD_RE.findall(text))


def tokenize_for_bm25(text: str) -> list[str]:
    """无 jieba 依赖的中文检索分词：英文词 + 中文字 + 相邻字 bigram。"""
    lower = text.lower()
    tokens = WORD_RE.findall(lower)
    han = CJK_RE.findall(lower)
    tokens.extend(han)
    tokens.extend(han[i] + han[i + 1] for i in range(len(han) - 1))
    return tokens


def _sliding_split(text: str, size: int, overlap: int) -> list[str]:
    if len(text) <= size:
        return [text]
    pieces = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        pieces.append(text[start:end])
        if end >= len(text):
            break
        start = max(0, end - overlap)
    return pieces


def _is_title(line: str) -> bool:
    if re.match(r"^#{1,6}\s+", line):
        return True
    # 第X章/节 且较短；“第X条 ……”是正文条款，不当作标题
    if re.match(r"^第[一二三四五六七八九十百千0-9]+[章节]", line) and len(line) <= 40:
        return True
    if re.match(r"^[一二三四五六七八九十]+[、.]", line) and len(line) <= 40 and "。" not in line:
        return True
    return False


def chunk_text(text: str, size: int = 500, overlap: int = 80) -> list[str]:
    """按条款/段落聚合到约 size 字；超长段落滑窗切分，相邻块保留 overlap 重叠。"""
    text = clean_text(text)
    if not text:
        return []

    # 1) 抽取 (当前标题, 段落/条款) 单元
    units: list[tuple[str, str]] = []
    heading = ""
    for block in re.split(r"\n{2,}", text):
        for raw_line in block.split("\n"):
            line = raw_line.strip().lstrip("#").strip() if raw_line.strip().startswith("#") else raw_line.strip()
            if not line:
                continue
            if _is_title(raw_line.strip()):
                heading = re.sub(r"^#{1,6}\s+", "", raw_line.strip())
                continue
            prefix = f"【{heading}】" if heading else ""
            units.append((heading, prefix + line))

    # 2) 贪心打包，块间用尾部重叠保留上下文
    chunks: list[str] = []
    buf = ""
    for _, unit in units:
        if len(unit) > size:
            if buf:
                chunks.append(buf)
                buf = ""
            chunks.extend(_sliding_split(unit, size, overlap))
            continue

        if not buf:
            buf = unit
        elif len(buf) + 1 + len(unit) <= size:
            buf += "\n" + unit
        else:
            chunks.append(buf)
            tail = buf[-overlap:] if overlap else ""
            buf = (tail + "\n" + unit) if tail else unit
            if len(buf) > size + overlap:
                chunks.append(buf[:size])
                buf = buf[size - overlap:]

    if buf.strip():
        chunks.append(buf)

    return [c.strip() for c in chunks if len(c.strip()) >= 15]
