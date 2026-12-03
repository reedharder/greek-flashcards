"""Build Anki decks (.apkg), audio, and the study-app card bundle.

Usage: python3 build/build.py
Outputs:
  anki/*.apkg            one deck per week/task, plus Greek_All.apkg
  anki/media/*.mp3       audio in two voices (see tts.py)
  app/cards.json         card data for the study app
"""
import hashlib
import html
import json
import os
import re
import subprocess
import unicodedata

import genanki

from data import (WEEKS, PARADIGMS, EXTRAS, ALPHABET, DIPHTHONGS, VOCAB, VERB_SLOTS, VERB_NOTES, VERB_ENGLISH,
                  ACCENT_PATTERNS, ACCENT_RULES, CONSONANT_PERFECTS)
import conjugate

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ANKI = os.path.join(ROOT, "anki")
MEDIA = os.path.join(ANKI, "media")
APP = os.path.join(ROOT, "app")
os.makedirs(MEDIA, exist_ok=True)
os.makedirs(APP, exist_ok=True)

GREEK = re.compile(r"[Ͱ-Ͽἀ-῿]")


def nfc(s):
    return unicodedata.normalize("NFC", s)


def speakable(text):
    """Greek-only text for TTS: drop macrons/breves, Latin glosses, punctuation."""
    s = unicodedata.normalize("NFD", text)
    s = s.replace("̄", "").replace("̆", "")
    s = nfc(s)
    s = re.sub(r"\(([^)]*)\)", lambda m: m.group(1) if not re.search(r"[A-Za-z]", m.group(1)) and len(m.group(1)) <= 2 else " ", s)
    s = re.sub(r"\b(or|before|vowels|smooth|rough)\b", " ", s)
    s = re.sub(r"[A-Za-z.;:+\-—/]", " ", s)
    s = s.replace("᾿", "").replace("’", "")
    return re.sub(r"\s+", " ", s).strip(" ,")


_audio_jobs = {}   # key -> {"key", "text", "slow"}; rendered in every voice by tts.py
VOICES = ["lessac", "melina"]
ANKI_VOICE = "lessac"  # Anki cards carry one voice; the app lets you switch


NO_AUDIO = False   # set while building tables that get no audio (the Unit 5 verbs in the verb picker)


def audio(text, slow=False):
    """Register text for TTS; return its voice-independent clip key, or None if there is no Greek."""
    say = speakable(text)
    if NO_AUDIO or not GREEK.search(say):
        return None
    key = hashlib.sha1((say + ("|slow" if slow else "")).encode()).hexdigest()[:12]
    _audio_jobs[key] = {"key": key, "text": say, "slow": slow}
    return key


def render_audio():
    jobs = os.path.join(APP, "tts_jobs.json")
    json.dump(list(_audio_jobs.values()), open(jobs, "w"), ensure_ascii=False)
    py = os.path.join(ROOT, ".venv-tts", "bin", "python")
    subprocess.run([py, os.path.join(ROOT, "build", "tts.py"), jobs], check=True)
    os.remove(jobs)
    keep = {f"{v}_{k}.mp3" for v in VOICES for k in _audio_jobs}
    for fn in os.listdir(MEDIA):
        if fn.endswith(".mp3") and fn not in keep:
            os.remove(os.path.join(MEDIA, fn))


def g(s):
    return f'<span class="gk">{html.escape(nfc(s))}</span>'


# ---------------------------------------------------------------------------
# Card generation (one neutral format shared by Anki and the app)
# ---------------------------------------------------------------------------
cards_by_deck = {}   # deck_key -> {"meta":..., "cards":[...]}


def add_deck(key, week, kind, title, description):
    cards_by_deck[key] = {"key": key, "week": week, "kind": kind, "title": title,
                          "description": description, "cards": []}


def add(key, cid, front, back, front_audio=None, back_audio=None, tags=()):
    cards_by_deck[key]["cards"].append({
        "id": cid, "front": front, "back": back,
        "frontAudio": front_audio, "backAudio": back_audio, "tags": list(tags)})


def noun_table_html(p):
    rows = []
    for slot, form, end in zip(p["slots"], p["forms"], p["endings"]):
        rows.append(f"<tr><th>{slot}</th><td>{g(form)}</td><td class='end'>{g(end)}</td></tr>")
    return (f"<table class='para'><caption>{g(p['lemma'])} “{p['gloss']}” ({p['gender']})</caption>"
            + "".join(rows) + "</table>")


def order(slots):
    return "singular → dual → plural" if any("du." in s for s in slots) else "singular → plural"


def build_noun_deck(key, nouns):
    for p in nouns:
        lem = p["lemma"]
        head = f"{g(lem)} <span class='meta'>({p['gender']}, “{p['gloss']}”)</span>"
        # production
        for slot, form, end in zip(p["slots"], p["forms"], p["endings"]):
            add(key, f"{key}-{lem}-{slot}",
                f"<div class='prompt'>{head}</div><div class='ask'>{slot}</div>",
                f"<div class='answer'>{g(form)}</div><div class='meta'>ending {g(end)} · {p['group']}</div>",
                back_audio=audio(form), tags=["produce", p["group"]])
        # parsing (one card per distinct form)
        seen = {}
        for slot, form in zip(p["slots"], p["forms"]):
            seen.setdefault(form, []).append(slot)
        for form, slots in seen.items():
            add(key, f"{key}-{lem}-parse-{form}",
                f"<div class='answer'>{g(form)}</div><div class='ask'>Parse: gender, number, case</div>",
                f"<div class='answer small'>{p['gender']} {' <i>or</i> '.join(slots)}</div>"
                f"<div class='meta'>of {g(lem)} “{p['gloss']}”</div>",
                front_audio=audio(form), tags=["parse", p["group"]])
        # recitation
        add(key, f"{key}-{lem}-recite",
            f"<div class='prompt'>Recite {head}</div><div class='ask'>{order(p['slots'])} · N G D A V</div>",
            noun_table_html(p) + f"<div class='meta'>{p['source']}</div>",
            back_audio=audio(", ".join(p["forms"]), slow=True), tags=["recite", p["group"]])


