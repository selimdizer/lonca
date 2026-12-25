#!/usr/bin/env python3
"""The Lonca themes stay readable (WCAG 2 AA) on every terminal background Herdr ships, and both define the same colors."""
import json
from pathlib import Path

THEMES = Path(__file__).resolve().parent.parent / "themes"
FOLD = THEMES.parent / "hooks/fold.tsx"
# Herdr's built-in palettes: graphite, ink, moss and atom-one-dark are dark, paper is light.
GROUNDS = {"dark": ["#17191d", "#111720", "#151c19", "#21252b"], "light": ["#ffffff"]}
WORDS = ["text", "inactive", "subtle", "claude", "suggestion", "remember", "permission", "success", "error", "warning", "merged",
         "planMode", "autoAccept", "ide", "fastMode", "effortUltra", "briefLabelYou", "briefLabelClaude"]
FILLS = ["error", "warning"]   # a loud chip's badge: inverseText on these


def luminance(color):
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    low, high = sorted((luminance(a), luminance(b)))
    return (high + 0.05) / (low + 0.05)


assert round(contrast("#ffffff", "#000000"), 1) == 21 and round(contrast("#777777", "#ffffff"), 2) == 4.48
names, bad = {}, []
for base, grounds in GROUNDS.items():
    theme = json.loads((THEMES / f"lonca-{base}.json").read_text())
    c = theme["overrides"]
    assert theme["base"] == base, theme["base"]
    names[base] = set(c)
    pairs = [(word, c[word], g, 4.5) for word in WORDS for g in grounds]
    pairs += [(f"{t} on the owner's message", c[t], c["userMessageBackground"], 4.5)
              for t in ("text", "inactive", "success", "suggestion")]   # and a quiet chip's badge
    pairs += [(f"{t} in the digest box", c[t], c["userMessageBackground"], 4.5) for t in ("fastMode", "planMode")]   # and text, inactive
    pairs += [(f"text on {bg}", c["text"], c[bg], 4.5) for bg in c if "Background" in bg or bg.startswith("diff") or bg == "selectionBg"]
    pairs += [(f"badge on {fill}", c["inverseText"], c[fill], 4.5) for fill in FILLS]
    pairs += [("promptBorder", c["promptBorder"], g, 3) for g in (*grounds, c["userMessageBackground"])]
    bad += [f"lonca-{base}: {what} {a} on {b} is {contrast(a, b):.2f}, needs {need}" for what, a, b, need in pairs if contrast(a, b) < need]
assert names["dark"] == names["light"], names["dark"] ^ names["light"]


def mix(a, b, share):
    return "#" + "".join(f"{round(int(a[i:i + 2], 16) * (1 - share) + int(b[i:i + 2], 16) * share):02x}" for i in (1, 3, 5))


# The Herdr app's themes. The app derives its bars' color (`chrome`) from the background as here; the panel draws chips on the background, notes on the chrome.
for base, (toward, share) in {"dark": ("#000000", 0.32), "light": ("#e8e8e2", 0.6)}.items():
    theme = json.loads((THEMES.parent / f"herdr/app/themes/lonca-{base}.json").read_text())
    bg, c = theme["background"], theme["colors"]
    assert len(theme["ansi"]) == 16 and set(c) == {"accent", "working", "blocked", "done"}
    chrome = mix(bg, toward, share)
    words = {k: c[k] for k in ("working", "blocked", "done")} | {"ansi3": theme["ansi"][3]}
    pairs = [(f"{k} chip", v, bg, 4.5) for k, v in words.items()]
    pairs += [("a problem's text", words["ansi3"], chrome, 4.5),("text on the accent", bg, c["accent"], 4.5), ("foreground", theme["foreground"], bg, 4.5), ("cursor", theme["cursor"], bg, 3)]
    bad += [f"herdr/app lonca-{base}: {what} {a} on {b} is {contrast(a, b):.2f}, needs {need}" for what, a, b, need in pairs if contrast(a, b) < need]
assert not bad, "\n" + "\n".join(bad)
# A dim style is blended by the terminal, so its contrast is anyone's guess: about 3:1 for a faint reply on white.
# The faint replies and the frame of an opened message take `inactive` and `promptBorder`, checked above.
assert "dimcolor" not in FOLD.read_text().lower(), f"{FOLD.name}: use a theme color, not a dim style"
print("themes: ok")
