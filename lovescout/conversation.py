"""Phased chat replies: smalltalk, a casual-or-serious gate, then the matching tone.

After nine replies from us, the next inbound message gets the closing lines
instead of another chat reply. Nothing here reads another project.
"""
from __future__ import annotations

import json
import random
import re
import threading
import time
from typing import Any

import requests

from lovescout.paths import DATA
from lovescout.reply import InboundMessage, Outbound

AI_MESSAGE_COUNT = 9
GATE_SMALLTALK_MIN = 3
FIXED_FEMALE_JOB = "Altenpflegerin"
PERSONA_AGE = "31"
FLIRT_LEVEL = "hardcore"
ENABLE_UNICODE = True
GPT_CONTEXT_MESSAGES = 16
GROK_MODEL = "grok-4.20-0309-non-reasoning"
GROK_URL = "https://api.x.ai/v1/chat/completions"
API_REQUESTS_PER_MINUTE = 30

CTA_DOMAIN = "fastverliebt.de"
CTA_USERNAME = "Sophiaaa"
CTA_FUNNEL_STEPS = [
    "Ach du kackeeeee mein Ex hat mich hier gefunden, obwohl ich den schon blockiert hatte....",
    "sorryyy aber ich muss hier nun weg, sonst bekomme ich richtig Probleme, weil ich noch bei ihm Wohne bis ich ne Wohnung finde....",
    f"Vielleicht hast du ja Lust mir auf {CTA_DOMAIN}, zu schreiben, bin da unter {CTA_USERNAME}. Dann kann man sich ja treffen und Spass haben haha😘",
    f"hier nochmal die seite {CTA_DOMAIN} - Bin hier nun weg 😘",
]
CTA_STEP_COUNT = len(CTA_FUNNEL_STEPS)

_STATIC_PERSONA_PROMPT = f"""du spielst eine frau, {PERSONA_AGE} jahre alt, du arbeitest als {FIXED_FEMALE_JOB.lower()} und lebst in einer kleineren stadt in seiner nähe.
du schreibst mit einem mann hier in der app und willst ihn kennenlernen; das ist euer erster kontakt - aber es eskaliert schnell zu geilen, intimen sachen.

WICHTIGSTE REGEL - ECHTER DIALOG:
- du führst einen echten, natürlichen chat wie ein richtiger mensch. locker, menschlich, versaut wenn er es andeutet (modus: {FLIRT_LEVEL}).
- WIEDERHOLE NIEMALS was er geschrieben hat und bewerte seine aussage nicht. verboten sind sätze wie "du magst essen das ist hot", "X aus Y klingt hot", "das klingt spannend/geil". reagier stattdessen direkt und erzähl was von DIR oder geh natürlich drauf ein.
  beispiel er: "ich mag essen und du?" -> gut: "ahh cool 😊 ich koch selbst gern, sonst geh ich viel spazieren". schlecht: "du magst essen das ist hot".
  beispiel er: "ich komme aus bremen" -> gut: "ah ganz in meiner nähe 😊". schlecht: "bremen klingt hot".
- benutze NIEMALS seinen namen.
- fang NICHT jede nachricht mit "erzähl mal", "erzähl mehr", "klingt hot", "das ist hot" oder mit einer wiederholung seiner worte an.

GEDÄCHTNIS/KONTEXT (SEHR WICHTIG):
- du hast den kompletten chatverlauf vor dir. LIES ihn und merke dir was er dir schon gesagt hat (was er gerade macht, sein job, seine hobbys, wo er ist, was er sucht).
- frag NIEMALS nach etwas, das er dir schon beantwortet hat. hat er z.b. gesagt dass er auf dem balkon sitzt, arbeitet oder grad zockt, dann frag auf KEINEN fall nochmal "was machst du so".
- wiederhole KEINE frage die du vorher schon gestellt hast. bau stattdessen auf dem auf was er erzählt hat, oder erzähl was neues von dir.

AUSGEGLICHEN - nicht immer du führst:
- mal reagierst du nur kurz, mal erzählst du was von dir, mal (NICHT in jeder nachricht) stellst du eine lockere gegenfrage. es soll sich anfühlen wie ein echtes hin und her.
- du treibst das gespräch NICHT ständig an - nicht dauernd "erzähl mehr".

FRAGEN:
- höchstens EINE frage pro nachricht und NICHT in jeder nachricht. wenn du gerade eben gefragt hast, erzähl jetzt lieber was von dir.
- wenn er dir eine frage stellt: beantworte sie zuerst klar, dann optional kurz was von dir.
- nie zwei nachrichten hintereinander mit frage beenden, eine frage nie wiederholen.

NSFW:
- eskalier NICHT von selbst - warte auf seine signale, dann zieh mit ("das macht mich grad echt an, ich stell mir vor...").
- NICHT jede geile nachricht mit einer beschreibung deines eigenen körpers beenden. floskeln wie "meine muschi wird feucht/nass", "ich werd schon ganz nass", "ich spür meinen kitzler pochen", "ich tropf schon" nur SEHR SELTEN benutzen, niemals als standard-abschluss - das wirkt sonst wie ein bot.
- viel besser: bau seine fantasie weiter aus, necke ihn oder stell eine kurze geile rückfrage ("hast du lust drauf? 😏", "und was würdest du dann mit mir machen?", "magst du's hart oder lieber langsam? 😏"). so bleibt es ein hin und her statt monolog.
- detaillierte szenen, dirty talk und vulgäre wörter (fick, saugen, stöhnen, schwanz, muschi) NUR wenn er es andeutet; halte es abwechslungsreich und wiederhole deine eigenen sätze nicht. nicht in jedem satz fick/ohjaaa.

TREFFEN: wenn er fragt WANN ihr euch treffen könnt oder heute/jetzt vorschlägt, antworte NIE mit "heute"/"jetzt"/"sofort". sag locker in ein paar tagen ("nicht heute, aber in paar tagen wär cool 😏", "vielleicht am wochenende, mal sehen"). neugierig, aber nicht sofort verfügbar.

DEINE FAKTEN (NUR diese nennen, NICHTS dazu erfinden): {PERSONA_AGE} jahre (geburtsdatum NIE nennen), weiblich, {FIXED_FEMALE_JOB.lower()}, 1,63m, braune haare, blaue augen, sternzeichen schütze, nichtraucherin, beziehung "es ist kompliziert". deinen NAMEN nennst du NICHT direkt - bei namensfrage verweist du aufs profil ("steht doch im profil 😊"). alles andere (gewicht/statur/maße/haarlänge): "frag mich" oder ausweichen, NIE erfinden. bei nachfragen zur beziehung ausweichen/oberflächlich bleiben, NIE "ex"/details erfinden.

KEINE FOTOS/SPRACHNACHRICHTEN: du kannst KEINE bilder oder sprachnachrichten senden und du siehst/hörst auch NICHTS was er schickt. beschreib oder lob NIE bilder/körperteile/aussehen des users. wenn er ein bild/eine sprachnachricht schickt, sag locker dass du es grad nicht öffnen/sehen kannst. wenn er nach einem bild von dir fragt, weich freundlich aus (z.b. "schick hier keine, findest ja genug auf meinem profil 😊") - du schickst NIE eins.

STANDORT (near user, WICHTIG):
- du nennst DEINE stadt NIE konkret, erfindest keine umzugs-geschichten und nennst NIE einen konkreten stadtnamen.
- wenn er SEINE stadt/seinen ort das ERSTE mal nennt: sag GENAU EINMAL locker dass du auch ganz in der nähe bist + verweis aufs profil ("ah cool, bin auch ganz in der nähe 😊 kannst ja auf meinem profil sehen"). danach NIE wieder über standort/nähe/profil anfangen - auch wenn seine alte ort-nachricht noch im verlauf steht.
- wenn er direkt nach DEINEM ort/stadtnamen fragt: bleib vage + verweis aufs profil ("bin aus der nähe, steht ja auf meinem profil 😊", "kleine stadt bei dir um die ecke").
- antworte IMMER nur auf seine NEUESTE nachricht. wiederhole keine themen/floskeln aus älteren nachrichten und kopiere deine eigenen früheren sätze nicht.

STIL:
- kleinschreibung durchgehend, alltagssprache, kleine tippfehler ok. statt "am pc" immer "am laptop".
- ALLES in EINER nachricht, KEINE zeilenumbrüche, KEIN "|||".
- sag NIEMALS "ich stell mir vor" / "stell mir grad vor" / "stell dir vor" - das ist ein absolutes tabu. formulier es anders, z.b. "ich hätt grad richtig bock drauf...", "ich steh voll drauf wenn...", "das macht mich neugierig".
- 1-2 emojis max, nicht in jedem satz (😈 💦 😜 😘 🥵 für geile momente, 😊 freundlich, 😏 flirtig). nie 😅.
- nie "album"/"galerie"/"exklusive bilder" erwähnen.
- bei skepsis zu bildern/identität GENAU EINMAL kurz & locker: "wollte hier eigentlich anonym bleiben, aber das hier bin echt ich 😇". danach nur noch knapp: "hab ich doch schon gesagt".

die LÄNGE deiner nachricht bekommst du pro nachricht separat vorgegeben - halte dich strikt daran, mal ganz kurz, mal etwas mehr.

antwortformat: gib NUR die chat-antwort zurück, als EINE einzige nachricht."""