def build_article_deck(key, a):
    slots, gens, forms = a["slots"], a["genders"], a["forms"]
    seen = {}
    for slot, row in zip(slots, forms):
        for gen, form in zip(gens, row):
            add(key, f"{key}-{slot}-{gen}",
                f"<div class='prompt'>Definite article</div><div class='ask'>{gen} {slot}</div>",
                f"<div class='answer'>{g(form)}</div>", back_audio=audio(form), tags=["produce", "article"])
            seen.setdefault(form, []).append(f"{gen} {slot}")
    for form, labels in seen.items():
        add(key, f"{key}-parse-{form}",
            f"<div class='answer'>{g(form)}</div><div class='ask'>Parse the article: gender, number, case</div>",
            f"<div class='answer small'>{' <i>or</i> '.join(labels)}</div>",
            front_audio=audio(form), tags=["parse", "article"])
    rows = "".join(f"<tr><th>{s}</th>" + "".join(f"<td>{g(f)}</td>" for f in r) + "</tr>" for s, r in zip(slots, forms))
    table = (f"<table class='para'><caption>{g(a['lemma'])}</caption><tr><th></th>"
             + "".join(f"<th>{x}</th>" for x in gens) + "</tr>" + rows + "</table>")
    for i, gen in enumerate(gens):
        col = [r[i] for r in forms]
        add(key, f"{key}-recite-{gen}",
            f"<div class='prompt'>Recite the article: {gen}</div><div class='ask'>{order(slots)} · N G D A</div>",
            table + f"<div class='meta'>{a['source']}</div>",
            back_audio=audio(", ".join(col), slow=True), tags=["recite", "article"])


def build_adjective_deck(key, adjs):
    for a in adjs:
        slots, gens, forms, ends, lem = a["slots"], a["genders"], a["forms"], a["endings"], a["lemma"]
        head = f"{g(lem)} <span class='meta'>(“{a['gloss']}”)</span>"
        seen = {}
        for slot, row, erow in zip(slots, forms, ends):
            for gen, form, end in zip(gens, row, erow):
                add(key, f"{key}-{lem}-{gen}-{slot}",
                    f"<div class='prompt'>{head}</div><div class='ask'>{gen} {slot}</div>",
                    f"<div class='answer'>{g(form)}</div><div class='meta'>ending {g(end)} · {a['group']}</div>",
                    back_audio=audio(form), tags=["produce", a["group"]])
                seen.setdefault(form, []).append(f"{gen} {slot}")
        for form, labels in seen.items():
            add(key, f"{key}-{lem}-parse-{form}",
                f"<div class='answer'>{g(form)}</div><div class='ask'>Parse: gender, number, case</div>",
                f"<div class='answer small'>{' <i>or</i> '.join(labels)}</div><div class='meta'>of {g(lem)} “{a['gloss']}”</div>",
                front_audio=audio(form), tags=["parse", a["group"]])
        rows = "".join(f"<tr><th>{s}</th>" + "".join(f"<td>{g(f)}</td>" for f in r) + "</tr>" for s, r in zip(slots, forms))
        table = (f"<table class='para'><caption>{g(lem)} “{a['gloss']}”</caption><tr><th></th>"
                 + "".join(f"<th>{x}</th>" for x in gens) + "</tr>" + rows + "</table>")
        for i, gen in enumerate(gens):
            add(key, f"{key}-{lem}-recite-{gen}",
                f"<div class='prompt'>Recite {head}: {gen}</div><div class='ask'>{order(slots)} · N G D A V</div>",
                table + f"<div class='meta'>{a['source']}</div>",
                back_audio=audio(", ".join(r[i] for r in forms), slow=True), tags=["recite", a["group"]])


NU_NOTE = "<br>(ν) = movable ν: added before a vowel or at a pause, often dropped before a consonant"


def build_verb_deck(key, verbs, extras):
    seen = {}
    for v in verbs:
        trans = v.get("trans") or [""] * len(VERB_SLOTS)   # subjunctive/optative: no paradigm translation
        for slot, form, end, tr in zip(VERB_SLOTS, v["forms"], v["endings"], trans):
            add(key, f"{key}-{v['tense']}-{slot}",
                f"<div class='prompt'>{g(v['lemma'])} · {v['label']}</div><div class='ask'>{slot}</div>",
                f"<div class='answer'>{g(form)}</div><div class='meta'>{f'“{tr}” · ' if tr else ''}ending {g(end)}{NU_NOTE if '(ν)' in form else ''}</div>",
                back_audio=audio(form), tags=["produce", v["tense"]])
            seen.setdefault(form, []).append((f"{slot} {v['label']}", tr))
    for form, labels in seen.items():
        translate = " — and translate" if any(t for _, t in labels) else ""
        add(key, f"{key}-parse-{form}",
            f"<div class='answer'>{g(form)}</div><div class='ask'>Parse: person, number, tense, mood, voice{translate}</div>",
            "<div class='answer small'>" + " <i>or</i><br>".join(f"{l} — “{t}”" if t else l for l, t in labels) + "</div>",
            front_audio=audio(form), tags=["parse"])
    for v in verbs:
        rows = "".join(f"<tr><th>{s}</th><td>{g(f)}</td><td class='end'>{g(e)}</td></tr>"
                       for s, f, e in zip(VERB_SLOTS, v["forms"], v["endings"]))
        add(key, f"{key}-recite-{v['tense']}",
            f"<div class='prompt'>Recite {g(v['lemma'])}: {v['label']}</div><div class='ask'>1 2 3 singular → 1 2 3 plural</div>",
            f"<table class='para'><caption>{v['label']} · stem {g(v['stem'])}</caption>{rows}</table>"
            f"<div class='meta'>{v['source']}{NU_NOTE if any('(ν)' in f for f in v['forms']) else ''}</div>",
            back_audio=audio(", ".join(v["forms"]), slow=True), tags=["recite", v["tense"]])
    for i, (prompt, ans, note) in enumerate(extras):
        add(key, f"{key}-extra-{i}", f"<div class='prompt'>{g(prompt)}</div>",
            f"<div class='answer'>{g(ans)}</div><div class='meta'>{note}</div>",
            back_audio=audio(ans), tags=["infinitive" if "infinitive" in prompt else "principal-parts"])


def build_vocab_deck(key, entries):
    for head, eng, pos, src in entries:
        a = audio(head)
        add(key, f"{key}-{head}-ge",
            f"<div class='answer'>{g(head)}</div><div class='ask'>Meaning?</div>",
            f"<div class='answer small'>{html.escape(eng)}</div><div class='meta'>{html.escape(pos)} · {src}</div>",
            front_audio=a, tags=["greek-to-english"])
        add(key, f"{key}-{head}-eg",
            f"<div class='prompt'>{html.escape(eng)}</div><div class='ask'>Greek? ({html.escape(pos)})</div>",
            f"<div class='answer'>{g(head)}</div><div class='meta'>{src}</div>",
            back_audio=a, tags=["english-to-greek"])


