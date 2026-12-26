"""Draws the Writeup's figures. Plots use only files in results/; nothing is typed in here.

  figures.py static     cover and architecture
  figures.py results    score against calls, and the failure breakdown
"""
import collections, json, pathlib, sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Circle

LAB = pathlib.Path(__file__).resolve().parents[1]; OUT = LAB / "writeup"
INK, SOFT, GRID, BLUE, ORANGE, AQUA = "#191919", "#666666", "#e7e7e7", "#257de0", "#f47230", "#00b894"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 13, "text.color": INK, "axes.edgecolor": GRID, "axes.labelcolor": SOFT, "xtick.color": SOFT, "ytick.color": SOFT})
CAUSES = ["no deliverable", "wrong format", "missed requirement", "misread requirement", "wrong operating case", "unit error", "optimisation broke a constraint", "not determined"]


def box(ax, x, y, w, h, title, sub="", fill="#ffffff", edge=INK, ink=INK):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.12", fc=fill, ec=edge, lw=1.5))
    ax.text(x + w / 2, y + h * (0.66 if sub else 0.5), title, ha="center", va="center", weight="bold", size=13, color=ink)
    if sub: ax.text(x + w / 2, y + h * 0.3, sub, ha="center", va="center", size=10.5, color=SOFT if ink == INK else ink, linespacing=1.25)


def arrow(ax, a, b, text="", at=None, style="-|>", dash=False):
    ax.annotate("", b, a, arrowprops=dict(arrowstyle=style, color=SOFT, lw=1.6, shrinkA=2, shrinkB=2, ls="--" if dash else "-"))
    if text: ax.text(*at, text, size=10.5, color=SOFT, ha="center", va="center")


def architecture():
    fig, ax = plt.subplots(figsize=(13, 6.6)); ax.set(xlim=(0, 13), ylim=(0, 6.6)); ax.axis("off")
    B, G = "#e6f0fc", "#f4f4f4"
    box(ax, .2, 3.35, 1.8, 1.1, "Documents", "specs, drawings,\ntables, addenda", G, "#bbbbbb")
    box(ax, 2.7, 4.5, 2.1, 1.15, "Reader A", "clause by clause", B, BLUE); box(ax, 2.7, 2.15, 2.1, 1.15, "Reader B", "case by case", B, BLUE)
    box(ax, 5.5, 3.3, 2.0, 1.2, "Compare", "Python: units, limits,\ncases, sources", G, "#bbbbbb")
    box(ax, 5.5, 5.2, 2.0, 1.1, "Adjudicator", "reopens the source", B, BLUE)
    box(ax, 8.2, 3.3, 1.9, 1.2, "Worker", "designs from the\nmerged ledger", B, BLUE); box(ax, 10.8, 3.3, 2.0, 1.2, "Checker", "fresh session,\nown calculations", B, BLUE)
    box(ax, 8.2, .55, 4.6, 1.15, "Deliverable guard", "exists? opens? back up, restore, retry", G, "#bbbbbb")
    arrow(ax, (2.0, 4.1), (2.7, 4.9)); arrow(ax, (2.0, 3.7), (2.7, 2.9)); arrow(ax, (4.8, 4.9), (5.5, 4.15)); arrow(ax, (4.8, 2.85), (5.5, 3.6))
    arrow(ax, (6.5, 4.5), (6.5, 5.2), "only rows\nthat differ", (7.2, 4.85), "<|-|>"); arrow(ax, (7.5, 3.9), (8.2, 3.9), "ledger", (7.85, 4.12))
    arrow(ax, (10.1, 4.15), (10.8, 4.15), "files", (10.45, 4.34)); arrow(ax, (10.8, 3.6), (10.1, 3.6), "fails", (10.45, 3.4), dash=True)
    arrow(ax, (9.15, 3.3), (9.15, 1.7), style="<|-|>"); arrow(ax, (11.8, 3.3), (11.8, 1.7), style="<|-|>")
    ax.text(3.75, 3.9, "neither sees\nthe other's list", ha="center", va="center", size=10.5, color=SOFT)
    ax.add_patch(FancyBboxPatch((.25, .55), .3, .3, boxstyle="round,pad=0,rounding_size=0.05", fc=B, ec=BLUE)); ax.text(.7, .7, "model session (new, no shared history)", va="center", size=11)
    ax.add_patch(FancyBboxPatch((.25, 1.05), .3, .3, boxstyle="round,pad=0,rounding_size=0.05", fc=G, ec="#bbbbbb")); ax.text(.7, 1.2, "files or plain Python", va="center", size=11)
    fig.savefig(OUT / "fig1_architecture.png", dpi=150, bbox_inches="tight", facecolor="white"); plt.close(fig)


