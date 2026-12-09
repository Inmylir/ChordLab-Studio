from bisect import bisect_right
from collections import defaultdict
import csv
import io
import json
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZIP_DEFLATED, ZipFile

from mido import Message, MetaMessage, MidiFile, MidiTrack, bpm2tempo

from .chord_symbols import NAMES, QUALITIES, lab_label
from .transcription import projection

TICKS = 960


def chord_notes(chords, options):
    previous = []
    for chord in chords:
        if not chord["notes"]:
            continue
        root = NAMES.index(chord["root"])
        bass = NAMES.index(chord["bass"])
        base = (options.octave + 1) * 12 + root
        stem = chord["chord"].split("/")[0][len(chord["root"]):]
        offsets = QUALITIES[stem][1]
        pitches = [base + offset for offset in offsets]
        if options.voicing != "root" and bass != root:
            pitches = sorted([base + (bass - root) % 12 - 12] + [p for p in pitches if p % 12 != bass])
        if options.voicing == "smooth" and previous:
            center = sum(previous) / len(previous)
            variations = [sorted(pitches[q:] + [p + 12 for p in pitches[:q]]) for q in range(len(pitches))]
            candidates = [[p + shift for p in v] for v in variations for shift in (-12, 0, 12)]
            if bass != root:
                candidates = [v for v in candidates if v[0] % 12 == bass]
            pitches = min(candidates, key=lambda v: abs(sum(v) / len(v) - center) +
                          sum(min(abs(p - old) for old in previous) for p in v) / len(v))
        pitches = [p - 12 if p > 127 else max(0, p) for p in pitches]
        previous = pitches
        start, end = chord["start"], chord["end"]
        if options.style == "piano":
            # Rearticulate the chord and alternate the bass in eighth-note-like subdivisions.
            step = min(.36, (end - start) / 4)
            for i in range(4):
                point = start + i * step
                for pitch in ([max(0, pitches[0] - 12)] if i % 2 == 0 else pitches):
                    yield {"start": point, "end": min(end, point + step * .90), "pitch": pitch, "velocity": 72}
        else:
            for i, pitch in enumerate(pitches):
                delay = i * min(.14, (end - start) / (len(pitches) + 1)) if options.style == "arpeggio" else 0
                yield {"start": start + delay, "end": end, "pitch": pitch, "velocity": 80}


def clock(rhythm):
    changes = rhythm["tempo_changes"]
    initial = changes[0]["bpm"] if changes else rhythm["bpm"] or 120
    points = [0.]
    tempos = [bpm2tempo(initial)]
    ticks = [0]
    for event in changes:
        seconds = event["time"]
        ticks_at_change = ticks[-1] + round((seconds - points[-1]) * 1e6 * TICKS / tempos[-1])
        if ticks_at_change > ticks[-1]:
            ticks.append(ticks_at_change)
            points.append(seconds)
            tempos.append(bpm2tempo(event["bpm"]))
    def at(second):
        i = bisect_right(points, second) - 1
        return ticks[i] + round((second - points[i]) * 1e6 * TICKS / tempos[i])
    return at, list(zip(ticks, tempos))


def midi_data(payload, chords, notes, options):
    kind = options.midi
    streams = {}
    separated = bool(payload.get("stems"))
    original = [note for note in notes if not separated or not note["track"].startswith("stem-")]
    if kind in {"chords", "complete"}:
        streams["Chords"] = list(chord_notes(chords, options))
    if kind in {"melody", "bass", "complete"}:
        for voice in ("melody", "bass") if kind == "complete" else (kind,):
            streams[voice.title()] = projection(original, voice)
    if kind in {"transcription", "multitrack"}:
        grouped = defaultdict(list)
        selected = original if kind == "transcription" else [
            note for note in notes if not separated or note["track"].startswith("stem-")
        ]
        for note in selected:
            grouped[note["track"]].append(note)
        streams.update(grouped if grouped else {"Transcription": []})

    midi = MidiFile(type=1, ticks_per_beat=TICKS)
    tick_at, changes = clock(payload["rhythm"])
    conductor = MidiTrack()
    midi.tracks.append(conductor)
    conductor.name = "ChordLab Studio"
    timed = [(tick, 0, MetaMessage("set_tempo", tempo=tempo)) for tick, tempo in changes]
    if payload["rhythm"]["meter"]:
        number, denominator = map(int, payload["rhythm"]["meter"].split("/"))
        timed.append((0, 1, MetaMessage("time_signature", numerator=number, denominator=denominator)))
    for section in payload["structure"]:
        timed.append((tick_at(section["start"]), 2, MetaMessage("marker", text=section["label"])))
    for event in payload["rhythm"]["beats"]:
        if event["downbeat"]:
            timed.append((tick_at(event["time"]), 2, MetaMessage("marker", text=f'Bar {event["bar"]}')))
    add_timed(conductor, timed)
    channels = [i for i in range(16) if i != 9]
    for index, (name, stream) in enumerate(streams.items()):
        track = MidiTrack()
        midi.tracks.append(track)
        track.name = name
        channel = channels[index % len(channels)]
        by_pitch = defaultdict(list)
        for note in stream:
            by_pitch[note["pitch"]].append(note)
        timed = []
        polyphonic = sorted(stream, key=lambda n: n["start"])
        bends_safe = all(a["end"] <= b["start"] for a, b in zip(polyphonic, polyphonic[1:]))
        for pitch, notes in by_pitch.items():
            previous = None
            for note in sorted(notes, key=lambda row: (row["start"], row["end"])):
                start = tick_at(note["start"])
                end = max(start + 1, tick_at(note["end"]))
                if previous and start <= previous[0]:
                    if start == previous[0] and end > previous[1]:
                        previous[1] = end
                    continue
                if previous:
                    previous[1] = min(previous[1], start)
                previous = [start, end, note]
                timed.append(previous)
        messages = []
        for start, end, note in timed:
            messages.extend([(start, 3, Message("note_on", note=note["pitch"], velocity=note["velocity"], channel=channel)),
                             (end, 0, Message("note_off", note=note["pitch"], channel=channel))])
            bends = note.get("pitch_bends", []) if bends_safe else []
            for i, bend in enumerate(bends):
                position = start + (end - start) * i // len(bends)
                messages.append((position, 2, Message("pitchwheel", pitch=max(-8192, min(8191, int(bend * 4096 / 3))),
                                                      channel=channel)))
            if bends:
                messages.append((end, 1, Message("pitchwheel", pitch=0, channel=channel)))
        add_timed(track, messages)
    stream = io.BytesIO()
    midi.save(file=stream)
    return stream.getvalue()