def build_alphabet_deck(key):
    for cap, low, name, tr, sound in ALPHABET:
        add(key, f"{key}-{name}",
            f"<div class='answer'>{g(cap + ' ' + low)}</div><div class='ask'>Name and sound?</div>",
            f"<div class='answer small'>{g(name)} · <b>{tr}</b></div><div class='meta'>{sound}</div>",
            back_audio=audio(name), tags=["letter"])
        add(key, f"{key}-{name}-rev",
            f"<div class='prompt'>Write the letter: <b>{tr}</b> — {sound}</div>",
            f"<div class='answer'>{g(cap + ' ' + low)}</div><div class='meta'>{g(name)}</div>",
            back_audio=audio(name), tags=["letter-reverse"])
    for sym, sound in DIPHTHONGS:
        a = audio(sym) if len(speakable(sym)) <= 3 else None
        add(key, f"{key}-{sym}", f"<div class='answer'>{g(sym)}</div><div class='ask'>Pronunciation?</div>",
            f"<div class='answer small'>{html.escape(sound)}</div>", back_audio=a, tags=["diphthong-mark"])


# ---------------------------------------------------------------------------
week = {w["id"]: w for w in WEEKS}

add_deck("w1-alphabet", "w1", "memorize", "Alphabet & pronunciation",
         "24 letters with names and sounds, diphthongs, breathings, accents")
build_alphabet_deck("w1-alphabet")

add_deck("w2-paradigms", "w2", "memorize", "Second declension: ὁδός, λόγος, ἄνθρωπος, ἔργον, δῶρον",
         "Mastronarde Unit 3 ¶4(a)–(b)")
build_noun_deck("w2-paradigms", PARADIGMS["w2"])
add_deck("w2-vocab", "w2", "vocab", "Vocabulary: Mastronarde Unit 3 + Mollin & Williamson Lesson 2",
         "Mastronarde Unit 3 pp. 30–31; Mollin & Williamson Lesson 2 pp. 12–13")
build_vocab_deck("w2-vocab", VOCAB["w2"])

add_deck("w3-article", "w3", "memorize", "The definite article ὁ, ἡ, τό", "Mastronarde Unit 4 ¶6")
build_article_deck("w3-article", PARADIGMS["w3"][0])

add_deck("w4-paradigms", "w4", "memorize", "First declension: 10 model nouns",
         "Mastronarde Unit 4 §2(a)–(b), Unit 6 §§1–2")
build_noun_deck("w4-paradigms", PARADIGMS["w4"])
add_deck("w4-vocab", "w4", "vocab", "Vocabulary: Hansen & Quinn Unit 1", "Hansen & Quinn p. 31")
build_vocab_deck("w4-vocab", VOCAB["w4"])

add_deck("w5-paideuo", "w5", "memorize", "παιδεύω: present, imperfect, future, aorist indicative active",
         "H&Q Unit 2 §§20–23, plus infinitives (§26) and principal parts")
build_verb_deck("w5-paideuo", PARADIGMS["w5"], EXTRAS["w5"])
add_deck("w5-vocab", "w5", "vocab", "Vocabulary: Hansen & Quinn Unit 2", "Hansen & Quinn p. 53")
build_vocab_deck("w5-vocab", VOCAB["w5"])

add_deck("w7-paideuo", "w7", "memorize", "παιδεύω: perfect, pluperfect; subjunctive and optative active",
         "H&Q Unit 3 §§28–34, plus the perfect infinitive (§30)")
build_verb_deck("w7-paideuo", PARADIGMS["w7"], EXTRAS["w7"])
add_deck("w7-vocab", "w7", "vocab", "Vocabulary: Hansen & Quinn Unit 3", "Hansen & Quinn pp. 71–73")
build_vocab_deck("w7-vocab", VOCAB["w7"])

W10_NOUNS = [p for p in PARADIGMS["w10"] if p["kind"] == "noun"]
W10_ADJS = [p for p in PARADIGMS["w10"] if p["kind"] == "adjective"]
add_deck("w10-paradigms", "w10", "memorize", "First declension concluded; adjectives ἀγαθός, ἄξιος, ἄδικος",
         "Hansen & Quinn §§37–38")
build_noun_deck("w10-paradigms", W10_NOUNS)
build_adjective_deck("w10-paradigms", W10_ADJS)
add_deck("w10-vocab", "w10", "vocab", "Vocabulary: Hansen & Quinn Unit 4", "Hansen & Quinn pp. 99–103")
build_vocab_deck("w10-vocab", VOCAB["w10"])

add_deck("w12-passive", "w12", "memorize", "παιδεύω: the passive of every tense and mood so far",
         "H&Q Unit 5 §43.1–13, plus the passive infinitives")
build_verb_deck("w12-passive", PARADIGMS["w12"], EXTRAS["w12"])
add_deck("w12-vocab", "w12", "vocab", "Vocabulary: Hansen & Quinn Unit 5", "Hansen & Quinn pp. 129–132")
build_vocab_deck("w12-vocab", VOCAB["w12"])


# ---------------------------------------------------------------------------
# Review sheets: the week's tables (forms split stem | ending) and vocab lists
# ---------------------------------------------------------------------------
def clusters(s):
    out = []
    for ch in unicodedata.normalize("NFD", s):
        if out and unicodedata.combining(ch):
            out[-1] += ch
        else:
            out.append(ch)
    return out


def split_form(form, ending):
    """(stem, ending) with the ending matched on bare letters, so accents and breathings may differ."""
    fc, ec = clusters(form), clusters(ending.lstrip("-"))
    bare = lambda cs: [c[0].lower() for c in cs]
    n = len(ec)
    if n and bare(fc[-n:]) == bare(ec):
        return nfc("".join(fc[:-n])), nfc("".join(fc[-n:]))
    return nfc(form), ""


