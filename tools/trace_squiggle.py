"""Turns the photo of the hand-drawn squiggle into one SVG pen path: src/squiggle.svg.

Run once whenever the drawing changes:  python3 tools/trace_squiggle.py [photo] [bottom-row-to-ignore-below]
Needs numpy, scipy and scikit-image (only here, not for the site build).

1. Find the ink: darker and bluer than the paper around it (compared with a blurred copy, so uneven
   lighting doesn't matter).
2. Thin it to a one-pixel centre line.
3. Walk that line like a pen: start at the top end and, at every crossing, carry straight on. When a
   stretch is finished, go back along ink already drawn to the nearest unfinished part, so the whole
   drawing becomes one continuous stroke that draws in order.
4. Smooth it, add the bottom half again upside down so it continues (MIRROR), and write it out as curves.
"""
import heapq
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage as ndi
from skimage.morphology import skeletonize

ROOT = Path(__file__).resolve().parent.parent
SRC = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "tools" / "squiggle-source.png"
CUT = int(sys.argv[2]) if len(sys.argv) > 2 else 2050  # the screenshot has Photos' "Explore" button below this
OUT = ROOT / "src" / "squiggle.svg"
MIRROR = True  # add the bottom half again, flipped, so the drawing is long enough for the full screen height


def ink_mask(path):
    im = np.asarray(Image.open(path).convert("RGB")).astype(float)
    r, g, b = im[..., 0], im[..., 1], im[..., 2]
    lum, blue = 0.3 * r + 0.59 * g + 0.11 * b, b - r
    score = (ndi.median_filter(lum, 25) - lum) / 12 + (blue - ndi.median_filter(blue, 25)) / 10
    ink = ndi.gaussian_filter(score, 0.7) > 1.6
    ink[CUT:] = False
    lab, n = ndi.label(ink, structure=np.ones((3, 3)))
    sizes = ndi.sum(ink, lab, range(1, n + 1))
    return np.isin(lab, np.where(sizes >= 60)[0] + 1)  # specks of dust go


N8 = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


def neighbours(p, pix):
    y, x = p
    return [(y + dy, x + dx) for dy, dx in N8 if (y + dy, x + dx) in pix]


def prune(pix, spur=8, rounds=3):
    """Remove short whiskers that thinning leaves on curves."""
    for _ in range(rounds):
        for p in [p for p in pix if len(neighbours(p, pix)) == 1]:
            chain, cur, prev = [p], p, None
            while True:
                nb = [q for q in neighbours(cur, pix) if q != prev and q not in chain]
                if len(nb) != 1 or len(neighbours(nb[0], pix)) >= 3 or len(chain) > spur:
                    break
                prev, cur = cur, nb[0]
                chain.append(cur)
            if len(chain) <= spur and len(nb) >= 1:
                pix.difference_update(chain)
    return pix


def graph(pix):
    deg = {p: len(neighbours(p, pix)) for p in pix}
    junc = {p for p in pix if deg[p] >= 3}
    # junction pixels within a couple of pixels of each other are one crossing
    node_of, nodes = {}, []
    for p in junc:
        if p in node_of:
            continue
        stack, members = [p], []
        node_of[p] = len(nodes)
        while stack:
            q = stack.pop()
            members.append(q)
            for r in junc:
                if r not in node_of and abs(r[0] - q[0]) <= 2 and abs(r[1] - q[1]) <= 2:
                    node_of[r] = len(nodes)
                    stack.append(r)
        nodes.append(tuple(np.mean(members, 0)))
    for p in pix:
        if deg[p] <= 1:
            node_of[p] = len(nodes)
            nodes.append(p)
    edges, seen = [], set()

    def walk(start, first):
        chain, prev, cur = [start, first], start, first
        while cur not in node_of:
            seen.add(cur)
            nb = [q for q in neighbours(cur, pix) if q != prev and q not in seen and (q in node_of or q not in chain)]
            if not nb:
                break
            nb.sort(key=lambda q: (q not in node_of, abs(q[0] - cur[0]) + abs(q[1] - cur[1])))
            prev, cur = cur, nb[0]
            chain.append(cur)
        return chain

    for p in list(node_of):
        for q in neighbours(p, pix):
            if q in node_of or q in seen:
                continue
            chain = walk(p, q)
            end = chain[-1]
            if end in node_of:
                a, b = node_of[p], node_of[end]
                pts = [nodes[a]] + [c for c in chain if c not in node_of] + [nodes[b]]
                edges.append((a, b, pts))
    for p in pix:  # closed loops with no crossing at all
        if p not in seen and p not in node_of:
            node_of[p] = len(nodes)
            nodes.append(p)
            for q in neighbours(p, pix):
                if q not in seen:
                    chain = walk(p, q)
                    edges.append((node_of[p], node_of[p], [p] + chain[1:] + [p]))
                    break
    return nodes, edges