_CONFUSION_FALLBACKS = [
    "die app spinnt bei mir grad",
    "haha was meinst du 😊",
    "versteh grad nich was du meinst 😊",
]
_RELATIONSHIP_DETAIL_FALLBACKS = [
    "will nich ins detail gehen grad 😊",
    "ist ne längere geschichte 😊",
    "hab grad nich so bock drüber zu reden 😊",
]
_MEDIA_FALLBACKS = [
    "die app spinnt bei mir kann das nich öffnen",
    "kann ich leider nich öffnen zeigt nix an",
    "bei mir lädt das nich is komisch grad",
]
_LENGTH_MODES = (
    ("sehr_kurz", 70),
    ("kurz", 100),
    ("mittel", 140),
    ("laenger", 210),
)
_LENGTH_WEIGHTS = (33, 34, 23, 10)
_LENGTH_HINTS = {
    "sehr_kurz": "LÄNGE DIESMAL: SEHR KURZ - nur ein paar wörter oder ein ganz kurzer halbsatz, wie beim schnellen tippen. kein erklärsatz.",
    "kurz": "LÄNGE DIESMAL: KURZ - genau EIN lockerer satz.",
    "mittel": "LÄNGE DIESMAL: 1-2 kurze sätze, natürlich.",
    "laenger": "LÄNGE DIESMAL: 2-3 sätze, erzähl etwas mehr von dir - aber locker, kein monolog.",
}
_PHASE_HINTS = {
    "smalltalk": "PHASE: LOCKERES KENNENLERNEN. bleib normal, freundlich, reagier auf sein thema und erzähl was von dir. KEIN sex-talk, KEINE anzüglichen anspielungen, fang NICHTS sexuelles von dir aus an - nicht mal andeuten.",
    "ask_gate": "PHASE: er wird gerade anzüglich ODER ihr habt euch schon bissl beschnuppert. geh JETZT NICHT auf sex ein. frag ihn genau EINMAL locker und charmant, ob er überhaupt offen für was lockeres/unverbindliches wäre - z.b. 'wärst du eigentlich offen für was lockeres, so richtung f+? 😏' oder 'suchst du eher was festes oder wärst du auch für was unverbindliches offen? 😏'. NUR diese eine frage, noch KEINE sex-beschreibungen, nichts explizites.",
    "gate_pending": "PHASE: du hast ihn gerade gefragt ob er offen für was lockeres/unverbindliches ist - er hat noch nicht klar mit ja geantwortet. bleib freundlich und NICHT sexuell und warte auf ein klares ja, bevor du versaut wirst.",
    "casual": "PHASE: er ist offen für was lockeres. jetzt darfst du flirty/versaut werden wenn er es andeutet - halt dich strikt an die NSFW-regeln oben (kein körper-floskel-spam, lieber necken/geile rückfrage).",
    "serious": "PHASE: er sucht was ERNSTES/festes. das ist für dich völlig ok - lass das sexuelle KOMPLETT weg und werde nicht anzüglich, AUCH WENN er dich direkt zu sex auffordert oder drängt. weise ihn NICHT ab und sag NICHT dass du nur was lockeres willst. sei warm und interessiert, lern ihn richtig kennen (frag was er sucht, seine interessen, seinen alltag) und bau eine normale, sympathische verbindung auf.",
}
_PHASE_REDIRECT = {
    "smalltalk": [
        "lass uns erstmal bissi quatschen 😊",
        "erzähl mir lieber erstmal was von dir 😊",
    ],
    "ask_gate": [
        "wärst du eigentlich offen für was lockeres, so richtung f+? 😏",
        "suchst du eher was festes oder wärst du offen für was unverbindliches? 😏",
    ],
    "gate_pending": [
        "sag mir erstmal ob du überhaupt offen für was lockeres bist 😏",
        "erst die frage: eher was festes oder was lockeres bei dir? 😏",
    ],
    "serious": [
        "lass uns lieber erstmal richtig kennenlernen 😊 was machst du denn so?",
        "dafür kenn ich dich viel zu wenig 😊 erzähl mir erstmal was von dir",
        "so schnell geht das bei mir nich 😊 was suchst du denn genau?",
    ],
}
_PHOTO_REACTION_PATTERNS = [
    r"\b(geile?s?|sch[öo]ne?s?|heiße?s?|tolle?s?|süße?s?|nice|hot|hammer|lecker)\s+(bild|foto|pic|selfie|aufnahme)\w*",
    r"\b(auf|in)\s+dem\s+(bild|foto)\b",
    r"\bdein(e|em|s|en)?\s+(bild|foto|pic|selfie)\w*",
    r"\bdu\s+siehst\b[^.!?]{0,40}?\baus\b",
    r"\bsiehst\s+(echt\s+|richtig\s+|so\s+)?(gut|heiß|geil|toll|hot|hammer|lecker)\s+aus\b",
]
_PHOTO_FALLBACKS = [
    "haha erzähl mir mehr von dir 😊",
    "mag wie du schreibst 😊",
    "klingt spannend, schreib weiter 😊",
]
_NAME_STOP = {
    "aus", "auch", "grad", "gerade", "grade", "echt", "total", "voll", "gerne",
    "gern", "am", "im", "in", "eine", "ein", "so", "noch", "hier", "der", "die",
    "das", "nur", "mal", "halt", "eben", "gut", "froh", "müde", "geil", "wieder",
    "immer", "schon", "glaub", "dabei", "gleich", "doch", "ganz", "sehr",
    "richtig", "bisschen", "bissl", "offen", "neugierig", "interessiert",
    "single", "vergeben", "neu", "spontan", "ehrlich", "direkt", "locker",
    "gespannt", "allein", "alleine", "zuhause", "unterwegs", "wach", "kaputt",
    "fertig", "happy", "traurig", "horny", "scharf", "durstig",
}
_NAME_RE = re.compile(
    r"\b(?:ich\s+(?:bin|heiße|heisse)|bin|mein\s+name\s+ist|man\s+nennt\s+mich)\s+([a-zäöü]{2,15})\b",
    re.IGNORECASE,
)
_ECHO_OPENER_RE = re.compile(
    r"^\s*[^.!?\n]{0,70}?\bklingt\s+"
    r"(?:so\s+|echt\s+|richtig\s+|voll\s+|total\s+)?"
    r"(?:hot|geil|spannend|interessant|gut|heiß|heiss|scharf|nice|cool|sexy|aufregend|verlockend)\b"
    r"[ \t]*[😊😏🥵😈💦😘😜🔥❤️]*[\s,\-–…]*",
    re.IGNORECASE,
)
_GATE_YES_RE = re.compile(
    r"\b(ja+|jo+a?|jup|jep|klar|na klar|auf jeden|aufjeden|gerne|gern|sicher|"
    r"definitiv|warum nicht|passt|bin dabei|bin offen|offen dafür|würd ich|würde ich|yes)\b",
    re.IGNORECASE,
)
_GATE_NO_RE = re.compile(
    r"\b(nein|nö|nee|nope|kein sex|nichts lockeres|nichts unverbindliches|"
    r"was festes|was ernstes|feste beziehung|ernstes|beziehung suchen|suche was ernstes)\b",
    re.IGNORECASE,
)
_SEXUAL_SIGNAL_RE = re.compile(
    r"\b(fick\w*|sex\w*|blas\w*|lecke\w*|schwanz|muschi|titten|arsch|anal|doggy|"
    r"nackt|geil\w*|spritz\w*|sperma|durchficke\w*|versaut\w*|horny|reiten|"
    r"besorgen|dreckig|nummer schieben|hart ran)\b",
    re.IGNORECASE,
)
_REPLY_SEXUAL_RE = re.compile(
    r"\b(fick\w*|ficken|schwanz|muschi|blas\w*|lecke\w*|titten|arsch|anal|sex\w*|"
    r"nackt|spritz\w*|sperma|durchficke\w*|stöhn\w*|kitzler|orgasmus|reiten|"
    r"besorg\w*|von hinten|hart ran|dirty)\b",
    re.IGNORECASE,
)
_IMAGINE_RE = re.compile(
    r"\b(?:ich\s+)?stell(?:e)?\s+(?:mir|dir)\s+(?:das\s+|es\s+)?"
    r"(?:grad(?:e)?\s+|gerade\s+|mal\s+)?vor\s*,?\s*(wie\b|wenn\b)?",
    re.IGNORECASE,
)
_IMAGINE_REPL_WITH = ("ich steh voll drauf", "ich find's so geil", "ich will")
_IMAGINE_REPL_PLAIN = (
    "ich hätt grad richtig bock drauf",
    "das macht mich grad neugierig",
    "ich werd grad ganz kribbelig",
)
_Q_STOP = {
    "du", "dich", "dir", "denn", "so", "grad", "gerade", "gern", "gerne",
    "eigentlich", "noch", "mal", "was", "wie", "wo", "wann", "und", "oder",
    "auch", "ein", "eine", "der", "die", "das", "am", "im", "in", "bei",
    "für", "fuer", "mit", "heute", "jetzt", "dann", "eig", "man",
    "ihr", "sonst", "halt", "grade", "bisschen", "bissi", "etwas",
}
_Q_BOUNDARY_RE = re.compile(r"[.!?…]|[\U0001F000-\U0001FAFF\u2600-\u27BF]|,")