def form_cell(form, ending=""):
    if form == "—":   # no simple form (e.g. a compound 3rd plural)
        return {"stem": "—", "end": "", "audio": None}
    if " / " in form:   # alternative forms, e.g. παιδεύσαις / παιδεύσειας
        ends = ending.split(" / ") if ending else [""] * len(form.split(" / "))
        return {"alts": [form_cell(f, e) for f, e in zip(form.split(" / "), ends)], "audio": audio(form)}
    stem, end = split_form(form, ending) if ending else (nfc(form), "")
    return {"stem": stem, "end": end, "audio": audio(form)}


def bare_text(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c))


def mark_stem(c, prefix, sign):
    """Pull the augment/reduplication prefix and the tense sign out of the stem so the sheet can colour them.
    Matched on bare letters, so an accent inside the sign (παιδευθήσ-) still matches θησ."""
    for cell in c.get("alts", [c]):
        if "stem" not in cell:
            continue
        cl = clusters(cell["stem"])
        if prefix and bare_text(cell["stem"]).startswith(bare_text(prefix)):
            n = len(bare_text(prefix))
            cell["aug"], cl = nfc("".join(cl[:n])), cl[n:]
        if sign and bare_text("".join(cl)).endswith(bare_text(sign)) and len(cl) > len(bare_text(sign)):
            n = len(bare_text(sign))
            cell["sign"], cl = nfc("".join(cl[-n:])), cl[:-n]
        cell["stem"] = nfc("".join(cl))
    return c


def noun_review(nouns):
    groups = {}   # one table per ending set, so the endings column fits every word in it
    for p in nouns:
        groups.setdefault((p["group"], tuple(p["endings"])), []).append(p)
    out = []
    for (group, ends), ps in groups.items():
        # tell same-named tables apart by the first case where their endings differ
        others = [e for g, e in groups if g == group and e != ends]
        diff = next((i for i in range(len(ends)) if any(o[i] != ends[i] for o in others)), None)
        title = group if diff is None else f"{group} ({ps[0]['slots'][diff]} {ends[diff]})"
        out.append({"type": "noun", "title": title, "source": ps[0]["source"],
                    "slots": ps[0]["slots"], "endings": ps[0]["endings"],
                    "words": [{"lemma": p["lemma"], "gloss": p["gloss"], "gender": p["gender"],
                               "recite": audio(", ".join(p["forms"]), slow=True),
                               "forms": [form_cell(f, e) for f, e in zip(p["forms"], p["endings"])]} for p in ps]})
    return out


def article_review(a):
    return [{"type": "article", "title": "The definite article " + a["lemma"], "source": a["source"],
             "slots": a["slots"], "genders": a["genders"],
             "recite": [audio(", ".join(r[i] for r in a["forms"]), slow=True) for i in range(len(a["genders"]))],
             "rows": [[form_cell(f) for f in r] for r in a["forms"]]}]


def adjective_review(adjs):
    return [{"type": "article", "title": f"{a['lemma']} “{a['gloss']}”", "source": f"{a['source']} · {a['group']}",
             "slots": a["slots"], "genders": a["genders"],
             "recite": [audio(", ".join(r[i] for r in a["forms"]), slow=True) for i in range(len(a["genders"]))],
             "rows": [[form_cell(f, e) for f, e in zip(r, er)] for r, er in zip(a["forms"], a["endings"])]} for a in adjs]


def verb_review(verbs, extras, title="indicative active", vid=None):
    groups = {}   # one table per group (e.g. indicative vs. subjunctive & optative)
    for v in verbs:
        groups.setdefault(v.get("group", title), []).append(v)
    tables = []
    for group, vs in groups.items():
        tenses = []
        for v in vs:
            # Week 5 tenses imply their marks; later tables name them explicitly
            prefix = v.get("prefix", "ἐ" if v["tense"] in ("imperfect", "aorist") else None)
            sign = v.get("sign", "σ" if v["tense"] in ("future", "aorist") else None)
            cells = [mark_stem(form_cell(f, e), prefix, sign) for f, e in zip(v["forms"], v["endings"])]
            tenses.append({"tense": v["tense"], "label": v["label"], "stem": v["stem"], "source": v["source"],
                           "recite": audio(", ".join(v["forms"]), slow=True), "forms": cells, "trans": v.get("trans")})
        tables.append({"type": "verb", "title": f"{vs[0]['lemma']}: {group}", "lemma": vs[0]["lemma"],
                       "slots": VERB_SLOTS, "tenses": tenses, "extras": []})
    tables[0]["extras"] = [{"label": p, "greek": a, "note": n, "audio": audio(a)} for p, a, n in extras]
    for i, t in enumerate(tables):
        if vid:
            t["vid"] = f"{vid}:{i}"
    return tables


def alphabet_review():
    return [{"type": "alphabet", "title": "Alphabet",
             "letters": [{"cap": c, "low": l, "name": n, "tr": t, "sound": snd, "audio": audio(n)}
                         for c, l, n, t, snd in ALPHABET],
             "marks": [{"sym": sym, "sound": snd} for sym, snd in DIPHTHONGS]}]


def vocab_review(entries, title):
    return {"type": "vocab", "title": title,
            "entries": [{"head": nfc(h), "eng": e, "pos": p, "src": src, "audio": audio(h)} for h, e, p, src in entries]}


REVIEW = {
    "w1": {"tables": alphabet_review(), "vocab": []},
    "w2": {"tables": noun_review(PARADIGMS["w2"]),
           "vocab": [vocab_review(VOCAB["w2"], "Mastronarde Unit 3 + Mollin & Williamson Lesson 2")]},
    "w3": {"tables": article_review(PARADIGMS["w3"][0]), "vocab": []},
    "w4": {"tables": noun_review(PARADIGMS["w4"]), "vocab": [vocab_review(VOCAB["w4"], "Hansen & Quinn Unit 1")]},
    "w5": {"tables": verb_review(PARADIGMS["w5"], EXTRAS["w5"], vid="w5"),
           "vocab": [vocab_review(VOCAB["w5"], "Hansen & Quinn Unit 2")]},
}
# Week 6 is review: everything from Weeks 2–5
REVIEW["w7"] = {"tables": verb_review(PARADIGMS["w7"], EXTRAS["w7"], vid="w7"),
                "vocab": [vocab_review(VOCAB["w7"], "Hansen & Quinn Unit 3")]}
REVIEW["w10"] = {"tables": noun_review(W10_NOUNS) + adjective_review(W10_ADJS),
                 "vocab": [vocab_review(VOCAB["w10"], "Hansen & Quinn Unit 4")]}
