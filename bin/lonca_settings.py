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
            values = {}
            with open(path) as stream:
                for line in stream:
                    match = pattern.match(line)
                    if match:
                        values[match[1]] = ast.literal_eval(match[2].replace("true", "True").replace("false", "False"))
            return values
        with open(path, "rb") as stream:
            data = tomllib.load(stream)
        return {key: data[key] for key in keys if key in data}
    except FileNotFoundError:
        return {}