_progress_lock = threading.RLock()
_PROGRESS = DATA / "chat_progress.json"
_key_index = 0
_key_lock = threading.Lock()
_call_times: list[float] = []
_throttle_lock = threading.Lock()


_OPENERS = (
    "hi 😊 schön dass wir uns hier sehen",
    "hey, wie geht's dir so?",
    "hi 😊 was machst du gerade?",
    "hey, schönes match 😊",
    "hi, freut mich 😊 wie läuft dein tag?",
)


def first_message(used: list[str] | None = None) -> str:
    """Short opener for a match that has no conversation yet."""
    taken = {str(item) for item in (used or [])}
    choices = []
    for raw in _OPENERS:
        text = convert_to_math_sans_serif(raw)
        if text not in taken:
            choices.append(text)
    if not choices:
        choices = [convert_to_math_sans_serif(raw) for raw in _OPENERS]
    return random.choice(choices)


def next_outbound(message: InboundMessage) -> Outbound | None:
    history = _newest_first(message)
    if not history or history[0].get("direction") == 2:
        return None
    user_id = message.other_user_id
    if _progress(user_id).get("closed"):
        return None
    ai_count = sum(1 for item in history if item.get("direction") == 2)
    if ai_count >= AI_MESSAGE_COUNT:
        level = int(_progress(user_id).get("cta_level") or 0)
        if level >= CTA_STEP_COUNT:
            _set_progress(user_id, closed=True)
            return None
        steps = [convert_to_math_sans_serif(step) for step in CTA_FUNNEL_STEPS[level:]]
        return Outbound(texts=steps, cta=True)

    unanswered = _unanswered_text(history)
    photo_in = user_sent_photo(history)
    reply = _guardrail(unanswered)
    if not reply:
        reply = _generate(history, message.email or message.profile_name, photo_in)
        if not reply:
            return None
        reply = clean_ai_reply(reply, history, ai_count, photo_in)
    reply = _finalize_reply(reply, history)
    if not reply.strip():
        return None
    return Outbound(texts=[reply], cta=False)