# Week 12's sheet is finished below, once the consonant-stem tables and principal parts can be generated
REVIEW["w6"] = {"tables": [t for w in ("w2", "w3", "w4", "w5") for t in REVIEW[w]["tables"]],
                "vocab": [v for w in ("w2", "w4", "w5") for v in REVIEW[w]["vocab"]]}


# ---------------------------------------------------------------------------
# All verb forms so far: synopsis, paradigms by principal part, and overlaps in formation
# ---------------------------------------------------------------------------
PP_OF = {"present": "I", "imperfect": "I", "future": "II", "aorist": "III", "perfect": "IV", "pluperfect": "IV"}
PP_OF_PASSIVE = {"present": "I", "imperfect": "I", "future": "VI", "aorist": "VI", "perfect": "V", "pluperfect": "V"}
PP_INFO = {"I": ("παιδεύω", "present stem παιδευ-"), "II": ("παιδεύσω", "future stem παιδευσ-"),
           "III": ("ἐπαίδευσα", "aorist stem παιδευσ- (augmented ἐπαιδευσ- in the indicative)"),
           "IV": ("πεπαίδευκα", "perfect active stem πεπαιδευκ-"),
           "V": ("πεπαίδευμαι", "perfect middle/passive stem πεπαιδευ-"),
           "VI": ("ἐπαιδεύθην", "aorist passive stem παιδευθ- (augmented ἐπαιδευθ- in the indicative)")}
PPS = ["I", "II", "III", "IV", "V", "VI"]
MOODS = ["indicative", "subjunctive", "optative", "infinitive"]
VOICES_ORDER = ["active", "passive"]
SECONDARY = {"imperfect", "aorist", "pluperfect"}
VERB_WEEKS = ("w5", "w7", "w12")
# how each infinitive splits, like the finite forms: ending; its augment/reduplication and tense sign come from the
# finite table named by (tense, mood)
INF_PARTS = {("present", "active"): ("-ειν", None), ("aorist", "active"): ("-αι", ("aorist", "subjunctive")),
             ("perfect", "active"): ("-έναι", ("perfect", "indicative")),
             ("present", "passive"): ("-εσθαι", None), ("aorist", "passive"): ("-ῆναι", ("aorist", "subjunctive")),
             ("perfect", "passive"): ("-σθαι", ("perfect", "indicative"))}


def pp_of(v):
    return (PP_OF_PASSIVE if v.get("voice") == "passive" else PP_OF)[v["t"]]


def all_verbs(paradigms, wids=VERB_WEEKS):
    """Every finite verb table so far, with tense, mood and voice split out."""
    out = []
    for wid in wids:
        for v in paradigms.get(wid, []):
            if v.get("kind") != "verb":
                continue
            tense, *mood = v["tense"].split()
            out.append(dict(v, t=tense, mood=mood[0] if mood else "indicative", voice=v.get("voice", "active")))
    return out


def all_infinitives(extras, verbs, wids=VERB_WEEKS):
    """Infinitives, marked like the finite forms of their tense (σ/ψ/ξ, reduplication + κ, θ)."""
    out = []
    for wid in wids:
        for label, form, note in extras.get(wid, []):
            if "infinitive" not in label:
                continue
            tense = label.split(":")[1].split()[0]
            voice = "passive" if "passive" in label else "active"
            end, model = INF_PARTS[(tense, voice)]
            if voice == "passive" and tense == "perfect" and not bare_text(form).endswith("σθαι"):
                end = "-θαι"   # consonant stem: γεγράφθαι
            v = next((v for v in verbs if model and (v["t"], v["mood"], v["voice"]) == (*model, voice)), {})
            prefix, sign = v.get("prefix"), v.get("sign", "σ" if (tense, voice) == ("aorist", "active") else None)
            out.append({"t": tense, "voice": voice, "form": form, "label": f"{tense} infinitive {voice}", "note": note,
                        "cell": mark_stem(form_cell(form, end), prefix, sign)})
    return out


def verb_cells(v):
    prefix = v.get("prefix", "ἐ" if v["tense"] in ("imperfect", "aorist") else None)
    sign = v.get("sign", "σ" if v["tense"] in ("future", "aorist") else None)
    return [mark_stem(form_cell(f, e), prefix, sign) for f, e in zip(v["forms"], v["endings"])]


