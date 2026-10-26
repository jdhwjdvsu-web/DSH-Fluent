"""Native solver error evidence, separate from Python/MCP call success."""
import re


def native_command_errors(stdout: str) -> list[dict]:
    rows = []
    lines = stdout.splitlines()
    for index, line in enumerate(lines):
        # Native explicit error lines only; warnings and code literals are not
        # promoted to errors. No Case-specific message or zone parsing.
        if re.match(r'^\s*Error:\s*\S', line):
            rows.append({'line': index + 1, 'message': line.strip(),
                         'detail': lines[index + 1].strip() if index + 1 < len(lines)
                         and lines[index + 1].lstrip().startswith('Error Object:') else None})
    return rows
