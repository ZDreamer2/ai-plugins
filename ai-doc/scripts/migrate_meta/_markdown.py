"""Markdown inline-link and YAML frontmatter rewriting for meta migration."""

from collections.abc import Callable
from dataclasses import dataclass
import re
from urllib.parse import unquote


FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
PARAGRAPH_BOUNDARY = re.compile(r"\r?\n[ \t]*(?:\r?\n|$)")
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
ESCAPE = re.compile(r"\\([!\"#$%&'()*+,\-./:;<=>?@\[\]\\^_`{|}~])")

FRONTMATTER_OPEN = re.compile(r"^---[ \t]*\r?\n")
FRONTMATTER_CLOSE = re.compile(r"^(?:---|\.\.\.)[ \t]*(?:\r?\n|$)")
EDIT_CONTEXT_KEY = re.compile(
    r"""^(?P<key>(?:'edit-only-context'|"edit-only-context"|edit-only-context)[ \t]*:)(?P<rest>.*)$"""
)
BLOCK_LIST_ITEM = re.compile(r"^(?P<prefix>[ \t]+-[ \t]+)(?P<rest>.*)$")

SINGLE_QUOTED = re.compile(r"^(?P<lead>[ \t]*)'(?P<val>(?:[^']|'')*)'(?P<trail>[ \t]*(?:#.*)?)$")
DOUBLE_QUOTED = re.compile(
    r'^(?P<lead>[ \t]*)"(?P<val>(?:[^"\\]|\\.)*)"(?P<trail>[ \t]*(?:#.*)?)$'
)
UNQUOTED = re.compile(r"^(?P<lead>[ \t]*)(?P<val>[^#\r\n]*?)(?P<trail>[ \t]*(?:#.*)?)$")

# Percent-encode only characters that would break or alter Markdown destinations,
# preserving readable UTF-8 characters (e.g. Cyrillic filenames).
_BARE_ENCODE = {
    "%": "%25",
    "#": "%23",
    "?": "%3F",
    "<": "%3C",
    ">": "%3E",
    " ": "%20",
    "\t": "%09",
    "\r": "%0D",
    "\n": "%0A",
}
_ANGLE_ENCODE = {
    "%": "%25",
    "#": "%23",
    "?": "%3F",
    "<": "%3C",
    ">": "%3E",
    "\r": "%0D",
    "\n": "%0A",
}


@dataclass(frozen=True)
class LinkSpan:
    """Exact character span of a Markdown inline link or image destination."""

    start: int
    end: int
    raw_dest: str
    is_angle: bool


def _blank(text: str) -> str:
    return "".join("\n" if char == "\n" else " " for char in text)


def mask_markdown(text: str) -> str:
    """Mask fenced code, inline code and HTML comments without shifting offsets."""
    lines = text.splitlines(keepends=True)
    opening: tuple[str, int] | None = None
    regions: list[tuple[int, int]] = []
    offset = start = 0
    for number, line in enumerate(lines):
        body = line.rstrip("\r\n")
        match = FENCE.match(body)
        if opening:
            char, length = opening
            lines[number] = _blank(line)
            if (
                match
                and match[1][0] == char
                and len(match[1]) >= length
                and not match[2].strip()
            ):
                opening = None
        elif match and not (match[1][0] == "`" and "`" in match[2]):
            opening = (match[1][0], len(match[1]))
            lines[number] = _blank(line)
        if lines[number] != line or opening:
            regions.append((start, offset))
            start = offset + len(line)
        offset += len(line)

    masked = "".join(lines)
    regions.append((start, len(masked)))
    chars = list(masked)
    tick_patterns: dict[int, re.Pattern[str]] = {}
    for region_start, region_end in regions:
        segment = masked[region_start:region_end]
        seg_len = len(segment)
        i = 0
        while i < seg_len:
            ch = segment[i]
            if ch == "\\":
                i += 2
                continue
            if ch == "<" and segment.startswith("<!--", i):
                closing = segment.find("-->", i + 4)
                stop = seg_len if closing < 0 else closing + 3
                for k in range(i, stop):
                    if segment[k] != "\n":
                        chars[region_start + k] = " "
                i = stop
                continue
            if ch != "`":
                i += 1
                continue
            j = i + 1
            while j < seg_len and segment[j] == "`":
                j += 1
            boundary = PARAGRAPH_BOUNDARY.search(segment, j)
            limit = boundary.start() if boundary else seg_len
            run_len = j - i
            pattern = tick_patterns.get(run_len)
            if pattern is None:
                pattern = re.compile(r"(?<!`)`{" + str(run_len) + r"}(?!`)")
                tick_patterns[run_len] = pattern
            closing_tick = pattern.search(segment, j, limit)
            if closing_tick:
                stop = closing_tick.end()
                for k in range(i, stop):
                    if segment[k] != "\n":
                        chars[region_start + k] = " "
                i = stop
            else:
                i = j
    return "".join(chars)


