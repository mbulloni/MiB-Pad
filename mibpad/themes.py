"""Temi: un dizionario unico per editor, evidenziazione e interfaccia."""
from __future__ import annotations


def _t(bg, fg, gutter, gutter_fg, line, match, bad, sel, keyword, type_, string, comment, number,
       variable, tag, attr, dark=True, accent="#2d6cdf"):
    return dict(bg=bg, fg=fg, gutter=gutter, gutter_fg=gutter_fg, line=line, match=match, bad=bad, sel=sel,
                keyword=keyword, type=type_, string=string, comment=comment, number=number,
                variable=variable, tag=tag, attr=attr, dark=dark, accent=accent)


THEMES = {
    "dark": _t("#1e1e1e", "#d4d4d4", "#252526", "#858585", "#2a2d2e", "#515c6a", "#6b2b2b", "#264f78",
               "#c586c0", "#4ec9b0", "#ce9178", "#6a9955", "#b5cea8", "#9cdcfe", "#569cd6", "#9cdcfe"),
    "light": _t("#ffffff", "#1e1e1e", "#f3f3f3", "#999999", "#f0f4fa", "#c8d8f0", "#f4bcbc", "#add6ff",
                "#af00db", "#267f99", "#a31515", "#008000", "#098658", "#001080", "#800000", "#e50000",
                dark=False),
    "monokai": _t("#272822", "#f8f8f2", "#2d2e27", "#90908a", "#3e3d32", "#49483e", "#7a2f2f", "#49483e",
                  "#f92672", "#66d9ef", "#e6db74", "#75715e", "#ae81ff", "#fd971f", "#f92672", "#a6e22e",
                  accent="#a6e22e"),
    "dracula": _t("#282a36", "#f8f8f2", "#21222c", "#6272a4", "#343746", "#44475a", "#7a3040", "#44475a",
                  "#ff79c6", "#8be9fd", "#f1fa8c", "#6272a4", "#bd93f9", "#ffb86c", "#ff79c6", "#50fa7b",
                  accent="#bd93f9"),
    "solarized-dark": _t("#002b36", "#93a1a1", "#073642", "#586e75", "#073642", "#0d4a58", "#6b2b2b",
                         "#094959", "#859900", "#268bd2", "#2aa198", "#586e75", "#d33682", "#b58900",
                         "#268bd2", "#93a1a1", accent="#268bd2"),
    "solarized-light": _t("#fdf6e3", "#586e75", "#eee8d5", "#93a1a1", "#eee8d5", "#d6dfc0", "#f4bcbc",
                          "#d8d2bd", "#859900", "#268bd2", "#2aa198", "#93a1a1", "#d33682", "#b58900",
                          "#268bd2", "#586e75", dark=False, accent="#268bd2"),
    "one-dark": _t("#282c34", "#abb2bf", "#21252b", "#636d83", "#2c313c", "#3e4451", "#6b2b2b", "#3e4451",
                   "#c678dd", "#e5c07b", "#98c379", "#5c6370", "#d19a66", "#e06c75", "#e06c75", "#d19a66",
                   accent="#61afef"),
}

def guide_colors(theme: dict) -> list[str]:
    """Colori delle guide di rientro: uno per livello, presi dalla tavolozza del tema."""
    return [theme[k] for k in ("keyword", "type", "number", "variable", "string", "tag")]


def bracket_colors(theme: dict) -> list[str]:
    return ["#ffd700", "#da70d6", "#179fff"] if theme["dark"] else ["#b8860b", "#a020a0", "#0b6fb8"]


DEFAULT_THEME = "dark"