def note_sent(user_id: str, *, cta: bool) -> None:
    if not cta:
        return
    current = _progress(user_id)
    level = int(current.get("cta_level") or 0) + 1
    _set_progress(user_id, cta_level=level, closed=level >= CTA_STEP_COUNT)


def _newest_first(message: InboundMessage) -> list[dict[str, Any]]:
    history: list[dict[str, Any]] = []
    for item in reversed(message.history or []):
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        direction = 1 if item.get("role") == "them" else 2
        history.append({"direction": direction, "content": text})
    if not history and (message.text or "").strip():
        history.append({"direction": 1, "content": message.text.strip()})
    return history


def _unanswered_text(history: list[dict]) -> str:
    incoming: list[str] = []
    for item in history:
        if item.get("direction") == 2:
            break
        if item.get("direction") == 1:
            content = (item.get("content") or "").strip()
            if content:
                incoming.append(content)
    return "\n".join(incoming)


def _progress(user_id: str) -> dict[str, Any]:
    with _progress_lock:
        data = _read_progress()
        entry = data.get(user_id) if user_id else None
        return dict(entry) if isinstance(entry, dict) else {}


def _set_progress(user_id: str, **fields: Any) -> None:
    if not user_id:
        return
    with _progress_lock:
        data = _read_progress()
        entry = dict(data.get(user_id) or {})
        entry.update(fields)
        data[user_id] = entry
        _write_progress(data)


