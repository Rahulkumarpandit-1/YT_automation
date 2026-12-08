#!/usr/bin/env python3
"""Placeholder timeline from a script, BEFORE there is a voice recording (version 1 of a video).
Script lines look like `[shot] words words.` (one staging beat per [shot]). Word durations are estimated from syllables.
  python3 src/engine/tools/estimate_timeline.py src/videos/<id>/script.txt src/videos/<id>/timeline.ts [syllables_per_second]
When the voice exists, replace this with timeline.py (real word timings)."""
import re, sys, json

SPOKEN = {'743,801': 'seven forty three eight oh one', '1920': 'nineteen twenty'}

def syl(w):
    w = SPOKEN.get(w.strip('.,:"'), w); n = 0
    for t in w.lower().split():
        t = re.sub(r'[^a-z]', '', t)
        n += max(1, len(re.findall(r'[aeiouy]+', t)) - (1 if t.endswith('e') and len(t) > 3 and not t.endswith('le') else 0))
    return n

src, dst = sys.argv[1], sys.argv[2]
SPS = float(sys.argv[3]) if len(sys.argv) > 3 else 6.1
words = []
for line in open(src).read().strip().splitlines():
    m = re.match(r'\[(\w+)\]\s*(.*)', line.strip())
    if not m: continue
    name, txt = m.groups()
    for t in txt.split(): words.append([t, name])
t = 0.15; W = []; start = {}
for w, name in words:
    if name not in start: start[name] = round(t, 3)
    d = max(0.16, syl(w) / SPS); W.append([w, round(t, 3), round(t + d, 3)]); t += d
    if re.search(r'[.!?]"?$', w): t += 0.3
    elif re.search(r'[,:]"?$', w): t += 0.14
end = round(W[-1][2] + 0.3, 2)
caps = []; a = 0
for i, (w, _, _) in enumerate(W):
    n = i - a + 1
    if re.search(r'[.,:!?]"?$', w) or n == 3 or i == len(W) - 1 or (n == 2 and len(w) > 8): caps.append([a, i]); a = i + 1
ss = {k: int(round(v * 30)) for k, v in start.items()}
open(dst, 'w').write(f"""// ESTIMATED word timings (no voice yet): {len(W)} words, {end:.2f} s, {len(W) / W[-1][2]:.2f} words/s. Made by estimate_timeline.py.
// With a real voice: python3 src/engine/tools/timeline.py script.txt words.json <voice.wav> timeline.ts
export const FPS = 30;
export const WORDS: [string, number, number][] = {json.dumps(W)};
export const CAPS: [number, number][] = {json.dumps(caps)};
export const SHOT_START: Record<string, number> = {json.dumps(ss)};
export const SHOT_REAL: Record<string, number> = {json.dumps(start)};
export const WORDS_REAL = WORDS;
export const END_REAL = {end};
export const VOICE_END = {end};
export const OLD_TOTAL = Math.ceil(VOICE_END * 30);
export const WARP: [number, number][] = [[0, 0], [{end}, {end}]];
export const warp = (t: number) => t;
""")
print(len(W), 'words', end, 's'); print(json.dumps(start))
