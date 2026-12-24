"""Read requested settings from the user config, including on Python 3.9–3.10."""
import ast
import os
import re


def config_path():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "lonca", "config.toml")


def read_settings(keys):
    path = config_path()
    try:
        try:
            import tomllib
        except ImportError:
            # Older Python supports the existing simple key = value subset.
            pattern = re.compile(r"\s*(" + "|".join(re.escape(key) for key in keys) + r")\s*=\s*(.+?)\s*(#.*)?$")
            strings = re.compile(r'"(?:\\.|[^"\\])*"|\'[^\']*\'|#.*')
            # depth: open brackets of a multi-line array; text_block: a multi-line string was seen; in_text: it is still open
            values, depth, text_block, in_text = {}, 0, False, False
            with open(path) as stream:
                for line in stream:
                    if line.lstrip().startswith("[") and not depth and not in_text:
                        break   # a key under a table is never a top-level setting
                    match = pattern.match(line) if not depth or text_block else None
                    if match:
                        # Refuse what this reader cannot tell from text inside a multi-line string, and what TOML refuses.
                        if text_block or match[1] in values or match[2] in ("True", "False"):
                            raise ValueError(f"{match[1]}: before Python 3.11 write it once, as key = value, above any multi-line string")
                        values[match[1]] = match[2] == "true" if match[2] in ("true", "false") else ast.literal_eval(match[2])
                    elif line.lstrip().startswith("#"):
                        pass
                    elif quotes := line.count('"""') + line.count("'''"):
                        text_block, in_text = True, in_text != bool(quotes % 2)
                    elif not in_text:
                        code = strings.sub("", line)
                        depth += code.count("[") - code.count("]")
            return values
        with open(path, "rb") as stream:
            data = tomllib.load(stream)
        return {key: data[key] for key in keys if key in data}
    except FileNotFoundError:
        return {}
