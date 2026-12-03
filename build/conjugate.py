"""Conjugate a regular thematic (-ω) verb from its principal parts, using παιδεύω's paradigms as the template.

Finite forms take recessive accent; the aorist infinitive is accented on the penult (-σαι) and the perfect
infinitive on the penult (-έναι). Vowel length follows the spelling: η, ω, diphthongs, iota-subscript vowels
and α/ι/υ with a macron or circumflex are long. Final -αι/-οι count short except in the optative.
Only consonant-initial verbs are handled (syllabic augment ἐ-), which covers every verb so far.
Passive tables (H&Q Unit 5) come from Principal Parts I, V and VI, including the consonant-stem perfects (§43.14).
"""
import re
import unicodedata

ACUTE, GRAVE, CIRCUM, MACRON, BREVE, SMOOTH, ROUGH, SUBSCRIPT = (
    "́", "̀", "͂", "̄", "̆", "̓", "̔", "ͅ")
VOWELS = set("αεηιουω")
DIPHTHONGS = {"αι", "ει", "οι", "υι", "αυ", "ευ", "ηυ", "ου"}


def nfd(s):
    return unicodedata.normalize("NFD", s)


def nfc(s):
    return unicodedata.normalize("NFC", s)


def strip_accents(s):
    """Drop acute/grave/circumflex but keep breathings, macrons, breves, iota subscript."""
    return nfc("".join(c for c in nfd(s) if c not in (ACUTE, GRAVE, CIRCUM)))


def clusters(s):
    out = []
    for ch in nfd(s):
        if out and unicodedata.combining(ch):
            out[-1] += ch
        else:
            out.append(ch)
    return out


def syllables(word):
    """Vowel nuclei as (start, end, long) cluster indices, left to right."""
    cl = clusters(word)
    base = [c[0] for c in cl]
    nuclei, i = [], 0
    while i < len(cl):
        if base[i] in VOWELS:
            if i + 1 < len(cl) and base[i] + base[i + 1] in DIPHTHONGS and "̈" not in cl[i + 1]:
                nuclei.append([i, i + 1, True])
                i += 2
                continue
            marks = cl[i][1:]
            long_ = base[i] in "ηω" or SUBSCRIPT in marks or MACRON in marks or CIRCUM in marks
            nuclei.append([i, i, long_])
        i += 1
    return cl, nuclei


def place_accent(word, final_diphthong_long=False, fixed=None):
    """Accent a word. fixed = 'penult' forces the accent onto the penult (infinitives); else recessive."""
    cl, nuc = syllables(word)
    if not nuc:
        return word
    ult = nuc[-1]
    ult_long = ult[2]
    if ult[1] > ult[0] and "".join(c[0] for c in cl[ult[0]:ult[1] + 1]) in ("αι", "οι") \
            and ult[1] == len(cl) - 1 and not final_diphthong_long:
        ult_long = False   # final -αι / -οι count short (not in the optative)
    if fixed == "penult" or len(nuc) == 2 or (len(nuc) > 2 and ult_long):
        target = nuc[-2] if len(nuc) >= 2 else ult
    elif len(nuc) >= 3:
        target = nuc[-3]
    else:
        target = ult
    mark = ACUTE
    if len(nuc) >= 2 and target is nuc[-2] and target[2] and not ult_long:
        mark = CIRCUM   # long penult before a short ultima
    # the accent sits on the second vowel of a diphthong, on the vowel itself otherwise
    j = target[1]
    c = cl[j]
    # keep breathing before the accent mark, iota subscript after it
    head, rest = c[0], c[1:]
    breath = "".join(m for m in rest if m in (SMOOTH, ROUGH))
    others = "".join(m for m in rest if m not in (SMOOTH, ROUGH))
    length = "".join(m for m in others if m in (MACRON, BREVE))
    tail = "".join(m for m in others if m not in (MACRON, BREVE))
    if mark == CIRCUM:
        length = ""   # a circumflex already says the vowel is long
    cl[j] = head + length + breath + mark + tail
    return nfc("".join(cl))


def accent_form(form, optative=False, fixed=None):
    """Accent a form that may end in movable (ν)."""
    nu = form.endswith("(ν)")
    core = form[:-3] if nu else form
    out = place_accent(strip_accents(core), final_diphthong_long=optative, fixed=fixed)
    return out + ("(ν)" if nu else "")


def unaugment(stem, present=None):
    """Drop the augment; for a vowel-initial verb put back the present's short vowel (ἠρχθ- → ἀρχθ-)."""
    if present and clusters(present)[0][0] in VOWELS:
        return nfc(clusters(present)[0] + "".join(clusters(stem)[1:]))
    return nfc(nfd(stem)[2:]) if nfd(stem).startswith("ε" + SMOOTH) else stem


