"""New lines and bullet points that you say while you talk: "new line", "new paragraph" and "bullet point"."""

import re

BULLET = "\u2022 "
_WHAT = {"line": "\n", "paragraph": "\n\n", "bullet": "\n" + BULLET}

# With one of these beside it, it is a normal part of your sentence, such as "the new line of products".
_BEFORE = r"""a an the this that these those each every any some another other no one first second third last next previous same
    my your our their his her its in on from with without per of add insert use make called
    एक इस उस यह वह ये वो हर दूसरी दूसरा पहली पहला तीसरी तीसरा आखिरी की के का"""
_AFTER = "of is are was were has have should must can will that which character characters item items में पर से का की के को है हैं था थी"

_COMMAND = re.compile(
    r"""(?<!\w) (?: (?P<line> (?:new|next)\s?line | (?:न्यू|नई|नयी|नेक्स्ट)\s+ला[इई]न)
                  | (?P<paragraph> new\s+paragraph | (?:न्यू|नया)\s+पैरा\w*)
                  | (?P<bullet> bullet\s?point | बुलेट\s+प[\u0900-\u097F]*ट) ) (?![\w\u0900-\u097F])""",
    re.IGNORECASE | re.VERBOSE,
)
_WORD_BEFORE = re.compile(r"(?:^|[\s,.;:!?\u0964])([^\s,.;:!?\u0964]+)\s*$")
_WORD_AFTER = re.compile(r"\s*([^\s,.;:!?\u0964]+)")


def _meant(text, found):
    before, after = _WORD_BEFORE.search(text[: found.start()]), _WORD_AFTER.match(text[found.end() :])
    return not (before and before[1].lower() in _BEFORE.split() or after and after[1].lower() in _AFTER.split())


def lay_out(text, fresh=False):
    """The text with real new lines and bullet points. fresh: the cursor is at the start of a line already."""
    out, at = "", 0
    for found in _COMMAND.finditer(text):
        if not _meant(text, found):
            continue
        out = _join(out, text[at : found.start()]).rstrip(" ,")
        out += _WHAT[found.lastgroup]
        at = found.end()
    if not at:
        return text
    out = _join(out, text[at:])
    return out[1:] if fresh and out.startswith("\n" + BULLET) else out


def _join(out, more):
    """What follows a command starts a new sentence, without the comma or dot that belongs to the command."""
    if not out:
        return more
    more = more.lstrip(" ,.;:!?\u0964")
    return out + more[:1].upper() + more[1:]
