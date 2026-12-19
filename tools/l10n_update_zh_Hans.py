#!/usr/bin/env python3
"""Update zh_Hans.po from a new SKIF.pot while keeping existing translations.

Existing translations are matched by context and msgid. New entries are added with an empty msgstr
(so SKIF falls back to the English text until a translator fills them in), and entries that no
longer exist in the POT are removed. The file is only rewritten when the set of messages changes;
source references and the POT-Creation-Date are intentionally refreshed only at that point.

Usage:
    python tools/l10n_update_zh_Hans.py
    python tools/l10n_update_zh_Hans.py --pot resources/l10n/SKIF.pot --po resources/l10n/zh_Hans.po
"""

from __future__ import annotations

import argparse
import datetime as _datetime
import pathlib

DEFAULT_POT = pathlib.Path("resources/l10n/SKIF.pot")
DEFAULT_PO = pathlib.Path("resources/l10n/zh_Hans.po")
HEADER_COMMENTS = [
    "# Translations of the Special K Injection Frontend (SKIF).",
    "# Simplified Chinese translation for the SKIF-Multilingual fork.",
    "#",
]


def unquote(text: str) -> str:
    text = text.strip()
    if not (text.startswith('"') and text.endswith('"')):
        return text
    inner = text[1:-1]
    out: list[str] = []
    i = 0
    while i < len(inner):
        char = inner[i]
        if char == "\\" and i + 1 < len(inner):
            nxt = inner[i + 1]
            out.append({"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}.get(nxt, nxt))
            i += 2
        else:
            out.append(char)
            i += 1
    return "".join(out)


def quote(text: str) -> str:
    return (
        '"'
        + text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
        + '"'
    )


def parse_po(text: str):
    """Return (header_comments, header_entry, message_entries)."""
    header_comments: list[str] = []
    done: list[dict] = []
    cur: dict = {}
    field: str | None = None

    def finish() -> None:
        nonlocal cur, field
        if cur:
            done.append(cur)
        cur = {}
        field = None

    for raw in text.splitlines() + [""]:
        line = raw.strip()
        if not line:
            finish()
            continue
        if line.startswith("#"):
            if not done and not cur:
                header_comments.append(line)
            else:
                cur.setdefault("comments", []).append(line)
            continue
        if line.startswith("msgctxt "):
            cur["ctx"] = unquote(line[8:])
            field = "ctx"
        elif line.startswith("msgid_plural "):
            cur["plural"] = unquote(line[13:])
            field = "plural"
        elif line.startswith("msgid "):
            cur["id"] = unquote(line[6:])
            field = "id"
        elif line.startswith("msgstr["):
            number, _, rest = line[7:].partition("]")
            cur.setdefault("str", {})[number] = unquote(rest)
            field = f"str:{number}"
        elif line.startswith("msgstr "):
            cur["str"] = {"0": unquote(line[7:])}
            field = "str:0"
        elif line.startswith('"'):
            value = unquote(line)
            if field in ("ctx", "id", "plural"):
                cur[field] = cur.get(field, "") + value
            elif field and field.startswith("str:"):
                number = field[4:]
                cur["str"][number] = cur["str"].get(number, "") + value
        else:
            raise ValueError(f"Unsupported PO line: {line!r}")

    header = None
    messages: list[dict] = []
    for entry in done:
        if entry.get("id") == "" and "ctx" not in entry:
            if header is not None:
                raise ValueError("Multiple PO headers found")
            header = entry
        else:
            messages.append(entry)
    if header is None:
        raise ValueError("No PO header found")
    return header_comments, header, messages


def header_fields(msgstr: str) -> list[tuple[str, str]]:
    fields: list[tuple[str, str]] = []
    for line in msgstr.splitlines():
        if not line.strip():
            continue
        if line[:1].isspace() and fields:
            key, value = fields[-1]
            fields[-1] = (key, value + line.strip())
            continue
        key, sep, value = line.partition(":")
        if not sep:
            raise ValueError(f"Unsupported PO header line: {line!r}")
        fields.append((key.strip(), value.strip()))
    return fields


def key_of(entry: dict) -> tuple[str, str]:
    return entry.get("ctx", ""), entry.get("id", "")


def message_signature(entry: dict) -> tuple[str, str, bool]:
    return entry.get("ctx", ""), entry.get("id", ""), "plural" in entry


def split_blocks(text: str) -> list[str]:
    """Split a POT into blank-line separated blocks, preserving comments and references."""
    blocks: list[str] = []
    current: list[str] = []
    for line in text.splitlines():
        if line.strip() == "":
            if current:
                blocks.append("\n".join(current))
                current = []
        else:
            current.append(line)
    if current:
        blocks.append("\n".join(current))
    return blocks


def descriptor(entry: dict) -> str:
    text = entry.get("id", "").replace("\n", "\\n")
    context = entry.get("ctx", "")
    return f"[{context}] {text}" if context else text


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pot", type=pathlib.Path, default=DEFAULT_POT)
    parser.add_argument("--po", type=pathlib.Path, default=DEFAULT_PO)
    parser.add_argument("--summary-file", type=pathlib.Path)
    args = parser.parse_args()

    pot_text = args.pot.read_text(encoding="utf-8")
    old_po_text = args.po.read_text(encoding="utf-8")

    _, old_header, old_messages = parse_po(old_po_text)
    _, pot_header, pot_messages = parse_po(pot_text)
    pot_blocks = split_blocks(pot_text)
    if len(pot_blocks) != len(pot_messages) + 1:
        raise ValueError(
            f"Expected one POT block per message (plus the header), got "
            f"{len(pot_blocks)} blocks for {len(pot_messages)} messages"
        )

    old_by_key = {key_of(entry): entry for entry in old_messages}
    old_signatures = {message_signature(entry) for entry in old_messages}
    new_signatures = {message_signature(entry) for entry in pot_messages}

    new_entries = [entry for entry in pot_messages if message_signature(entry) not in old_signatures]
    removed_entries = [entry for entry in old_messages if message_signature(entry) not in new_signatures]
    changed = bool(new_entries or removed_entries)

    untranslated = []
    for entry in pot_messages:
        old = old_by_key.get(key_of(entry))
        translation = old.get("str", {}).get("0", "") if old else ""
        if not translation:
            untranslated.append(entry)

    if changed:
        old_header_fields = header_fields(old_header.get("str", {}).get("0", ""))
        pot_header_fields = header_fields(pot_header.get("str", {}).get("0", ""))
        pot_header_map = dict(pot_header_fields)

        # The upstream file owns the project fields while this fork keeps its translator fields.
        replace_from_pot = {
            "Project-Id-Version",
            "Report-Msgid-Bugs-To",
            "POT-Creation-Date",
            "MIME-Version",
            "Content-Type",
            "Content-Transfer-Encoding",
        }
        merged: list[tuple[str, str]] = []
        seen: set[str] = set()
        for key, value in old_header_fields:
            if key == "PO-Revision-Date":
                value = _datetime.datetime.now(_datetime.timezone.utc).strftime("%Y-%m-%d %H:%M+0000")
            elif key in replace_from_pot and key in pot_header_map:
                value = pot_header_map[key]
            merged.append((key, value))
            seen.add(key)
        for key, value in pot_header_fields:
            if key not in seen:
                merged.append((key, value))
                seen.add(key)
        if "PO-Revision-Date" not in seen:
            merged.append(
                (
                    "PO-Revision-Date",
                    _datetime.datetime.now(_datetime.timezone.utc).strftime("%Y-%m-%d %H:%M+0000"),
                )
            )

        header_lines = [*HEADER_COMMENTS, 'msgid ""', 'msgstr ""']
        header_lines.extend(quote(f"{key}: {value}\n") for key, value in merged)
        out: list[str] = ["\n".join(header_lines)]

        for block, entry in zip(pot_blocks[1:], pot_messages):
            lines = block.splitlines()
            prefix: list[str] = []
            for line in lines:
                if line.startswith("msgstr"):
                    break
                prefix.append(line)
            else:
                raise ValueError(f"Entry has no msgstr: {descriptor(entry)}")
            old = old_by_key.get(key_of(entry))
            translation = old.get("str", {}).get("0", "") if old else ""
            if "plural" in entry:
                out.append("\n".join(prefix + [f"msgstr[0] {quote(translation)}"]))
            else:
                out.append("\n".join(prefix + [f"msgstr {quote(translation)}"]))

        args.po.write_text("\n\n".join(out) + "\n", encoding="utf-8", newline="\n")

    summary = [
        "## SKIF Chinese translation sync",
        "",
        f"- POT messages: **{len(pot_messages)}**",
        f"- Added: **{len(new_entries)}**; removed: **{len(removed_entries)}**",
        f"- Untranslated (English fallback): **{len(untranslated)}**",
    ]
    if changed:
        summary.append("- `zh_Hans.po` was updated from `SKIF.pot`.")
    else:
        summary.append("- No message-set changes; `zh_Hans.po` was left untouched.")
    if new_entries:
        summary.append("")
        summary.append("### New messages (left untranslated)")
        summary.extend(f"- {descriptor(entry)}" for entry in new_entries)
    if untranslated:
        summary.append("")
        summary.append("### Untranslated messages")
        summary.extend(f"- {descriptor(entry)}" for entry in untranslated)

    summary_text = "\n".join(summary) + "\n"
    if args.summary_file:
        args.summary_file.write_text(summary_text, encoding="utf-8", newline="\n")
    print(summary_text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