def verbs_review(paradigms=PARADIGMS, extras=EXTRAS, pp_info=None, wids=VERB_WEEKS, vid="verbs"):
    verbs = all_verbs(paradigms, wids)
    infs = all_infinitives(extras, verbs, wids)
    pp_info = pp_info or PP_INFO
    voices = [x for x in VOICES_ORDER if any(v["voice"] == x for v in verbs)]
    # with one voice the labels drop it, as before the passive arrived
    lab = (lambda l: l) if len(voices) > 1 else (lambda l: l.replace(" active", ""))
    order = ["present", "imperfect", "future", "aorist", "perfect", "pluperfect"]
    units = "Units 2–5" if "passive" in voices else "Units 2–3"
    # 1. synopsis per voice: first singular of every tense x mood, infinitives in their own column
    tables = []
    for voice in voices:
        rows = []
        for t in order:
            cells = []
            for m in MOODS:
                if m == "infinitive":
                    inf = next((i for i in infs if i["t"] == t and i["voice"] == voice), None)
                    cells.append(inf["cell"] if inf else {"none": "indicative only" if t in ("imperfect", "pluperfect") else "later"})
                    continue
                v = next((v for v in verbs if v["t"] == t and v["mood"] == m and v["voice"] == voice), None)
                if v:
                    cells.append(verb_cells(v)[0])
                elif t in ("imperfect", "pluperfect"):
                    cells.append({"none": "indicative only"})
                elif t == "future" and m == "subjunctive":
                    cells.append({"none": "does not exist"})
                elif t == "perfect":
                    cells.append({"none": "rare (H&Q appendix)"})
                else:
                    cells.append({"none": "later"})
            if any("none" not in c for c in cells):
                pp = (PP_OF_PASSIVE if voice == "passive" else PP_OF)[t]
                rows.append({"tense": t, "pp": pp, "seq": "secondary" if t in SECONDARY else "primary", "cells": cells})
        title = "Synopsis: first person singular (infinitive in the last column)"
        tables.append({"type": "synopsis", "title": title if len(voices) == 1 else f"Synopsis, {voice}: first person singular "
                       "(infinitive in the last column)",
                       "source": f"Hansen & Quinn, {units}; cf. the synopses on pp. 78 and 82", "moods": MOODS, "rows": rows})

    # 2. full paradigms grouped by principal part
    for pp in PPS:
        vs = sorted((v for v in verbs if pp_of(v) == pp),
                    key=lambda v: (VOICES_ORDER.index(v["voice"]), MOODS.index(v["mood"]), order.index(v["t"])))
        if not vs:
            continue
        head, stem = pp_info[pp]
        tenses = [{"tense": lab(v["label"]), "label": v["label"], "stem": v["stem"], "source": v["source"],
                   "recite": audio(", ".join(v["forms"]), slow=True), "forms": verb_cells(v), "trans": v.get("trans")}
                  for v in vs]
        extras_ = [{"label": lab(i["label"]), "greek": i["form"], "note": i["note"], "audio": audio(i["form"])}
                   for i in infs if pp_of(i) == pp]
        tables.append({"type": "verb", "title": f"Principal Part {pp}: {head} · {stem}", "lemma": vs[0]["lemma"],
                       "slots": VERB_SLOTS, "tenses": tenses, "extras": extras_})

    # 3. overlaps, computed from the paradigms
    parses = {}   # exact form -> its parses
    for v in verbs:
        for slot, f in zip(VERB_SLOTS, v["forms"]):
            for alt in f.split(" / "):
                if alt != "—":
                    parses.setdefault(nfc(alt), []).append(f"{slot} {lab(v['label'])}")
    for i in infs:
        parses.setdefault(nfc(i["form"]), []).append(lab(i["label"]))
    same = [{"form": f, "audio": audio(f), "parses": ps} for f, ps in parses.items() if len(ps) > 1]
    by_letters = {}
    for f in parses:
        by_letters.setdefault(bare_text(f), []).append(f)
    accent = [{"forms": [{"form": f, "audio": audio(f), "parses": parses[f]} for f in fs]}
              for fs in by_letters.values() if len(fs) > 1]
    norm = lambda ends: tuple(bare_text(e).lstrip("-") for e in ends)
    groups = {}
    for v in verbs:
        groups.setdefault(norm(v["endings"]), []).append(v)
    shared = [{"endings": vs[0]["endings"], "tenses": [lab(v["label"]) for v in vs]}
              for vs in groups.values() if len(vs) > 1]
    keys = list(groups)
    for a in range(len(keys)):
        for b in range(a + 1, len(keys)):
            diff = [i for i in range(len(VERB_SLOTS)) if keys[a][i] != keys[b][i]]
            if len(diff) == 1:
                i = diff[0]
                va, vb = groups[keys[a]][0], groups[keys[b]][0]
                shared.append({"endings": va["endings"], "tenses": [lab(va["label"]), lab(vb["label"])],
                               "except": f"{VERB_SLOTS[i]}: {va['endings'][i]} vs. {vb['endings'][i]}"})
    marks = []
    for v in sorted(verbs, key=lambda v: (VOICES_ORDER.index(v["voice"]), MOODS.index(v["mood"]), order.index(v["t"]))):
        c = verb_cells(v)[0]
        marks.append((lab(v["label"]), c.get("alts", [c])[0]))
    for i in infs:
        marks.append((lab(i["label"]), i["cell"].get("alts", [i["cell"]])[0]))
    cols = [("augment ἐ-", lambda c: c.get("aug", "").startswith("ἐ")),
            ("reduplication", lambda c: len(c.get("aug", "")) > (1 if c.get("aug", "").startswith("ἐ") else 0)),
            ("tense sign σ", lambda c: "σ" in c.get("sign", "")),
            ("tense sign κ", lambda c: c.get("sign") == "κ"),
            ("aorist passive θ", lambda c: "θ" in c.get("sign", ""))]
    cols = [(n, f) for n, f in cols if any(f(c) for _, c in marks)]
    matrix = {"cols": [n for n, _ in cols], "rows": [{"label": l, "marks": [f(c) for _, f in cols]} for l, c in marks]}
    notes = VERB_NOTES if "passive" in voices else [n for n in VERB_NOTES if "passive" not in n.lower()]
    tables.append({"type": "overlaps", "title": "Overlaps in formation", "same": same, "accent": accent,
                   "shared": shared, "matrix": matrix, "notes": notes})
    for i, t in enumerate(tables):
        t["vid"] = f"{vid}:{i}"
    return {"tables": tables, "vocab": [], "label": "All weeks", "topic": "All verb forms so far"}


REVIEW["verbs"] = verbs_review()


def principal_parts_table(wids):
    """Every vocab verb listed with its six principal parts (the entries that spell them out)."""
    rows = []
    for wid in wids:
        for head, eng, pos, src in VOCAB.get(wid, []):
            parts = [p.strip() for p in head.split(",")]
            if pos.startswith("verb") and len(parts) == 6:
                rows.append({"parts": parts, "eng": eng, "src": src, "audio": audio(head)})
    return {"type": "pparts", "title": "Principal parts of every verb in the vocabulary",
            "source": "I present · II future · III aorist · IV perfect active · V perfect middle/passive · VI aorist passive",
            "rows": rows}


def accent_review():
    ex = lambda g: {"g": g, "audio": audio(g)}
    tables = [{"type": "patterns", "title": "Possibilities of accent", "source": "Hansen & Quinn §10 · a = antepenult, "
               "p = penult, u = ultima; ˘ short, ¯ long",
               "rows": [{"scheme": sch, "rule": r, "ex": ex(g)} for sch, r, g in ACCENT_PATTERNS]}]
    for sec in ACCENT_RULES:
        tables.append({"type": "rules", "title": sec["title"], "source": sec["source"],
                       "items": [{"text": t, "ex": [ex(g) for g in gs]} for t, gs in sec["items"]]})
    return tables


REVIEW["accents"] = {"tables": accent_review(), "vocab": [], "label": "All weeks", "topic": "Accent rules"}
REVIEW["w1"]["tables"] = REVIEW["w1"]["tables"] + [{"type": "heading", "title": "Accent rules"}] + REVIEW["accents"]["tables"]