def _parse_destination(text: str, start: int) -> tuple[LinkSpan, int] | None:
    """Parse an inline Markdown destination/title and return its exact span."""
    i = start
    while i < len(text) and text[i].isspace():
        i += 1
    if i == len(text):
        return None
    if text[i] == "<":
        dest_start = i
        begin = i + 1
        i = begin
        while i < len(text) and text[i] not in "<>\r\n":
            i += 2 if text[i] == "\\" else 1
        if i >= len(text) or text[i] != ">":
            return None
        value = text[begin:i]
        i += 1
        dest_end = i
        is_angle = True
    else:
        dest_start = i
        depth = 0
        while i < len(text):
            char = text[i]
            if char == "\\":
                i += 2
                continue
            if char.isspace() or (char == ")" and depth == 0):
                break
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            elif char in "<>":
                return None
            i += 1
        if depth:
            return None
        value = text[dest_start:i]
        dest_end = i
        is_angle = False

    separator = i
    while i < len(text) and text[i].isspace():
        i += 1
    if i < len(text) and text[i] == ")":
        return LinkSpan(dest_start, dest_end, value, is_angle), i + 1
    if i == separator or i >= len(text) or text[i] not in "\"'(":
        return None
    quote = ")" if text[i] == "(" else text[i]
    i += 1
    while i < len(text) and text[i] != quote:
        i += 2 if text[i] == "\\" else 1
    if i >= len(text):
        return None
    i += 1
    while i < len(text) and text[i].isspace():
        i += 1
    if i < len(text) and text[i] == ")":
        return LinkSpan(dest_start, dest_end, value, is_angle), i + 1
    return None


def find_inline_links(masked: str) -> list[LinkSpan]:
    """Return destination spans for all inline links and images in masked text."""
    spans: list[LinkSpan] = []
    i = 0
    while i < len(masked):
        if masked[i] == "\\":
            i += 2
            continue
        if masked[i] != "[":
            i += 1
            continue
        start = i
        i += 1
        depth = 1
        while i < len(masked) and depth:
            if masked[i] == "\\":
                i += 2
                continue
            if masked[i] == "[":
                depth += 1
            elif masked[i] == "]":
                depth -= 1
            i += 1
        if depth or i >= len(masked) or masked[i] != "(":
            i = start + 1
            continue
        parsed = _parse_destination(masked, i + 1)
        if parsed:
            span, i = parsed
            spans.append(span)
    return spans


def is_local_relative_path(value: str) -> bool:
    """Return True when value is a local document-relative path (not URL or prefix)."""
    if not value:
        return False
    if value.startswith(("#", "?", "//", "/")):
        return False
    if SCHEME.match(value):
        return False
    if value == "AI_DOC_PLUGIN" or value.startswith("AI_DOC_PLUGIN/"):
        return False
    return True


def _has_balanced_parens(text: str) -> bool:
    depth = 0
    for char in text:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def _format_destination(path: str, suffix: str, is_angle: bool) -> str:
    if is_angle:
        encoded = "".join(_ANGLE_ENCODE.get(ch, ch) for ch in path)
        return f"<{encoded}{suffix}>"
    balanced = _has_balanced_parens(path)
    out: list[str] = []
    for ch in path:
        if ch in _BARE_ENCODE:
            out.append(_BARE_ENCODE[ch])
        elif not balanced and ch == "(":
            out.append("%28")
        elif not balanced and ch == ")":
            out.append("%29")
        else:
            out.append(ch)
    return "".join(out) + suffix


def _split_path_and_suffix(value: str) -> tuple[str, str]:
    q_idx = value.find("?")
    h_idx = value.find("#")
    indices = [idx for idx in (q_idx, h_idx) if idx >= 0]
    if not indices:
        return value, ""
    cut = min(indices)
    return value[:cut], value[cut:]


def rewrite_links(
    body: str, rebaser: Callable[[str], str | None]
) -> tuple[str, int]:
    """Rewrite local relative Markdown link/image destinations in body."""
    masked = mask_markdown(body)
    spans = find_inline_links(masked)
    edits: list[tuple[int, int, str]] = []
    for span in spans:
        unescaped = ESCAPE.sub(r"\1", span.raw_dest)
        if not is_local_relative_path(unescaped):
            continue
        file_part, suffix = _split_path_and_suffix(unescaped)
        if not file_part:
            continue
        trailing_slash = file_part.endswith("/")
        decoded = unquote(file_part)
        rebased = rebaser(decoded)
        if rebased is None:
            continue
        if trailing_slash and not rebased.endswith("/"):
            rebased = f"{rebased}/"
        if rebased == decoded:
            continue
        formatted = _format_destination(rebased, suffix, span.is_angle)
        if formatted != body[span.start:span.end]:
            edits.append((span.start, span.end, formatted))

    if not edits:
        return body, 0

    updated = body
    for start, end, replacement in reversed(edits):
        updated = updated[:start] + replacement + updated[end:]
    return updated, len(edits)