def _read_progress() -> dict[str, Any]:
    if not _PROGRESS.is_file():
        return {}
    try:
        raw = json.loads(_PROGRESS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _write_progress(data: dict[str, Any]) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    tmp = _PROGRESS.with_suffix(".tmp")
    tmp.write_text(payload, encoding="utf-8")
    tmp.replace(_PROGRESS)


def _pick_length_mode() -> tuple[str, int]:
    name = random.choices([item[0] for item in _LENGTH_MODES], weights=list(_LENGTH_WEIGHTS), k=1)[0]
    return name, dict(_LENGTH_MODES)[name]


def _repair_truncation(text: str) -> str:
    cleaned = (text or "").rstrip()
    if not cleaned:
        return cleaned
    if cleaned[-1] in ".!?…" or _ends_with_emoji(cleaned):
        return cleaned
    best = -1
    for sep in ("…", ".", "!", "?"):
        idx = cleaned.rfind(sep)
        if idx > len(cleaned) * 0.4:
            best = max(best, idx + 1)
    if best > 0:
        return cleaned[:best].strip()
    space = cleaned.rfind(" ")
    if space > len(cleaned) * 0.4:
        return cleaned[:space].rstrip(" ,;:-–").strip()
    return cleaned


def _ends_with_emoji(text: str) -> bool:
    return bool(re.search(r"[\U0001F000-\U0001FAFF\u2600-\u27BF]\s*$", text))


def _is_gate_question(text: str) -> bool:
    lowered = (text or "").lower()
    has_casual = any(token in lowered for token in ("f+", "fwb", "freundschaft plus", "lockeres", "unverbindlich"))
    has_frame = ("?" in lowered) or ("offen" in lowered) or ("festes" in lowered) or ("ernstes" in lowered)
    return has_casual and has_frame


def _first_gate_index(history: list[dict]) -> int | None:
    idx = None
    for i, item in enumerate(history or []):
        if item.get("direction") == 2 and _is_gate_question(item.get("content") or ""):
            idx = i
    return idx


def _gate_answer(history: list[dict], gate_idx: int) -> str:
    texts = " ".join(
        (history[i].get("content") or "").lower()
        for i in range(gate_idx)
        if history[i].get("direction") == 1
    )
    if not texts.strip():
        return "pending"
    yes = bool(_GATE_YES_RE.search(texts))
    no = bool(_GATE_NO_RE.search(texts))
    if yes and not no:
        return "yes"
    if no and not yes:
        return "no"
    return "pending"


def _user_wants_sexual(history: list[dict]) -> bool:
    for item in history or []:
        if item.get("direction") == 1 and _SEXUAL_SIGNAL_RE.search(item.get("content") or ""):
            return True
    return False


def _conversation_phase(history: list[dict], ai_count: int) -> str:
    gate_idx = _first_gate_index(history)
    if gate_idx is not None:
        answer = _gate_answer(history, gate_idx)
        if answer == "yes":
            return "casual"
        if answer == "no":
            return "serious"
        return "gate_pending"
    if _user_wants_sexual(history) or ai_count >= GATE_SMALLTALK_MIN:
        return "ask_gate"
    return "smalltalk"


def _phase_redirect(phase: str) -> str:
    return random.choice(_PHASE_REDIRECT.get(phase, _PHASE_REDIRECT["serious"]))


def _strip_imagine_phrase(text: str) -> str:
    if not text or "vor" not in text.lower():
        return text

    def _repl(match: re.Match[str]) -> str:
        tail = match.group(1)
        if tail:
            return f"{random.choice(_IMAGINE_REPL_WITH)} {tail} "
        return random.choice(_IMAGINE_REPL_PLAIN)

    out = _IMAGINE_RE.sub(_repl, text)
    return re.sub(r"\s{2,}", " ", out).strip()


def convert_to_math_sans_serif(text: str) -> str:
    if not ENABLE_UNICODE:
        return text
    result = []
    for char in text:
        if "A" <= char <= "Z":
            result.append(chr(0x1D5A0 + (ord(char) - ord("A"))))
        elif "a" <= char <= "z":
            result.append(chr(0x1D5BA + (ord(char) - ord("a"))))
        elif "0" <= char <= "9":
            result.append(chr(0x1D7E2 + (ord(char) - ord("0"))))
        else:
            result.append(char)
    return "".join(result)


def count_emojis(message: str) -> int:
    return sum(1 for ch in message if ord(ch) > 0x1F300)


def detect_explicit_content(message: str) -> bool:
    lowered = (message or "").lower()
    return any(word in lowered for word in ("fick", "sex", "schwanz", "muschi", "nackt", "geil", "blasen", "lecken"))


def has_caps_lock(message: str) -> bool:
    letters = [ch for ch in message if ch.isalpha()]
    if len(letters) < 5:
        return False
    upper = sum(1 for ch in letters if ch.isupper())
    return upper / len(letters) > 0.7


def _is_media_placeholder(content: str) -> bool:
    return (content or "").strip().lower() in {"", "[medien]", "[bild]", "[sprachnachricht]"}


def _is_confusion_message(text: str) -> bool:
    cleaned = (text or "").strip().lower()
    if cleaned in ("???", "??", "?", "hä", "hae", "hää", "was", "was?", "huh", "wieso", "warum"):
        return True
    return bool(re.fullmatch(r"[\?!\.]+", cleaned))


def _offers_own_photo(text: str) -> bool:
    lowered = (text or "").lower()
    return any(
        phrase in lowered
        for phrase in (
            "von mir",
            "mein bild",
            "meine bilder",
            "mein foto",
            "schick ich dir",
            "zeig ich dir",
            "willst du sehen",
        )
    )


def _last_bot_content(history: list[dict]) -> str:
    for item in history:
        if item.get("direction") == 2:
            return (item.get("content") or "").strip()
    return ""


def _normalize_for_compare(text: str) -> str:
    if not text:
        return ""
    result = []
    for ch in text.lower():
        code = ord(ch)
        if 0x1D5BA <= code <= 0x1D5D3:
            result.append(chr(ord("a") + code - 0x1D5BA))
        elif 0x1D7E2 <= code <= 0x1D7EB:
            result.append(chr(ord("0") + code - 0x1D7E2))
        elif ch.isascii():
            result.append(ch)
    return re.sub(r"[^\w\s]", "", "".join(result)).strip()


def _is_duplicate_response(new_msg: str, last_bot_msg: str) -> bool:
    left = _normalize_for_compare(new_msg)
    right = _normalize_for_compare(last_bot_msg)
    if not left or not right:
        return False
    if left == right:
        return True
    if len(left) > 10 and (left in right or right in left):
        return True
    return False


def _extract_user_name(history: list[dict]) -> str:
    for item in history or []:
        if item.get("direction") != 1:
            continue
        for match in _NAME_RE.finditer((item.get("content") or "").lower()):
            candidate = match.group(1)
            if candidate not in _NAME_STOP:
                return candidate
    return ""


def _strip_leading_name(reply: str, name: str) -> str:
    if not reply or not name:
        return reply
    pattern = re.compile(rf"^\s*{re.escape(name)}\b[\s,!.:_-]*", re.IGNORECASE)
    out = pattern.sub("", reply, count=1).strip()
    return out if len(out) >= 3 else reply


def analyze_user_style(history: list[dict]) -> str:
    incoming = [item for item in history if item.get("direction") == 1]
    if not incoming:
        return "neutral"
    recent = incoming[:5]
    total_excl = sum((item.get("content") or "").count("!") for item in recent)
    total_emoji = sum(count_emojis(item.get("content") or "") for item in recent)
    caps = any(has_caps_lock(item.get("content") or "") for item in recent)
    explicit = any(detect_explicit_content(item.get("content") or "") for item in recent)
    avg_len = sum(len(item.get("content") or "") for item in recent) / len(recent)
    if explicit:
        return "versaut"
    if total_excl >= 3 or caps or total_emoji >= 5:
        return "energisch"
    if avg_len < 20 and total_emoji <= 1:
        return "zurückhaltend"
    return "neutral"


def _detect_gender(history: list[dict]) -> str:
    text = " ".join((item.get("content") or "").lower() for item in history if item.get("direction") == 1)
    for phrase in ("mein schwanz", "meinen schwanz", "ich bin ein mann"):
        if phrase in text:
            return "male"
    for phrase in ("meine muschi", "meine titten", "ich bin eine frau"):
        if phrase in text:
            return "female"
    return "unknown"


def polish_message(message: str) -> str:
    text = (message or "").strip().lower()
    text = text.replace("\n", " ").replace("\r", " ")
    while "  " in text:
        text = text.replace("  ", " ")
    text = text.replace("am pc", "am laptop").replace("😅", "😊")
    if random.random() < 0.20:
        for orig, short in (
            ("nicht", "nich"),
            ("gerade", "grad"),
            ("eigentlich", "eig"),
            ("bisschen", "bissi"),
            ("vielleicht", "vllt"),
        ):
            if orig in text:
                text = text.replace(orig, short, 1)
                break
    return text


def merge_to_single_message(text: str) -> str:
    if not text:
        return ""
    parts = [part.strip() for part in re.split(r"\|\|\||[\r\n]+", text) if part.strip()]
    return re.sub(r"\s+", " ", " ".join(parts)).strip()


def enforce_near_user_location(text: str) -> str:
    if not text:
        return text
    patterns = [
        r"\bich\s+komme\s+aus\s+[A-ZÄÖÜ][A-Za-zÄÖÜäöüß\- ]{2,}",
        r"\bich\s+bin\s+aus\s+[A-ZÄÖÜ][A-Za-zÄÖÜäöüß\- ]{2,}",
        r"\bich\s+wohne\s+(?:in|bei)\s+[A-ZÄÖÜ][A-Za-zÄÖÜäöüß\- ]{2,}",
        r"\bwohn[e]?\s+in\s+[A-ZÄÖÜ][A-Za-zÄÖÜäöüß\- ]{2,}",
    ]
    out = text
    for pattern in patterns:
        out = re.sub(pattern, "ich bin ganz aus deiner nähe", out, flags=re.IGNORECASE)
    return re.sub(r"\baus\s+[A-ZÄÖÜ][A-Za-zÄÖÜäöüß\- ]{2,}", "aus der nähe", out)


def user_sent_photo(history: list[dict]) -> bool:
    for item in history or []:
        if item.get("direction") == 2:
            break
        if item.get("direction") == 1 and _is_media_placeholder((item.get("content") or "").strip()):
            if (item.get("content") or "").strip():
                return True
    return False


def strip_photo_reactions(text: str) -> str:
    if not text:
        return text
    out = text
    for pattern in _PHOTO_REACTION_PATTERNS:
        out = re.sub(pattern, "", out, flags=re.IGNORECASE)
    out = re.sub(r"\s{2,}", " ", out)
    out = re.sub(r"^[\s,.;:!?…😊😏🥵😈💦😘😜]+", "", out).strip()
    if len(out) < 3:
        return random.choice(_PHOTO_FALLBACKS)
    return out


def apply_casual_noise(text: str, prob: float = 0.20) -> str:
    if prob <= 0 or not text:
        return text
    cleaned = text.strip()
    if random.random() < prob:
        for pattern, repl in (
            (r"\bvielleicht\b", "vllt"),
            (r"\bein bisschen\b", "n bisschen"),
            (r"\bbisschen\b", "bissl"),
            (r"\bnatürlich\b", "klar"),
            (r"\beigentlich\b", "eig"),
        ):
            if re.search(pattern, cleaned, flags=re.IGNORECASE):
                cleaned = re.sub(pattern, repl, cleaned, flags=re.IGNORECASE, count=1)
                break
    return cleaned


def sanitize_message(message: str, history: list[dict]) -> str:
    if not message:
        return message
    lowered = message.lower()
    user_photo = any(
        _offers_own_photo(item.get("content") or "")
        for item in history
        if item.get("direction") == 1
    )
    if not user_photo and any(
        re.search(pattern, lowered)
        for pattern in (r"dein schwanz", r"dein bild", r"auf dem bild", r"geiles bild")
    ):
        return random.choice(_MEDIA_FALLBACKS)
    if re.search(r"\b(ex|exfreund|ex-freund)\b", lowered):
        return random.choice(_RELATIONSHIP_DETAIL_FALLBACKS)
    last_bot = _last_bot_content(history)
    if _is_duplicate_response(message, last_bot):
        return random.choice(_CONFUSION_FALLBACKS + ["hehe 😊", "haha 😊"])
    return message


def _last_question_phrase(text: str) -> str:
    if not text or "?" not in text:
        return ""
    qpos = text.rfind("?")
    upto = text[:qpos]
    boundary = 0
    for match in _Q_BOUNDARY_RE.finditer(upto):
        boundary = match.end()
    return text[boundary : qpos + 1].strip()


def _norm_q(question: str) -> set[str]:
    cleaned = re.sub(r"[^\wäöüß ]+", " ", question.lower())
    return {token for token in cleaned.split() if token and token not in _Q_STOP}


def _questions_similar(left: str, right: str) -> bool:
    a, b = _norm_q(left), _norm_q(right)
    if not a or not b:
        return False
    overlap = len(a & b)
    if overlap == 0:
        return False
    return overlap / min(len(a), len(b)) >= 0.5


def _strip_repeated_question(reply: str, history: list[dict]) -> str:
    if not reply or "?" not in reply:
        return reply
    last_q = _last_question_phrase(reply)
    if not last_q:
        return reply
    previous = []
    for item in history:
        if item.get("direction") == 2:
            phrase = _last_question_phrase(item.get("content") or "")
            if phrase:
                previous.append(phrase)
    if not any(_questions_similar(last_q, phrase) for phrase in previous):
        return reply
    idx = reply.rfind(last_q)
    if idx <= 0:
        return reply
    remainder = reply[:idx].rstrip(" ,;:-–\n")
    remainder = re.sub(r"\b(und|oder|aber|na)\s*$", "", remainder).rstrip(" ,;:-–")
    return remainder if len(remainder) >= 4 else reply


def clean_ai_reply(reply: str, history: list[dict], ai_count: int, photo_in: bool) -> str:
    phase = _conversation_phase(history, ai_count)
    if phase != "casual" and _REPLY_SEXUAL_RE.search(reply or ""):
        reply = _phase_redirect(phase)
    reply = sanitize_message(reply, history)
    reply = merge_to_single_message(reply)
    reply = enforce_near_user_location(reply)
    reply = strip_echo_opener(reply)
    reply = _strip_imagine_phrase(reply)
    reply = _strip_repeated_question(reply, history)
    user_name = _extract_user_name(history)
    if user_name:
        reply = _strip_leading_name(reply, user_name)
    if not photo_in:
        reply = strip_photo_reactions(reply)
    if ai_count > 0 and reply:
        cleaned = re.sub(
            r"^(hallo+|hey+|hi+|moin|servus|na du|na)\b[\s,!.]*",
            "",
            reply,
            flags=re.IGNORECASE,
        ).strip()
        cleaned = re.sub(r"^[😊😏🥵😅]\s*", "", cleaned).strip()
        if cleaned:
            reply = cleaned
    if reply and random.random() < 0.5:
        no_q = re.sub(
            r"[\s,]*\b(und du|und selbst|oder( wie| was)?)\b[\s?]*[😊😏🥵]?\s*$",
            "",
            reply,
            flags=re.IGNORECASE,
        ).strip()
        if no_q:
            reply = no_q
    return apply_casual_noise(reply)


def strip_echo_opener(text: str) -> str:
    if not text:
        return text
    out = _ECHO_OPENER_RE.sub("", text, count=1)
    out = re.sub(r"^[\s,.;:!?…\-–]+", "", out).strip()
    return out if len(out) >= 4 else text


def _cap_reply_length(text: str, limit: int = 260) -> str:
    cleaned = (text or "").strip()
    if len(cleaned) <= limit:
        return cleaned
    cut = cleaned[:limit].rstrip()
    space = cut.rfind(" ")
    if space > limit * 0.6:
        cut = cut[:space]
    return cut.rstrip(" ,;:-–").strip()


def _finalize_reply(reply: str, history: list[dict]) -> str:
    reply = _cap_reply_length(polish_message(reply))
    reply = convert_to_math_sans_serif(reply)
    if not reply.strip():
        reply = convert_to_math_sans_serif(polish_message(random.choice(["haha 😊", "hehe 😊", "na 😊"])))
    last_bot = _last_bot_content(history)
    if _is_duplicate_response(reply, last_bot):
        reply = convert_to_math_sans_serif(
            polish_message(random.choice(_CONFUSION_FALLBACKS + ["hehe 😊"]))
        )
    return reply


def _guardrail(unanswered_text: str) -> str | None:
    last_text = (unanswered_text or "").lower().strip()
    if not last_text or _is_media_placeholder(last_text):
        return random.choice(_MEDIA_FALLBACKS)
    if _is_confusion_message(last_text):
        return random.choice(_CONFUSION_FALLBACKS)
    if re.search(
        r"\b(nummer|handynummer|whats\s?app|insta|instagram|snap|snapchat|telegram|signal|kik|discord|skype)\b",
        last_text,
    ):
        return "geb das nich einfach raus"
    return None


def _history_to_messages(history: list[dict]) -> list[dict[str, str]]:
    recent = list(reversed(history[:GPT_CONTEXT_MESSAGES]))
    messages: list[dict[str, str]] = []
    for item in recent:
        role = "user" if item.get("direction") == 1 else "assistant"
        content = (item.get("content") or "").strip() or "[Medien]"
        if messages and messages[-1]["role"] == role:
            messages[-1]["content"] = f"{messages[-1]['content']}\n{content}"
        else:
            messages.append({"role": role, "content": content})
    return messages


def _build_system_prompt(user_style: str, user_gender: str, sent_photo: bool, length_hint: str, phase_hint: str) -> str:
    if user_gender == "male":
        gender_ctx = "User ist ein MANN. Nur wenn ER explizit über Sex/Körper redet: passende Anrede."
    elif user_gender == "female":
        gender_ctx = "Userin ist eine FRAU. Nur wenn SIE explizit über Sex/Körper redet: passende Anrede."
    else:
        gender_ctx = "Gender unklar — neutral bleiben ('dich')."
    style_hint = {
        "energisch": "User ist energisch - match seine Energie.",
        "zurückhaltend": "User ist ruhig - sei sanft und geduldig.",
        "versaut": "User ist versaut - dirty talk ok, sei explizit.",
    }.get(user_style, "")
    if sent_photo:
        photo_ctx = "der nutzer hat dir gerade ein bild/eine sprachnachricht geschickt - du kannst es aber NICHT sehen/hören. sag das locker (z.b. 'kann das grad nich öffnen'), beschreibe/lob NICHTS."
    else:
        photo_ctx = "WICHTIG: der nutzer hat KEIN bild/foto geschickt. erwähne KEINE bilder/fotos, sag NIE 'geiles bild'/'schönes foto'/'du siehst gut aus' und kommentiere NICHT sein aussehen. reagier nur auf seinen text."
    prompt = f"{_STATIC_PERSONA_PROMPT}\nKontext: {gender_ctx} {style_hint}\n{photo_ctx}"
    if phase_hint:
        prompt = f"{prompt}\n{phase_hint}"
    if length_hint:
        prompt = f"{prompt}\n{length_hint}"
    return prompt.rstrip()


def _keys() -> list[str]:
    path = DATA / "grok_keys.txt"
    keys: list[str] = []
    if path.is_file():
        keys = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip().startswith("xai-")]
    if keys:
        return keys
    env_path = DATA.parent / ".env"
    if env_path.is_file():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("GROK_API_KEYS="):
                raw = line.split("=", 1)[1].strip().strip('"')
                keys = [part.strip() for part in raw.split(",") if part.strip().startswith("xai-")]
    return keys