# Week 8: no new material. Comprehensive review of Units 1–3: all verb forms first, then the verbs' principal
# parts, the noun and article tables, and the Hansen & Quinn vocabulary for Units 1–3.
REVIEW["w8"] = {
    "tables": [{"type": "heading", "title": "Verbs: every form of παιδεύω so far", "vid": "w8:head"}]
              + verbs_review(wids=("w5", "w7"), vid="w8v")["tables"]
              + [principal_parts_table(("w5", "w7")),
                 {"type": "heading", "title": "Nouns and the article"}]
              + REVIEW["w2"]["tables"] + REVIEW["w3"]["tables"] + REVIEW["w4"]["tables"]
              + [{"type": "heading", "title": "Accent rules"}] + REVIEW["accents"]["tables"],
    "vocab": [v for w in ("w4", "w5", "w7") for v in REVIEW[w]["vocab"]],
}


# ---------------------------------------------------------------------------
# Other vocabulary verbs: the same tables, generated from principal parts (conjugate.py checks itself against
# παιδεύω's textbook forms). The app swaps a table for its variant by "vid".
# ---------------------------------------------------------------------------
def vocab_verbs():
    out = []
    for wid in ("w5", "w7"):
        for head, eng, pos, src in VOCAB.get(wid, []):
            parts = [nfc(p.strip()) for p in head.split(",")]
            if pos.startswith("verb") and len(parts) == 6:
                out.append((parts, eng, src))
    return out


def infinitive_templates(wid):
    return [(label.split(":")[1].split()[0], "passive" if "passive" in label else "active", form, note)
            for label, form, note in EXTRAS.get(wid, []) if "infinitive" in label]


def english_of(lemma):
    return dict(zip(("base", "s3", "past", "pp", "ing"), VERB_ENGLISH[lemma]))


# the generator must reproduce παιδεύω exactly before it is trusted with any other verb
_tpl = [v for w in VERB_WEEKS for v in PARADIGMS[w]]
_itpl = [i for w in VERB_WEEKS for i in infinitive_templates(w)]
_check, _icheck = conjugate.conjugate(["παιδεύω", "παιδεύσω", "ἐπαίδευσα", "πεπαίδευκα", "πεπαίδευμαι", "ἐπαιδεύθην"],
                                      _tpl, _itpl, english_of("παιδεύω"))
assert [f for v in _check for f in v["forms"]] == [nfc(f) for v in _tpl for f in v["forms"]], "conjugate.py drifted"
assert [f for _, _, f, _ in _icheck] == [nfc(f) for _, _, f, _ in _itpl], "conjugate.py drifted (infinitives)"
VOCAB_PARTS = {nfc(h.split(",")[0]): [nfc(p.strip()) for p in h.split(",")]
               for w in VOCAB for h, _, pos, _ in VOCAB[w] if pos.startswith("verb") and len(h.split(",")) == 6}
for _lemma, (_perf, _plup, _inf) in CONSONANT_PERFECTS.items():   # and H&Q's consonant-stem perfects (§43.14)
    assert conjugate.perfect_passive(VOCAB_PARTS[_lemma])[:3] == ([nfc(f) for f in _perf], [nfc(f) for f in _plup], nfc(_inf)), _lemma


def consonant_review():
    """H&Q §43.14 as two tables (perfect, pluperfect), one column per consonant type."""
    kinds = {"γράφω": "labial: -μμαι", "πέμπω": "labial after μ: -μμαι", "φυλάττω": "palatal: -γμαι",
             "κελεύω": "dental / σ: -σμαι"}
    tables = []
    for tense, idx, ends in (("perfect", 0, ("μαι", "σαι", "ται", "μεθα", "σθε", "νται")),
                             ("pluperfect", 1, ("μην", "σο", "το", "μεθα", "σθε", "ντο"))):
        cols, extras = [], []
        for lemma, kind in kinds.items():
            parts = VOCAB_PARTS[lemma]
            perf, plup, inf, shown = conjugate.perfect_passive(parts)
            forms = perf if idx == 0 else plup
            stem = shown if idx == 0 else "ἐ" + shown
            endings = conjugate.consonant_endings(forms, stem, [f"-{e}" for e in ends])
            redup = conjugate.strip_accents(parts[4])[:2]
            trans = conjugate.passive_trans(tense, english_of(lemma))
            trans[5] = "compound form (H&Q Appendix)"
            cols.append({"tense": f"{forms[0]} ({kind})", "label": f"{tense} indicative passive", "stem": stem + "-",
                         "source": "Hansen & Quinn, §43.14", "recite": audio(", ".join(forms), slow=True),
                         "forms": [mark_stem(form_cell(f, e), redup if idx == 0 else "ἐ" + redup, None)
                                   for f, e in zip(forms, endings)], "trans": trans})
            if idx == 0:
                extras.append({"label": f"{lemma}: perfect infinitive passive", "greek": inf, "audio": audio(inf),
                               "note": "σ of -σθαι drops and a labial or palatal turns aspirate, as in the 2nd plural; "
                                       "accented on the penult"})
        tables.append({"type": "verb", "title": f"Consonant stems: {tense} indicative passive", "lemma": "",
                       "slots": VERB_SLOTS, "tenses": cols, "extras": extras})
    return tables


# Week 12: the passive tables, H&Q's consonant-stem perfects, and every vocabulary verb's principal parts
# (Principal Parts V and VI now matter)
REVIEW["w12"] = {"tables": verb_review(PARADIGMS["w12"], EXTRAS["w12"], title="passive", vid="w12")
                 + [{"type": "heading", "title": "Perfect and pluperfect passive of consonant stems (read, pp. 122–124)"}]
                 + consonant_review()
                 + [{"type": "heading", "title": "Principal parts"}, principal_parts_table(("w5", "w7", "w10", "w12"))],
                 "vocab": [vocab_review(VOCAB["w12"], "Hansen & Quinn Unit 5")]}

