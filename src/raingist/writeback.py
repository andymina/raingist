import re
from functools import reduce

MARKER = "**AI summary**"
LEGACY_FOOTER = "_source:"   # last line of blocks written before 2026-10-14
FAIL_MARKER = "_raingist-failed:"
PLACEHOLDER_TITLES = {"tiktok - make your day", "tiktok", "", "visit tiktok to discover videos!"}
PLACEHOLDER_PREFIXES = (   # default titles, each followed by the creator name
    "tiktok · ",
    "watch the full video now! tiktok · ",
    "check out this tiktok i found! tiktok · ",
)
MAX_NOTE = 10000   # Raindrop's hard limit; the API rejects longer notes
RESERVED_PREFIX = "raingist-"   # state/control tags live here; generated tags never may

def normalize_tag(t: str) -> str:
    t = re.sub(r"[\s_]+", "-", t.strip().lower())
    t = re.sub(r"[^a-z0-9-]", "", t)
    return re.sub(r"-{2,}", "-", t).strip("-")

def choose_tags(generated: list[str], library_tags: list[str], reserved: frozenset[str], max_new: int = 6) -> list[str]:
    lib = {normalize_tag(t): t for t in library_tags}
    out, new = [], 0
    for g in generated:
        n = normalize_tag(g)
        if not n or n in reserved or n.startswith(RESERVED_PREFIX) or n in out:
            continue
        if n in lib:
            out.append(lib[n])
        elif new < max_new:
            out.append(n); new += 1
    return out

def merge_tags(item_tags: list[str], add: list[str]) -> list[str]:
    """Existing tags first, then `add`, case-insensitively de-duplicated. Never removes the person's tags."""
    out, seen = [], set()
    for t in [*item_tags, *add]:
        if t.lower() not in seen:
            seen.add(t.lower()); out.append(t)
    return out

NOTE_TOKEN = re.compile(r"\$(start|end)\.")

def split_note(note: str) -> tuple[str, str]:
    """(owner note, note to keep). The spans between $start./$end. tokens ($start. alone runs to the end,
    a leading $end. alone starts at the beginning) are the owner note and are cut from the kept note.
    Without tokens nothing is sent and the note is kept as written."""
    own = strip_failure_line(note or "")
    pieces = NOTE_TOKEN.split(own)   # [text, "start"|"end", text, ...]
    if len(pieces) == 1:
        return "", note or ""
    marked, kept, inside = [], [], pieces[1] == "end"
    for i in range(0, len(pieces), 2):
        (marked if inside else kept).append(pieces[i])
        if i + 1 < len(pieces):
            inside = pieces[i + 1] == "start"
    return "\n".join(m.strip() for m in marked if m.strip()), reduce(_seam, kept).strip()

def _seam(a: str, b: str) -> str:
    """Join the text around a cut span: one space inline, else the line breaks, at most one blank line."""
    a, b = a.rstrip(" \t"), b.lstrip(" \t")
    na, nb = len(a) - len(a.rstrip("\n")), len(b) - len(b.lstrip("\n"))
    a, b = a.rstrip("\n"), b.lstrip("\n")
    return a + ("\n" * min(max(na, nb), 2) or (" " if a and b else "")) + b

def strip_reserved(tags: list[str]) -> list[str]:
    return [t for t in tags if not t.lower().startswith(RESERVED_PREFIX)]

def strip_failure_line(note: str) -> str:
    return "\n".join(l for l in note.splitlines() if not l.startswith(FAIL_MARKER)).rstrip()

def strip_ai_block(note: str) -> str:
    """Remove our block: the MARKER line, the summary line after it, the "- " takeaway lines that follow,
    and a legacy _source: footer. Anything after the last bullet is the person's again."""
    out, state = [], "outside"
    for line in (note or "").splitlines():
        if line.strip() == MARKER:
            state = "summary"; continue
        if state == "summary":
            state = "bullets"; continue
        if state == "bullets" and line.startswith("- "):
            continue
        if state == "bullets" and line.startswith(LEGACY_FOOTER):
            state = "outside"; continue
        state = "outside"
        out.append(line)
    return "\n".join(out).rstrip()

def summary_line(note: str | None) -> str:
    """The one summary line of our block, or "" when the note has none."""
    lines = (note or "").splitlines()
    for i, line in enumerate(lines[:-1]):
        if line.strip() == MARKER:
            return lines[i + 1].strip()
    return ""

def _one_line(text: str) -> str:
    return " ".join(text.split())   # strip_ai_block relies on one line per summary/takeaway

def creator_label(name: str | None, handle: str | None) -> str | None:
    """'Cassie Yeung (@cassyeungmoney)', '@cassyeungmoney' or None, from the platform's own data."""
    tag = f"@{handle}" if handle else None
    if name and tag and name.lower().replace(" ", "") != handle.lower():
        return f"{name} ({tag})"
    return tag or name or None

def build_block(summary, creator: str | None = None) -> str:
    """Recipes credit their creator on the first takeaway line."""
    credit = [f"- Creator: {creator}"] if summary.recipe and creator else []
    return "\n".join([MARKER, _one_line(summary.summary), *credit,
                      *[f"- {_one_line(t)}" for t in summary.key_takeaways if t.strip()]])

def merge_note(existing: str, block: str) -> str:
    existing = strip_failure_line(existing or "")
    if MARKER in existing:
        return existing   # already enriched; idempotent
    note = f"{existing}\n\n{block}" if existing.strip() else block
    return note if len(note) <= MAX_NOTE else note[:MAX_NOTE - 1].rstrip() + "…"

def merge_failure(existing: str, reason: str, date: str) -> str:
    base = strip_failure_line(existing or "")
    line = f"{FAIL_MARKER} {reason[:200]} · {date}_"
    return f"{base}\n\n{line}" if base.strip() else line

def is_placeholder_title(title: str | None, link: str) -> bool:
    t = (title or "").strip().lower()
    return t in PLACEHOLDER_TITLES or t.startswith(PLACEHOLDER_PREFIXES) or t == link.strip().lower()