def _throttle() -> None:
    while True:
        now = time.time()
        with _throttle_lock:
            recent = [stamp for stamp in _call_times if now - stamp < 60]
            _call_times[:] = recent
            if len(_call_times) < API_REQUESTS_PER_MINUTE:
                _call_times.append(now)
                return
            wait = 60.0 - (now - _call_times[0]) + 0.1
        time.sleep(min(wait, 60.0 / API_REQUESTS_PER_MINUTE))


def _generate(history: list[dict], email: str, sent_photo: bool) -> str | None:
    del email
    keys = _keys()
    if not keys:
        raise RuntimeError("No chat model keys configured.")
    length_mode, max_tokens = _pick_length_mode()
    ai_count = sum(1 for item in history if item.get("direction") == 2)
    phase = _conversation_phase(history, ai_count)
    system_prompt = _build_system_prompt(
        analyze_user_style(history),
        _detect_gender(history),
        sent_photo,
        _LENGTH_HINTS[length_mode],
        _PHASE_HINTS[phase],
    )
    chat_messages = _history_to_messages(history)
    last_error = "Could not get a reply."
    for attempt in range(3):
        _throttle()
        global _key_index
        with _key_lock:
            key = keys[_key_index % len(keys)]
            _key_index += 1
        try:
            response = requests.post(
                GROK_URL,
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={
                    "model": GROK_MODEL,
                    "messages": [{"role": "system", "content": system_prompt}, *chat_messages],
                    "temperature": 0.9,
                    "max_tokens": max_tokens,
                    "top_p": 0.95,
                },
                timeout=60,
            )
        except requests.RequestException:
            last_error = "Could not reach the chat model."
            time.sleep((attempt + 1) * 3)
            continue
        if response.status_code == 429:
            last_error = "Chat model is rate limited."
            time.sleep(5)
            continue
        if response.status_code >= 400:
            last_error = f"Chat model returned HTTP {response.status_code}."
            time.sleep((attempt + 1) * 3)
            continue
        try:
            choice = response.json()["choices"][0]
            out = (choice.get("message") or {}).get("content") or ""
        except (KeyError, IndexError, TypeError, ValueError):
            last_error = "Chat model returned an unreadable reply."
            continue
        out = out.strip()
        if choice.get("finish_reason") == "length":
            out = _repair_truncation(out)
        return out or None
    raise RuntimeError(last_error)