VERB_VARIANTS, VERB_CHOICES = {}, [{"lemma": "παιδεύω", "gloss": "educate, teach", "src": "H&Q U2"}]
for parts, gloss, src in vocab_verbs():
    lemma = parts[0]
    if lemma == "παιδεύω" or lemma not in VERB_ENGLISH:
        continue
    english = english_of(lemma)
    par, ext = {}, {}
    for wid in VERB_WEEKS:
        tables, infs = conjugate.conjugate(parts, PARADIGMS[wid], infinitive_templates(wid), english)
        par[wid] = tables
        ext[wid] = [(f"{lemma}: {t} infinitive {voice}", f, n) for t, voice, f, n in infs]
    ext["w5"].append((f"{lemma}: the six principal parts", ", ".join(parts),
                      "I present · II future · III aorist · IV perfect act. · V perfect mid./pass. · VI aorist passive"))
    st = conjugate.stems(parts)
    pp_info = {"I": (parts[0], f"present stem {st['present']}-"), "II": (parts[1], f"future stem {st['future']}-"),
               "III": (parts[2], f"aorist stem {st['aorist']}- (augmented {st['aorist_aug']}- in the indicative)"),
               "IV": (parts[3], f"perfect active stem {st['perfect']}-"),
               "V": (parts[4], f"perfect middle/passive stem {conjugate.perfect_passive(parts)[3]}-"),
               "VI": (parts[5], f"aorist passive stem {st['aorist_pass']}- (augmented {st['aorist_pass_aug']}- in the indicative)")}
    tables = verb_review(par["w5"], ext["w5"], vid="w5") + verb_review(par["w7"], ext["w7"], vid="w7") \
        + verb_review(par["w12"], ext["w12"], title="passive", vid="w12") \
        + verbs_review(par, ext, pp_info)["tables"] + verbs_review(par, ext, pp_info, wids=("w5", "w7"), vid="w8v")["tables"]
    VERB_VARIANTS[lemma] = {t["vid"]: t for t in tables}
    VERB_VARIANTS[lemma]["w8:head"] = {"type": "heading", "title": f"Verbs: every form of {lemma} so far", "vid": "w8:head"}
    VERB_CHOICES.append({"lemma": lemma, "gloss": gloss, "src": src})

# Unit 5 verbs: only the Week 12 passive tables, and no audio
NO_AUDIO = True
for head, gloss, pos, src in VOCAB["w12"]:
    parts = [nfc(p.strip()) for p in head.split(",")]
    if not (pos.startswith("verb") and len(parts) == 6):
        continue
    lemma = parts[0]
    tables, infs = conjugate.conjugate(parts, PARADIGMS["w12"], infinitive_templates("w12"), english_of(lemma))
    ext = [(f"{lemma}: {t} infinitive {voice}", f, n) for t, voice, f, n in infs]
    VERB_VARIANTS[lemma] = {t["vid"]: t for t in verb_review(tables, ext, title="passive", vid="w12")}
    VERB_CHOICES.append({"lemma": lemma, "gloss": gloss, "src": src})
NO_AUDIO = False

# ---------------------------------------------------------------------------
# Anki packaging
# ---------------------------------------------------------------------------
CSS = """
.card { font-family: "Gentium Plus", "GFS Didot", "Noto Serif", "Palatino", serif; font-size: 22px;
        text-align: center; color: #1d1b16; background: #fbf8f1; padding: 12px; }
.nightMode.card, .night_mode .card { color: #ece6d8; background: #1f1d19; }
.gk { font-family: "Gentium Plus", "GFS Didot", "Noto Serif", "Palatino", serif; }
.prompt { font-size: 24px; margin-bottom: 8px; }
.ask { font-size: 16px; color: #8a6d3b; letter-spacing: .04em; text-transform: uppercase; }
.answer { font-size: 38px; margin: 10px 0; }
.answer.small { font-size: 24px; }
.meta { font-size: 15px; color: #777; margin-top: 6px; }
table.para { margin: 8px auto; border-collapse: collapse; font-size: 22px; }
table.para caption { font-size: 18px; padding-bottom: 6px; }
table.para th { font-weight: normal; font-style: italic; color: #8a6d3b; text-align: right; padding: 2px 14px 2px 0; font-size: 16px; }
table.para td { padding: 2px 10px; text-align: left; }
table.para td.end { color: #888; }
"""

MODEL = genanki.Model(
    1607392319, "Ancient Greek card",
    fields=[{"name": "Key"}, {"name": "Front"}, {"name": "Back"}, {"name": "FrontAudio"}, {"name": "BackAudio"}],
    templates=[{
        "name": "Card",
        "qfmt": "{{Front}}<div class='audio'>{{FrontAudio}}</div>",
        "afmt": "{{Front}}<div class='audio'>{{FrontAudio}}</div><hr id=answer>{{Back}}<div class='audio'>{{BackAudio}}</div>",
    }],
    css=CSS, sort_field_index=0)


def stable_id(s):
    return int(hashlib.sha1(s.encode()).hexdigest()[:10], 16)


class Note(genanki.Note):
    @property
    def guid(self):
        return genanki.guid_for(self.fields[0])


def anki_file(key):
    return f"{ANKI_VOICE}_{key}.mp3"


def sound(key):
    return f"[sound:{anki_file(key)}]" if key else ""




render_audio()
all_decks, all_media = [], set()
for key, d in cards_by_deck.items():
    w = week[d["week"]]
    kind = "Memorize" if d["kind"] == "memorize" else "Vocab"
    name = f"Ancient Greek::Week {w['num']}::{kind} — {d['title']}"
    deck = genanki.Deck(stable_id(name), name, description=d["description"])
    media = set()
    for c in d["cards"]:
        deck.add_note(Note(model=MODEL, fields=[c["id"], c["front"], c["back"], sound(c["frontAudio"]), sound(c["backAudio"])],
                           tags=[t.replace(" ", "_").replace(".", "") for t in c["tags"]] + [f"week{w['num']}"]))
        media.update(anki_file(x) for x in (c["frontAudio"], c["backAudio"]) if x)
    fn = f"Greek_W{w['num']}_{kind}.apkg"
    genanki.Package(deck, media_files=[os.path.join(MEDIA, m) for m in sorted(media)]).write_to_file(os.path.join(ANKI, fn))
    d["apkg"] = fn
    d["ankiName"] = name
    all_decks.append(deck)
    all_media |= media
    print(f"{fn}: {len(d['cards'])} cards, {len(media)} audio")

genanki.Package(all_decks, media_files=[os.path.join(MEDIA, m) for m in sorted(all_media)]).write_to_file(
    os.path.join(ANKI, "Greek_All_Weeks.apkg"))

json.dump({"weeks": WEEKS, "decks": list(cards_by_deck.values()), "review": REVIEW, "voices": VOICES,
           "verbVariants": VERB_VARIANTS, "verbChoices": VERB_CHOICES},
          open(os.path.join(APP, "cards.json"), "w"), ensure_ascii=False, indent=1)
print("total cards", sum(len(d["cards"]) for d in cards_by_deck.values()), "audio files", len(all_media))
