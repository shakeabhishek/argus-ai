import re
from typing import Optional


class SlackFormatter:
    """Converts standard Markdown, Markdown tables, and inline LaTeX into clean Slack mrkdwn.
    
    Key transformations:
    - Markdown Tables -> Box-drawn monospace code blocks (```...```)
    - Inline LaTeX ($...$) -> Clean Unicode mathematical notation in inline code (`...`)
    - Bold: **text** or __text__ -> *text*
    - Bold + Italic: ***text*** or ___text___ -> *_text_*
    - Headers: # Header -> *Header*
    - Top-level bullets: * item or - item -> • item
    - Nested sub-bullets: indented * or - ->   ◦ item
    - Links: [text](url) -> <url|text>
    - Horizontal rules: *** or --- -> clean spacing
    - Strikethrough: ~~text~~ -> ~text~
    - Protects code blocks (```...```) and inline code (`...`) from corruption.
    """

    @classmethod
    def _convert_markdown_tables(cls, text: str) -> str:
        """Converts standard Markdown pipe tables into aligned monospace code blocks for Slack."""
        lines = text.split("\n")
        out_lines = []
        i = 0
        while i < len(lines):
            line = lines[i]
            # Check if this line and the next look like a Markdown table header + separator
            if (
                "|" in line
                and i + 1 < len(lines)
                and re.match(r"^\s*\|?[\s:\-|]+\|[\s:\-|]*$", lines[i + 1])
                and "-" in lines[i + 1]
            ):
                table_lines = [line]
                i += 2  # skip separator line
                while i < len(lines) and "|" in lines[i] and lines[i].strip():
                    if re.match(r"^\s*\|?[\s:\-|]+\|[\s:\-|]*$", lines[i]) and "-" in lines[i]:
                        i += 1
                        continue
                    table_lines.append(lines[i])
                    i += 1

                rows = []
                for tl in table_lines:
                    raw_cells = [c.strip() for c in tl.strip().strip("|").split("|")]
                    # Strip markdown bold/italic/code wrappers inside table cells so alignment is exact
                    clean_cells = [re.sub(r"[*_`]+", "", c) for c in raw_cells]
                    rows.append(clean_cells)

                if rows:
                    num_cols = max(len(r) for r in rows)
                    for r in rows:
                        while len(r) < num_cols:
                            r.append("")
                    col_widths = [max(len(r[c]) for r in rows) for c in range(num_cols)]
                    formatted_rows = []
                    for r_idx, r in enumerate(rows):
                        line_str = " | ".join(r[c].ljust(col_widths[c]) for c in range(num_cols))
                        formatted_rows.append(line_str)
                        if r_idx == 0:
                            sep_str = "-+-".join("-" * col_widths[c] for c in range(num_cols))
                            formatted_rows.append(sep_str)
                    out_lines.append("```\n" + "\n".join(formatted_rows) + "\n```")
                continue

            out_lines.append(line)
            i += 1
        return "\n".join(out_lines)

    @classmethod
    def _clean_inline_latex(cls, expr: str) -> str:
        """Converts an inline LaTeX math expression into readable Unicode math inside inline code."""
        s = expr.strip()
        # Sizing and spacing commands first (else "\\le" would eat the start of "\\left")
        s = re.sub(r"\\(?:left|right|big|Big|bigg|Bigg)(?![a-zA-Z])", "", s)
        s = re.sub(r"\\(?:;|,|!|:|quad|qquad)", " ", s)
        s = re.sub(r"\\(?:mid|vert)(?![a-zA-Z])", "∣", s)
        s = re.sub(r"\\(?:neg|lnot)(?![a-zA-Z])", "¬", s)
        s = re.sub(r"\\perp(?![a-zA-Z])", "⊥", s)
        # Handle \text{...} or \mathrm{...}
        s = re.sub(r"\\(?:text|mathrm|mathbf|mathit)\{([^{}]*)\}", r"\1", s)
        # Handle simple \frac{A}{B} -> (A) / (B)
        s = re.sub(r"\\frac\{([^{}]+)\}\{([^{}]+)\}", r"(\1) / (\2)", s)
        replacements = [
            (r"\times", "×"),
            (r"\cdot", "·"),
            (r"\div", "÷"),
            (r"\pm", "±"),
            (r"\leq", "≤"),
            (r"\le", "≤"),
            (r"\geq", "≥"),
            (r"\ge", "≥"),
            (r"\neq", "≠"),
            (r"\ne", "≠"),
            (r"\approx", "≈"),
            (r"\rightarrow", "→"),
            (r"\to", "→"),
            (r"\Rightarrow", "⇒"),
            (r"\sum", "∑"),
            (r"\prod", "∏"),
            (r"\Delta", "Δ"),
            (r"\delta", "δ"),
            (r"\alpha", "α"),
            (r"\beta", "β"),
            (r"\gamma", "γ"),
            (r"\theta", "θ"),
            (r"\lambda", "λ"),
            (r"\mu", "μ"),
            (r"\sigma", "σ"),
            (r"\pi", "π"),
            (r"\infty", "∞"),
        ]
        for k, v in replacements:
            s = s.replace(k, v)
        s = s.replace("{", "").replace("}", "")
        s = re.sub(r"\s+", " ", s).strip()
        return f"`{s}`"

    # Decorative pictographs/emojis to strip for minimalist Slack typography
    _EMOJI_PATTERN = re.compile(
        r"[\U0001F300-\U0001FAFF\u2600-\u26FF\u2700-\u27BF\uFE0F\u200D]+"
    )

    @classmethod
    def strip_decorative_emojis(cls, text: str) -> str:
        """Removes decorative emojis while preserving clean typography, math symbols, arrows, and bullets."""
        if not text:
            return ""
        cleaned = cls._EMOJI_PATTERN.sub("", text)
        # Clean up double spaces or leading spaces left behind after stripping emojis
        cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
        # Exactly one space after a bullet (the old pattern deleted the only space: "•**Bold**")
        cleaned = re.sub(r"^([•◦])[ \t]*", r"\1 ", cleaned, flags=re.MULTILINE)
        cleaned = re.sub(r"^\s+([*A-Za-z0-9`\[])", r"\1", cleaned, flags=re.MULTILINE)
        return cleaned

    @classmethod
    def format_for_slack(cls, text: Optional[str], keep_markdown_tables: bool = False) -> str:
        if not text:
            return ""

        # 0. Strip decorative emojis for clean, minimalist typography
        text = cls.strip_decorative_emojis(text)

        # 1. Protect fenced code blocks (```...```) before table conversion
        code_blocks = []
        def _stash_code_block(match):
            code_blocks.append(match.group(0))
            return f"@@@SLACK_CODE_BLOCK_{len(code_blocks) - 1}@@@"

        text = re.sub(r"```[\s\S]*?```", _stash_code_block, text)

        # 2. Convert Markdown pipe tables into aligned monospace code blocks (unless caller converts to native Slack tables)
        if not keep_markdown_tables:
            text = cls._convert_markdown_tables(text)
            text = re.sub(r"```[\s\S]*?```", _stash_code_block, text)

        # 3. Convert inline LaTeX ($...$) into clean Unicode inline code (avoiding currency like $50 and $100)
        def _inline_math_replacer(match):
            inner = match.group(1)
            # If it starts with a digit and has no LaTeX commands or math operators, it's likely currency
            if re.match(r"^\d", inner.strip()) and not any(op in inner for op in ["\\", "=", "+", "-", "*", "/", "^", "_"]):
                return match.group(0)
            return cls._clean_inline_latex(inner)

        text = re.sub(r"(?<!\$)\$(?!\$)([^\$\n]+?)(?<!\$)\$(?!\$)", _inline_math_replacer, text)

        # 4. Protect inline code (`...`)
        inline_codes = []
        def _stash_inline_code(match):
            inline_codes.append(match.group(0))
            return f"@@@SLACK_INLINE_CODE_{len(inline_codes) - 1}@@@"

        text = re.sub(r"`[^`\n]+`", _stash_inline_code, text)

        # 5. Headers: # Heading / ## Heading / ### Heading -> *Heading*
        text = re.sub(r"^#{1,6}\s+(.+)$", r"*\1*", text, flags=re.MULTILINE)

        # 6. Horizontal dividers: *** or --- or ___ on their own line -> strip
        text = re.sub(r"^\s*([*\-_])(?:\s*\1){2,}\s*$", "", text, flags=re.MULTILINE)

        # 7. Nested sub-bullets (indented by 2+ spaces) -> indented hollow bullet (◦)
        text = re.sub(r"^[ \t]{2,}[*\-+•◦]\s+", "    ◦ ", text, flags=re.MULTILINE)

        # 8. Top-level bullet points at line beginnings (* or - or +) -> •
        text = re.sub(r"^[ \t]?[*\-+]\s+", "• ", text, flags=re.MULTILINE)

        # 9. Bold + Italic: ***text*** or ___text___ -> *_text_*
        text = re.sub(r"\*\*\*([^\n*]+?)\*\*\*", r"*_\1_*", text)
        text = re.sub(r"___([^\n_]+?)___", r"*_\1_*", text)

        # 10. Bold: **text** or __text__ -> *text*
        text = re.sub(r"\*\*([^\n*]+?)\*\*", r"*\1*", text)
        text = re.sub(r"__([^\n_]+?)__", r"*\1*", text)

        # 11. Strikethrough: ~~text~~ -> ~text~
        text = re.sub(r"~~([^\n~]+?)~~", r"~\1~", text)

        # 12. Markdown links: [title](url) -> <url|title>
        text = re.sub(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", r"<\2|\1>", text)

        # 13. Clean up excessive consecutive newlines (collapse 3+ into 2)
        text = re.sub(r"\n{3,}", "\n\n", text)

        # 14. Restore inline code
        for i, code in enumerate(inline_codes):
            text = text.replace(f"@@@SLACK_INLINE_CODE_{i}@@@", code)

        # 15. Restore code blocks
        for i, block in enumerate(code_blocks):
            text = text.replace(f"@@@SLACK_CODE_BLOCK_{i}@@@", block)

        return text.strip()