def cover():
    fig, ax = plt.subplots(figsize=(12, 6.3)); ax.set(xlim=(0, 12), ylim=(0, 6.3)); ax.axis("off"); fig.patch.set_facecolor("#10233b")
    ax.set_position([0, 0, 1, 1])
    for x, c, seed in ((6.7, "#9cc6f7", 0), (9.1, "#f7b48c", 3)):
        ax.add_patch(FancyBboxPatch((x, 1.2), 2.0, 3.9, boxstyle="round,pad=0,rounding_size=0.08", fc="#f7f9fc", ec=c, lw=3))
        for i in range(9):
            hit = i == 5
            ax.plot([x + .25, x + .25 + (1.45 if hit else 1.0 + ((i * 7 + seed) % 5) * .12)], [4.7 - i * .39] * 2, lw=8 if hit else 5, color=(ORANGE if hit else "#c5d0de"), solid_capstyle="round")
    ax.add_patch(Circle((8.9, 2.75), .62, fill=False, ec="#f2a600", lw=6)); ax.plot([9.34, 9.95], [2.31, 1.6], color="#f2a600", lw=8, solid_capstyle="round")
    ax.text(.7, 3.75, "Two-Reader", size=44, weight="bold", color="white"); ax.text(.72, 2.55, "Read the documents twice.\nReopen only what differs.", size=20, color="#c9d8ea", linespacing=1.5)
    fig.savefig(OUT / "cover.png", dpi=120, facecolor=fig.get_facecolor()); plt.close(fig)


def load():
    rows = [json.loads(p.read_text()) for p in sorted((LAB / "results").glob("*.json"))]
    return [r for r in rows if "score" in r]


def score_cost():
    rows = [r for r in load() if r["arm"] != "final" and r["total"]]
    if not rows: print("no experiment results yet: fig2 not drawn"); return
    groups = collections.defaultdict(list)
    for r in rows: groups[(r["arm"], r["model"].split("/")[-1])].append(r)
    if len(groups) > 3: print("more than three series in one scatter: split the figure by model")
    fig, ax = plt.subplots(figsize=(9, 5.6))
    for ((arm, model), rs), c, m in zip(sorted(groups.items()), (BLUE, ORANGE, AQUA), "osD"):
        x, y = [r["total"]["calls"] for r in rs], [r["score"] for r in rs]
        ax.scatter(x, y, s=64, color=c, marker=m, edgecolor="white", lw=1.2, label=f"{arm}, {model} (n={len(rs)})", zorder=3)
        ax.scatter([sum(x) / len(x)], [sum(y) / len(y)], s=240, color=c, marker=m, edgecolor=INK, lw=1.5, zorder=4)
    ax.set(xlabel="Model calls per task", ylabel="Task score", ylim=(-.03, 1.03)); ax.grid(color=GRID); ax.set_axisbelow(True); ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(.5, -.14), ncol=2, fontsize=11); ax.set_title("Small marks: single runs. Large marks: means.", loc="left", size=12, color=SOFT)
    fig.savefig(OUT / "fig2_score_cost.png", dpi=150, bbox_inches="tight", facecolor="white"); plt.close(fig)


def failures():
    f = LAB / "results" / "failure_causes.json"  # {task: cause}, written from the final runs' records
    if not f.exists(): print("no failure classification yet: fig3 not drawn"); return
    causes = json.loads(f.read_text()); count = collections.Counter(causes.values()); assert set(count) <= set(CAUSES), count
    names = [c for c in sorted(CAUSES, key=lambda c: count[c])]
    fig, ax = plt.subplots(figsize=(9, 4.8)); ax.barh(names, [count[n] for n in names], color=BLUE, height=.6)
    for i, n in enumerate(names): ax.text(count[n] + .1, i, str(count[n]), va="center")
    ax.xaxis.set_visible(False); ax.spines[["top", "right", "bottom"]].set_visible(False); ax.tick_params(length=0)
    done = sum(r["arm"] == "final" for r in load()); ax.set_title(f"Main cause per failed or low-scoring task ({len(causes)} of {done} measured; {29 - done} of 29 not measured)", loc="left", size=12, color=SOFT)
    fig.savefig(OUT / "fig3_failures.png", dpi=150, bbox_inches="tight", facecolor="white"); plt.close(fig)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    if sys.argv[1:] == ["static"]: cover(); architecture()
    else: score_cost(); failures()