def stems(parts):
    """Tense stems from the principal parts (V and VI only when given)."""
    p1, p2, p3, p4 = (strip_accents(p) for p in parts[:4])
    present = p1[:-1]                      # -ω
    future = p2[:-1]                       # -ω
    aorist_aug = p3[:-1]                   # -α
    perfect = p4[:-1]                      # -α
    out = {"present": present, "future": future, "aorist": unaugment(aorist_aug), "aorist_aug": aorist_aug,
           "perfect": perfect}
    if len(parts) >= 6:
        out["perfect_pass"] = strip_accents(parts[4])[:-3]       # -μαι
        # Principal Part VI may list two aorist passives ("ἐβλάβην or ἐβλάφθην"): keep both, the first leads
        out["aorist_pass_augs"] = [strip_accents(x.strip())[:-2] for x in parts[5].split(" or ")]   # -ην
        out["aorist_passes"] = [unaugment(x, present) for x in out["aorist_pass_augs"]]
        out["aorist_pass_aug"], out["aorist_pass"] = out["aorist_pass_augs"][0], out["aorist_passes"][0]
    return out


# Perfect / pluperfect passive endings after a consonant stem (H&Q §43.14): what replaces the stem's last
# consonant + ending in each person; 3rd plural is a compound form, given as "—".
CONSONANT_ENDINGS = {
    "μμ": (["μμαι", "ψαι", "πται", "μμεθα", "φθε", "—"], ["μμην", "ψο", "πτο", "μμεθα", "φθε", "—"], "φθαι"),
    "γμ": (["γμαι", "ξαι", "κται", "γμεθα", "χθε", "—"], ["γμην", "ξο", "κτο", "γμεθα", "χθε", "—"], "χθαι"),
    "σμ": (["σμαι", "σαι", "σται", "σμεθα", "σθε", "—"], ["σμην", "σο", "στο", "σμεθα", "σθε", "—"], "σθαι"),
}


def perfect_passive(parts):
    """(perfect forms, pluperfect forms, perfect infinitive, stem shown), accented, from Principal Part V."""
    p5 = strip_accents(parts[4])
    present = strip_accents(parts[0])[:-1]
    kind = next((k for k in CONSONANT_ENDINGS if p5.endswith(k + "αι")), None)
    if kind is None:   # vowel stem: endings straight onto the stem
        base = p5[:-3]
        perf = [base + e for e in ("μαι", "σαι", "ται", "μεθα", "σθε", "νται")]
        plup = [augment(base) + e for e in ("μην", "σο", "το", "μεθα", "σθε", "ντο")]
        inf = base + "σθαι"
        shown = base
    else:
        base = p5[:-4]
        perf_e, plup_e, inf_e = CONSONANT_ENDINGS[kind]
        # a nasal before the labial (πέμπω: πεπεμπ-) shows up wherever the labial does: πέπεμψαι, πέπεμπται
        nasal = "μ" if kind == "μμ" and present.endswith("μπ") else ""
        def join(b, e):
            return "—" if e == "—" else b + (e if e.startswith(kind) else nasal + e)
        perf = [join(base, e) for e in perf_e]
        plup = [join(augment(base), e) for e in plup_e]
        inf = base + nasal + inf_e
        shown = base + nasal
    acc = lambda f: f if f == "—" else accent_form(f)
    return [acc(f) for f in perf], [acc(f) for f in plup], accent_form(inf, fixed="penult"), shown


LENGTHEN = {"α": "η", "ε": "η", "ο": "ω", "η": "η", "ω": "ω"}


def augment(stem):
    """Past indicative augment: ἐ- before a consonant; a vowel lengthens (ἀρχ- → ἠρχ-, H&Q Unit 5 notes)."""
    first = clusters(stem)[0]
    if first[0] not in VOWELS:
        return "ἐ" + stem
    if first[0] not in LENGTHEN:
        raise ValueError(f"no augment rule for {stem}")
    marks = "".join(m for m in first[1:] if m in (SMOOTH, ROUGH))
    return nfc(LENGTHEN[first[0]] + marks + "".join(clusters(stem)[1:]))


def initial(stem):
    """What the augment / reduplication adds in front: ἐ, or the lengthened vowel itself (ἠ)."""
    return "ἐ" if clusters(stem)[0][0] not in VOWELS else nfc(clusters(augment(stem))[0])