def split_frontmatter(text: str) -> tuple[str, str]:
    """Split leading YAML frontmatter block from Markdown body."""
    open_match = FRONTMATTER_OPEN.match(text)
    if not open_match:
        return "", text
    pos = open_match.end()
    while pos < len(text):
        next_nl = text.find("\n", pos)
        line_end = len(text) if next_nl < 0 else next_nl + 1
        line = text[pos:line_end]
        if FRONTMATTER_CLOSE.match(line):
            return text[:line_end], text[line_end:]
        pos = line_end
    return "", text


def _split_line_ending(line: str) -> tuple[str, str]:
    if line.endswith("\r\n"):
        return line[:-2], "\r\n"
    if line.endswith("\n"):
        return line[:-1], "\n"
    return line, ""


def _rewrite_yaml_scalar(
    rest: str, rebaser: Callable[[str], str | None]
) -> tuple[str, bool]:
    """Rewrite a YAML scalar path value while preserving quoting and comments."""
    single = SINGLE_QUOTED.match(rest)
    if single:
        raw_val = single.group("val")
        decoded = raw_val.replace("''", "'")
        if not is_local_relative_path(decoded):
            return rest, False
        rebased = rebaser(decoded)
        if rebased is None or rebased == decoded:
            return rest, False
        escaped = rebased.replace("'", "''")
        return f"{single.group('lead')}'{escaped}'{single.group('trail')}", True

    double = DOUBLE_QUOTED.match(rest)
    if double:
        raw_val = double.group("val")
        # Avoid altering complex YAML escape sequences (e.g. \uXXXX).
        if re.search(r'\\[^"\\]', raw_val):
            return rest, False
        decoded = raw_val.replace('\\"', '"').replace("\\\\", "\\")
        if not is_local_relative_path(decoded):
            return rest, False
        rebased = rebaser(decoded)
        if rebased is None or rebased == decoded:
            return rest, False
        escaped = rebased.replace("\\", "\\\\").replace('"', '\\"')
        return f'{double.group("lead")}"{escaped}"{double.group("trail")}', True

    plain = UNQUOTED.match(rest)
    if not plain:
        return rest, False
    val = plain.group("val").strip()
    if not val or val.startswith(("[", "{", "|", ">", "!", "&", "*")):
        return rest, False
    if not is_local_relative_path(val):
        return rest, False
    rebased = rebaser(val)
    if rebased is None or rebased == val:
        return rest, False
    return f"{plain.group('lead')}{rebased}{plain.group('trail')}", True


def rewrite_frontmatter(
    frontmatter: str, rebaser: Callable[[str], str | None]
) -> tuple[str, int]:
    """Rewrite top-level edit-only-context path(s) in YAML frontmatter."""
    if not frontmatter:
        return frontmatter, 0

    lines = frontmatter.splitlines(keepends=True)
    if len(lines) < 3:
        return frontmatter, 0

    updates = 0
    in_block_list = False
    for index in range(1, len(lines) - 1):
        body, ending = _split_line_ending(lines[index])
        if in_block_list:
            stripped = body.strip()
            if not stripped or stripped.startswith("#"):
                continue
            item_match = BLOCK_LIST_ITEM.match(body)
            if item_match:
                new_rest, changed = _rewrite_yaml_scalar(
                    item_match.group("rest"), rebaser
                )
                if changed:
                    lines[index] = f"{item_match.group('prefix')}{new_rest}{ending}"
                    updates += 1
                continue
            in_block_list = False

        key_match = EDIT_CONTEXT_KEY.match(body)
        if not key_match:
            continue
        rest = key_match.group("rest")
        rest_stripped = rest.strip()
        if not rest_stripped or rest_stripped.startswith("#"):
            in_block_list = True
            continue
        new_rest, changed = _rewrite_yaml_scalar(rest, rebaser)
        if changed:
            lines[index] = f"{key_match.group('key')}{new_rest}{ending}"
            updates += 1

    return "".join(lines), updates


def rewrite_markdown_document(
    text: str, rebaser: Callable[[str], str | None]
) -> tuple[str, int, int]:
    """Rewrite frontmatter edit-only-context and body links; return counts."""
    frontmatter, body = split_frontmatter(text)
    new_frontmatter, frontmatter_updates = rewrite_frontmatter(frontmatter, rebaser)
    new_body, link_updates = rewrite_links(body, rebaser)
    return new_frontmatter + new_body, link_updates, frontmatter_updates