def add_timed(track, events):
    previous = 0
    for tick, _, message in sorted(events, key=lambda event: (event[0], event[1])):
        track.append(message.copy(time=tick - previous))
        previous = tick


def csv_data(chords):
    out = io.StringIO()
    fields = ["start", "end", "chord", "root", "quality", "bass", "confidence", "confidence_type", "roman_numeral", "source"]
    writer = csv.DictWriter(out, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(chords)
    return out.getvalue().encode("utf-8-sig")


def lab_data(chords):
    return "".join(f'{c["start"]:.6f}\t{c["end"]:.6f}\t{lab_label(c["chord"])}\n' for c in chords).encode()


def text_data(chords):
    return (" → ".join(c["chord"] for c in chords) + "\n").encode()


def musicxml_data(chords):
    score = Element("score-partwise", version="4.0")
    parts = SubElement(score, "part-list")
    item = SubElement(parts, "score-part", id="P1")
    SubElement(item, "part-name").text = "Chord symbols"
    part = SubElement(score, "part", id="P1")
    measure = SubElement(part, "measure", number="1", implicit="yes")
    attrs = SubElement(measure, "attributes")
    SubElement(attrs, "divisions").text = "1000"
    last = 0
    for chord in chords:
        if not chord["root"]:
            continue
        time = round(chord["start"] * 2000)
        if time > last:
            forward = SubElement(measure, "forward")
            SubElement(forward, "duration").text = str(time - last)
        last = time
        harmony = SubElement(measure, "harmony")
        root = SubElement(harmony, "root")
        SubElement(root, "root-step").text = chord["root"][0]
        if len(chord["root"]) > 1:
            SubElement(root, "root-alter").text = "1"
        kinds = {"dominant7": "dominant", "major7": "major-seventh", "minor7": "minor-seventh",
                 "half_diminished7": "half-diminished", "diminished7": "diminished-seventh",
                 "suspended2": "suspended-second", "suspended4": "suspended-fourth", "major6": "major-sixth",
                 "minor6": "minor-sixth", "dominant9": "dominant-ninth", "major9": "major-ninth", "minor9": "minor-ninth"}
        natural = {"major", "minor", "augmented", "diminished"}
        kind = chord["quality"] if chord["quality"] in natural else kinds.get(chord["quality"], "other")
        SubElement(harmony, "kind", text=chord["chord"]).text = kind
        if chord["bass"] != chord["root"]:
            bass = SubElement(harmony, "bass")
            SubElement(bass, "bass-step").text = chord["bass"][0]
            if len(chord["bass"]) > 1:
                SubElement(bass, "bass-alter").text = "1"
    return tostring(score, encoding="utf-8", xml_declaration=True)


def create_export(target: Path, payload, chords, notes, options, report):
    format_ = options.format
    methods = {"lab": lab_data, "csv": csv_data, "txt": text_data, "musicxml": musicxml_data}
    if format_ == "mid":
        target.write_bytes(midi_data(payload, chords, notes, options))
    elif format_ in methods:
        target.write_bytes(methods[format_](chords))
    elif format_ == "json":
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        with ZipFile(target, "w", ZIP_DEFLATED) as archive:
            archive.writestr("analysis.json", json.dumps(report, ensure_ascii=False, indent=2))
            for suffix, fn in methods.items():
                archive.writestr("chords." + suffix, fn(chords))
            kinds = ["chords"] if not notes else ["chords", "transcription", "melody", "bass", "complete"]
            if len({note["track"] for note in notes if payload.get("stems") and
                    note["track"].startswith("stem-")}) >= 2:
                kinds.append("multitrack")
            for kind in kinds:
                archive.writestr(kind + ".mid", midi_data(payload, chords, notes, options.model_copy(update={"midi": kind})))