def conjugate(parts, template, template_infs, english):
    """Build verb tables shaped like `template` (παιδεύω's) for the verb with these principal parts."""
    st = stems(parts)
    lemma = nfc(parts[0])
    tense_sign = st["future"][-1] if st["future"][-1] in "σψξ" else None
    redup = st["perfect"][:2]
    perf_sign = "κ" if st["perfect"].endswith("κ") else None
    if "aorist_pass" in st:
        theta = "θ" if any(x.endswith("θ") for x in st["aorist_passes"]) else None   # ἐγράφην has no θ
        # reduplication; a vowel-initial verb lengthens its vowel instead (ἦργμαι)
        pp_redup = st["perfect_pass"][:2] if clusters(st["perfect_pass"])[0][0] not in VOWELS \
            else nfc(clusters(st["perfect_pass"])[0])
        perf_pass, plup_pass, perf_pass_inf, st["perfect_pass"] = perfect_passive(parts)
    out = []
    for v in template:
        tense, *mood = v["tense"].split()
        mood = mood[0] if mood else "indicative"
        if v.get("voice") == "passive":
            out.append(passive_table(v, tense, mood, st, lemma, english, theta, pp_redup, perf_pass, plup_pass))
            continue
        if tense == "present":
            stem, prefix, sign = st["present"], None, None
        elif tense == "imperfect":
            stem, prefix, sign = augment(st["present"]), "ἐ", None
        elif tense == "future":
            stem, prefix, sign = st["future"], None, tense_sign
        elif tense == "aorist":
            stem, prefix, sign = (st["aorist_aug"], "ἐ", tense_sign) if mood == "indicative" else (st["aorist"], None, tense_sign)
        elif tense == "perfect":
            stem, prefix, sign = st["perfect"], redup, perf_sign
        elif tense == "pluperfect":
            stem, prefix, sign = augment(st["perfect"]), "ἐ" + redup, perf_sign
        else:
            raise ValueError(tense)
        forms = []
        for end in v["endings"]:
            alts = [stem + e.strip().lstrip("-") for e in end.split(" / ")]
            forms.append(" / ".join(accent_form(f, optative=(mood == "optative")) for f in alts))
        new = dict(v, lemma=lemma, forms=forms, prefix=prefix, sign=sign,
                   stem=re.sub(r"^\S+", nfc(stem) + "-", v["stem"], count=1))
        if v.get("trans"):
            new["trans"] = english_trans(tense, english)
        out.append(new)
    infs = []
    for tense, voice, form, note in template_infs:
        if voice == "passive":
            if tense == "present":
                f = accent_form(st["present"] + "εσθαι")
                n = f"to be {english['pp']}, to be being {english['pp']} (progressive/repeated aspect)"
            elif tense == "aorist":
                f = " / ".join(accent_form(x + "ηναι", fixed="penult") for x in st["aorist_passes"])
                n = f"to be {english['pp']} (simple aspect); the syllable before -ναι is always accented"
            else:
                f = perf_pass_inf
                n = f"to have been {english['pp']} (completed aspect); always accented on the penult"
            infs.append((tense, voice, f, n))
            continue
        if tense == "present":
            f = accent_form(st["present"] + "ειν")
            n = f"to {english['base']}, to be {english['ing']} (progressive/repeated aspect)"
        elif tense == "aorist":
            f = accent_form(st["aorist"] + "αι", fixed="penult")
            n = f"to {english['base']} (simple aspect)"
        else:
            f = accent_form(st["perfect"] + "έναι", fixed="penult")
            n = f"to have {english['pp']} (completed aspect); always accented on the penult"
        infs.append((tense, voice, f, n))
    return out, infs


