"""Recover unmatched same-pitch notes without changing existing matches."""

from bisect import bisect_left, bisect_right
from collections import defaultdict


def rescue_rows(rows, window_sec, *, adjacent_anchors=False):
    # Include the configured boundary despite MIDI timestamp roundoff.
    window_sec += 1e-9
    anchors = defaultdict(list)
    insertions = defaultdict(list)
    for index, row in enumerate(rows):
        if row["alignment_type"] == "insertion":
            insertions[row["performance_pitch"]].append((row["performance_onset_sec"], index))
        elif row["alignment_type"] == "match" and row["ref_pitch"] == row["performance_pitch"]:
            anchors[row["reference_chord_index"]].append(
                (row["ref_onset_sec"], row["performance_onset_sec"])
            )

    for notes in insertions.values():
        notes.sort()

    candidates = []
    fallback_indices = set()
    for index, row in enumerate(rows):
        if row["alignment_type"] != "deletion":
            continue
        onset = row["ref_onset_sec"]
        nearby_anchors = [
            played for expected, played in anchors[row["reference_chord_index"]]
            if abs(expected - onset) <= 0.03 + 1e-9
        ]
        fallback = False
        residual_limit = window_sec
        if not nearby_anchors and adjacent_anchors:
            group = row["reference_chord_index"]
            sides = []
            for neighbor in (group - 1, group + 1):
                reliable = [(r, p) for r, p in anchors[neighbor] if abs(p-r) <= 0.05 + 1e-9]
                if reliable and max(p-r for r,p in reliable)-min(p-r for r,p in reliable) <= 0.03:
                    sides.append((sum(r for r,p in reliable)/len(reliable), sum(p for r,p in reliable)/len(reliable)))
            if len(sides) == 2 and sides[0][0] < onset < sides[1][0] and sides[0][1] < sides[1][1]:
                (r0,p0),(r1,p1) = sides
                nearby_anchors = [p0+(onset-r0)*(p1-p0)/(r1-r0)]
                residual_limit = 0.1
            elif len(sides) == 1:
                r,p = sides[0]
                nearby_anchors = [onset+p-r]
                residual_limit = 0.05
            fallback = bool(nearby_anchors)
        if not nearby_anchors:
            continue
        if fallback:
            fallback_indices.add(index)
        notes = insertions[row["ref_pitch"]]
        left = bisect_left(notes, (onset - window_sec, -1))
        right = bisect_right(notes, (onset + window_sec, len(rows)))
        for played, other in notes[left:right]:
            distance = abs(played - onset)
            if distance <= window_sec and any(abs(played - anchor) <= residual_limit for anchor in nearby_anchors):
                # Resolve ties in the source-note order used by the experiment.
                candidates.append((
                    distance, onset, row["ref_onset_tick"] or 0, row["ref_id"],
                    played, rows[other]["performance_id"], index, other,
                ))

    # New fallback accepts only mutually unique candidates and preserves pitch order.
    counts = defaultdict(int)
    for candidate in candidates:
        counts[candidate[-2]] += 1
        counts[("p", candidate[-1])] += 1
    def safe(candidate):
        *_, index, other = candidate
        if index not in fallback_indices:
            return True
        if counts[index] != 1 or counts[("p", other)] != 1:
            return False
        ref, perf = rows[index], rows[other]
        for existing in rows:
            if existing['alignment_type'] == 'match' and existing['ref_pitch'] == ref['ref_pitch']:
                if (existing['ref_onset_sec']-ref['ref_onset_sec'])*(existing['performance_onset_sec']-perf['performance_onset_sec']) <= 0:
                    return False
        return True
    candidates = [c for c in candidates if safe(c)]
    replacements = {}
    consumed = set()
    for *_, index, other in sorted(candidates):
        if index in replacements or other in consumed:
            continue
        performance = rows[other]
        replacements[index] = {
            **rows[index],
            **{key: value for key, value in performance.items() if key.startswith("performance_")},
            "alignment_type": "match",
        }
        consumed.add(other)
    return [replacements.get(index, row) for index, row in enumerate(rows) if index not in consumed]


def adjacent_window_rescue(rows, window_sec, reference_onsets, attachment_window_sec):
    """Recover mutually unique adjacent-window notes on the original song clock."""
    from .events import reference_window_owner

    anchored = {r['reference_chord_index'] for r in rows
                if r['alignment_type'] == 'match' and r['ref_pitch'] == r['performance_pitch']}
    extras = defaultdict(list)
    for j, row in enumerate(rows):
        if row['alignment_type'] == 'insertion':
            owner = reference_window_owner(reference_onsets, row['performance_onset_sec'], attachment_window_sec)
            if owner is not None:
                extras[(owner, row['performance_pitch'])].append(j)
    candidates = []
    counts = defaultdict(int)
    for i, row in enumerate(rows):
        group = row.get('reference_chord_index')
        if row['alignment_type'] != 'deletion' or group in anchored:
            continue
        for neighbor in (group - 1, group + 1):
            for j in extras[(neighbor, row['ref_pitch'])]:
                if abs(rows[j]['performance_onset_sec'] - row['ref_onset_sec']) <= window_sec + 1e-9:
                    candidates.append((i, j))
                    counts[('r', i)] += 1
                    counts[('p', j)] += 1
    matches = defaultdict(list)
    for row in rows:
        if row['alignment_type'] == 'match':
            matches[row['ref_pitch']].append(row)
    replacements, consumed = {}, set()
    for i, j in sorted(candidates, key=lambda pair: (rows[pair[0]]['ref_onset_sec'], str(rows[pair[0]]['ref_id']), str(rows[pair[1]]['performance_id']))):
        if counts[('r', i)] != 1 or counts[('p', j)] != 1:
            continue
        ref, perf = rows[i], rows[j]
        if any((m['ref_onset_sec'] - ref['ref_onset_sec']) *
               (m['performance_onset_sec'] - perf['performance_onset_sec']) <= 0
               for m in matches[ref['ref_pitch']]):
            continue
        replacement = {**ref, **{k: v for k, v in perf.items() if k.startswith('performance_')}, 'alignment_type': 'match'}
        replacements[i] = replacement
        consumed.add(j)
        matches[ref['ref_pitch']].append(replacement)
    return [replacements.get(i, row) for i, row in enumerate(rows) if i not in consumed]