def length(pts):
    return sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))


def heading(pts, k=6):
    a, b = np.array(pts[max(0, len(pts) - 1 - k)]), np.array(pts[-1])
    v = b - a
    n = np.linalg.norm(v)
    return v / n if n else np.array([1.0, 0.0])


def pen_path(nodes, edges):
    adj = {}
    for i, (a, b, _) in enumerate(edges):
        adj.setdefault(a, []).append(i)
        if b != a:
            adj.setdefault(b, []).append(i)
    unused = set(range(len(edges)))

    def oriented(i, frm):
        a, b, pts = edges[i]
        return (pts, b) if a == frm else (pts[::-1], a)

    strokes, cur, stroke, direction = [], None, [], np.array([1.0, 0.0])  # y down
    while unused:
        if cur is None:  # pen down at the highest loose end that is left
            ends = [n for n in adj if any(e in unused for e in adj[n])]
            cur = min(ends, key=lambda n: (len([e for e in adj[n] if e in unused]) != 1, nodes[n][0]))
            stroke, direction = [nodes[cur]], np.array([1.0, 0.0])
        cand = [e for e in adj.get(cur, []) if e in unused]
        if cand:
            def straightness(e):
                pts, _ = oriented(e, cur)
                out = np.array(pts[min(len(pts) - 1, 6)]) - np.array(pts[0])
                n = np.linalg.norm(out)
                return -(out / n) @ direction if n else 0
            e = min(cand, key=straightness)
            pts, cur = oriented(e, cur)
            stroke += pts[1:]
            unused.discard(e)
            direction = heading(stroke)
            continue
        # nothing new here: go back along drawn ink to the nearest node that still has undrawn ink
        dist, back, heap = {cur: 0}, {}, [(0, cur)]
        target = None
        while heap:
            d, n = heapq.heappop(heap)
            if d > dist[n]:
                continue
            if any(e in unused for e in adj.get(n, [])):
                target = n
                break
            for e in adj.get(n, []):
                pts, m = oriented(e, n)
                nd = d + length(pts)
                if nd < dist.get(m, 1e18):
                    dist[m], back[m] = nd, (n, e)
                    heapq.heappush(heap, (nd, m))
        if target is None:  # a separate piece of ink: lift the pen
            strokes.append(stroke)
            cur = None
            continue
        route, n = [], target
        while n != cur:
            p, e = back[n]
            route.append((p, e))
            n = p
        for p, e in reversed(route):
            pts, _ = oriented(e, p)
            stroke += pts[1:]
        cur = target
        direction = heading(stroke)
    if stroke:
        strokes.append(stroke)
    return strokes


def drop_retraces(strokes, keep=6):
    """The pen walk goes back over drawn ink to reach unfinished parts. Drawn on the page that shows as a
    pause, and reversed (in the mirrored half) as the line jumping and climbing. Cut those stretches out:
    the line then only ever draws new ink, in order. Short repeats (crossings) stay."""
    seen, out = set(), []
    for s in strokes:
        run, again = [], []
        for p in s:
            key = (round(p[0]), round(p[1]))
            if key in seen:
                again.append(p)
                continue
            if again:
                if len(again) <= keep:
                    run += again        # just crossing an earlier line
                else:
                    if len(run) > 1:
                        out.append(run)
                    run = [again[-1]]   # start again where the new ink begins
                again = []
            run.append(p)
            seen.add(key)
        if len(run) > 1:
            out.append(run)
    return out