def passive_table(v, tense, mood, st, lemma, english, theta, pp_redup, perf_pass, plup_pass):
    sign = None
    stems_ = None
    if tense in ("perfect", "pluperfect"):
        forms = perf_pass if tense == "perfect" else plup_pass
        stem = st["perfect_pass"] if tense == "perfect" else augment(st["perfect_pass"])
        vowel_initial = nfd(pp_redup)[0] in VOWELS   # ἦργμαι: the lengthened vowel is both augment and reduplication
        prefix = pp_redup if tense == "perfect" or vowel_initial else "ἐ" + pp_redup
        # the stem shown is Principal Part V minus -μαι, before any consonant change
        endings = [f"-{e}" if f != "—" else "—" for f, e in zip(forms, ("μαι", "σαι", "ται", "μεθα", "σθε", "νται")
                                                                  if tense == "perfect" else ("μην", "σο", "το", "μεθα", "σθε", "ντο"))]
        endings = consonant_endings(forms, stem, endings)
    else:
        stems_ = None
        if tense in ("present", "imperfect"):
            stem, prefix = (st["present"], None) if tense == "present" else (augment(st["present"]), initial(st["present"]))
        elif tense == "future":   # from the first aorist passive only (βλαβήσομαι, H&Q Unit 5 notes)
            stem, prefix = st["aorist_pass"] + "ησ", None
            sign = ("θ" if st["aorist_pass"].endswith("θ") else "") + "ησ"
        elif tense == "aorist":
            stems_ = st["aorist_pass_augs"] if mood == "indicative" else st["aorist_passes"]
            stem, prefix = stems_[0], (initial(st["present"]) if mood == "indicative" else None)
            sign = theta
        else:
            raise ValueError(tense)
        forms, endings = [], []
        for end in v["endings"]:
            ends = [e.strip() for e in end.split(" / ")]
            alts = [s_ + e.lstrip("-") for s_ in (stems_ or [stem]) for e in ends]
            endings.append(" / ".join(ends * len(stems_ or [stem])))
            if v.get("accent") == "ending":   # the ending carries a fixed accent
                forms.append(" / ".join(nfc(a) for a in alts))
            else:
                forms.append(" / ".join(accent_form(a, optative=(mood == "optative")) for a in alts))
    shown = " / ".join(nfc(x) + "-" for x in stems_) if stems_ and len(stems_) > 1 else nfc(stem) + "-"
    new = dict(v, lemma=lemma, forms=forms, endings=endings, prefix=prefix, sign=sign,
               stem=re.sub(r"^\S+", shown, v["stem"], count=1))
    if v.get("trans"):
        new["trans"] = [t if f != "—" else "compound form (H&Q Appendix)" for t, f in zip(passive_trans(tense, english), forms)]
    return new


def consonant_endings(forms, stem, endings):
    """For consonant stems, show the changed consonant cluster with the ending (γέγρα|ψαι)."""
    bare = lambda x: "".join(c for c in nfd(x) if not unicodedata.combining(c))
    out = []
    for f, e in zip(forms, endings):
        if f == "—":
            out.append("—")
            continue
        b, sb = bare(f), bare(stem)
        k = 0   # length of the common prefix of form and stem, ignoring accents
        while k < min(len(b), len(sb)) and b[k] == sb[k]:
            k += 1
        out.append("-" + nfc(b[k:]) if b[k:] != e.lstrip("-") else e)
    return out


def passive_trans(tense, e):
    pp = e["pp"]
    persons = ["I", "you (sg.)", "he/she/it", "we", "you (pl.)", "they"]
    be_now = ["am", "are", "is", "are", "are", "are"]
    be_past = ["was", "were", "was", "were", "were", "were"]
    have = ["have", "have", "has", "have", "have", "have"]
    out = []
    for i, p in enumerate(persons):
        if tense == "present":
            out.append(f"{p} {be_now[i]} being {pp}, {be_now[i]} {pp}")
        elif tense == "imperfect":
            out.append(f"{p} {be_past[i]} being {pp}, used to be {pp}")
        elif tense == "future":
            out.append(f"{p} {'shall' if i in (0, 3) else 'will'} be {pp}")
        elif tense == "aorist":
            out.append(f"{p} {be_past[i]} {pp}")
        elif tense == "perfect":
            out.append(f"{p} {have[i]} been {pp}")
        elif tense == "pluperfect":
            out.append(f"{p} had been {pp}")
    return out


def english_trans(tense, e):
    b, s3, past, pp, ing = e["base"], e["s3"], e["past"], e["pp"], e["ing"]
    persons = ["I", "you (sg.)", "he/she/it", "we", "you (pl.)", "they"]
    be_now = ["am", "are", "is", "are", "are", "are"]
    be_past = ["was", "were", "was", "were", "were", "were"]
    have = ["have", "have", "has", "have", "have", "have"]
    out = []
    for i, p in enumerate(persons):
        if tense == "present":
            out.append(f"{p} {be_now[i]} {ing}, {s3 if i == 2 else b}" if i != 2 else f"{p} is {ing}, {s3}")
        elif tense == "imperfect":
            out.append(f"{p} {be_past[i]} {ing}, used to {b}")
        elif tense == "future":
            out.append(f"{p} {'shall' if i in (0, 3) else 'will'} {b}")
        elif tense == "aorist":
            out.append(f"{p} {past}")
        elif tense == "perfect":
            out.append(f"{p} {have[i]} {pp}")
        elif tense == "pluperfect":
            out.append(f"{p} had {pp}")
    return out
