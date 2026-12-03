"""Charts from numbers the caller already has."""

from pathlib import Path

from app.chart import render_chart

_FONT = None


def generate_echarts(title: str, labels: list[str], values: list[float], kind: str = "bar") -> dict:
    return render_chart(title, labels, values, kind)


def generate_matplotlib(path: Path, title: str, labels: list[str], values: list[float], kind: str = "bar") -> Path:
    import matplotlib

    matplotlib.use("Agg", force=False)
    import matplotlib.pyplot as plt

    _use_cjk(plt)
    fig, ax = plt.subplots(figsize=(8, 4.5))
    try:
        if kind == "pie":
            ax.pie(values, labels=labels)
        elif kind == "line":
            ax.plot(range(len(labels)), values)
            ax.set_xticks(range(len(labels)))
            ax.set_xticklabels(labels, rotation=30, ha="right")
        else:
            ax.bar(range(len(labels)), values)
            ax.set_xticks(range(len(labels)))
            ax.set_xticklabels(labels, rotation=30, ha="right")
        ax.set_title(title)
        fig.tight_layout()
        path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(path, dpi=100)
    finally:
        plt.close(fig)
    return path


def _use_cjk(plt) -> None:
    global _FONT
    if _FONT is False:
        return
    from app.toolkits.document import cjk_font

    path = cjk_font()
    if path is None:
        _FONT = False
        return
    if _FONT is None:
        from matplotlib import font_manager

        font_manager.fontManager.addfont(str(path))
        _FONT = font_manager.FontProperties(fname=str(path)).get_name()
    plt.rcParams["font.sans-serif"] = [_FONT]
    plt.rcParams["axes.unicode_minus"] = False