def smooth(pts, sigma=1.4, eps=0.45):
    a = np.array(pts, float)
    if len(a) > 5:
        a = np.stack([ndi.gaussian_filter1d(a[:, i], sigma, mode="nearest") for i in (0, 1)], 1)

    def rdp(seg):
        if len(seg) < 3:
            return seg
        s, e = seg[0], seg[-1]
        d = np.abs(np.cross(e - s, seg - s)) / (np.linalg.norm(e - s) or 1)
        i = int(np.argmax(d))
        return np.vstack([rdp(seg[: i + 1])[:-1], rdp(seg[i:])]) if d[i] > eps else np.array([s, e])
    return rdp(a)


def mirror_bottom(strokes):
    """Make the drawing longer: reflect its bottom half upside down below the lowest point, so the
    line runs into its own reflection and carries on. The copy is drawn in reverse, so it starts at
    the join and travels down, away from it."""
    allp = np.vstack(strokes)
    top, bottom = allp[:, 0].min(), allp[:, 0].max()
    mid = (top + bottom) / 2
    extra = []
    for s in reversed(strokes):
        run = []
        for y, x in s[::-1]:
            if y >= mid:
                run.append((2 * bottom - y, x))
            elif run:
                extra.append(np.array(run))
                run = []
        if run:
            extra.append(np.array(run))
    return strokes + [r for r in extra if length(r) > 10]


def to_d(strokes, ox, oy):
    """One path element per stroke: SVG restarts dashes at every pen lift, so each stroke is drawn on its own."""
    return "".join(f'<path d="{stroke_d(s, ox, oy)}"/>' for s in strokes)


def stroke_d(s, ox, oy):
    out = []
    for s in [s]:
        p = [(x - ox, y - oy) for y, x in s]  # (row, col) -> (x, y)
        out.append(f"M{p[0][0]:.1f} {p[0][1]:.1f}")
        for i in range(len(p) - 1):  # Catmull-Rom through the points, as cubic curves
            p0, p1, p2 = p[max(i - 1, 0)], p[i], p[i + 1]
            p3 = p[min(i + 2, len(p) - 1)]
            c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
            c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
            out.append(f"C{c1[0]:.1f} {c1[1]:.1f} {c2[0]:.1f} {c2[1]:.1f} {p2[0]:.1f} {p2[1]:.1f}")
    return "".join(out).replace(" -", "-")


def main():
    mask = ink_mask(SRC)
    pix = {tuple(p) for p in np.argwhere(skeletonize(mask))}
    pix = prune(pix)
    nodes, edges = graph(pix)
    strokes = [smooth(s) for s in drop_retraces(pen_path(nodes, edges))]
    strokes = [s for s in strokes if length(s) > 10]
    if MIRROR:
        strokes = mirror_bottom(strokes)
    # draw strictly downward: each piece starts at its upper end, pieces in order of where they start
    strokes = [s if s[0][0] <= s[-1][0] else s[::-1] for s in strokes]
    strokes.sort(key=lambda s: s[0][0])
    allp = np.vstack(strokes)
    width = round(mask.sum() / max(len(pix), 1), 1)  # ink area / centre-line length = pen width
    m = width + 2
    y0, x0 = allp.min(0) - m
    y1, x1 = allp.max(0) + m
    d = to_d(strokes, x0, y0)
    OUT.write_text(f'<svg viewBox="0 0 {x1 - x0:.0f} {y1 - y0:.0f}" data-pen="{width}">{d}</svg>\n',
                   encoding="utf-8")
    print(f"{len(strokes)} stroke(s), {len(edges)} pieces, pen {width}px, "
          f"{x1 - x0:.0f}x{y1 - y0:.0f}, {len(d) // 1024} KB -> {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
