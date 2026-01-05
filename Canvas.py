import discord
from discord.ext import commands
import requests
import json
import re
import os
from datetime import datetime
from dotenv import load_dotenv
import os

# -------- CONFIG --------
# Ladda .env i projektets rot (valfritt: ange sökväg)
env_path = Path('.') / '.env'
load_dotenv(dotenv_path=env_path)

# Hämtar värdena från env-filen
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = os.getenv("GUILD_ID")
TIMEEDIT_SCHOOL = os.getenv("TIMEEDIT_SCHOO")         
COURSE_ID = os.getenv("COURSE_ID")               
START_DATE = os.getenv("START_DATE")
END_DATE = os.getenv("END_DATE")

# Optional: om du manuellt laddar ner en .ics-fil kan du ange dess lokala sökväg här
TIMEEDIT_LOCAL_ICS_FILE = os.getenv("TIMEEDIT_LOCAL_ICS_FILE")

def _load_location_map():
    try:
        if os.path.exists(_LOCATION_MAP_FILE):
            with open(_LOCATION_MAP_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
                # Merge but keep existing defaults
                TIMEEDIT_LOCATION_MAP.update(data)
                print(f"Loaded {_LOCATION_MAP_FILE} with {len(data)} mappings")
    except Exception as e:
        print(f"Kunde inte ladda location-map: {e}")

def _save_location_map():
    try:
        with open(_LOCATION_MAP_FILE, 'w', encoding='utf-8') as f:
            json.dump(TIMEEDIT_LOCATION_MAP, f, ensure_ascii=False, indent=2)
            print(f"Sparade {_LOCATION_MAP_FILE} med {len(TIMEEDIT_LOCATION_MAP)} mappings")
    except Exception as e:
        print(f"Kunde inte spara location-map: {e}")

# Load persisted mappings at startup
_load_location_map()
# ------------------------

# --- skapa intents ---
intents = discord.Intents.default()
intents.guilds = True  # behövs för att skapa events på server
intents.messages = True  # behövs om du vill skicka meddelanden
intents.message_content = True  # <--- Viktigt för att commands ska fungera

bot = commands.Bot(command_prefix="!", intents=intents)

@bot.event
async def on_ready():
    print(f"Botten är online! Namn: {bot.user}")

def _parse_ics_dt(dt_str):
    if not dt_str:
        return None
    s = dt_str.strip()
    # Remove any parameter prefix (e.g., DTSTART;TZID=Europe/Stockholm:20260107T121500)
    if ':' in s and not s.startswith('Z') and not s.startswith('202'):
        # Keep the part after the last ':'
        s = s.split(':', 1)[1]
    try:
        if s.endswith('Z'):
            dt = datetime.strptime(s, '%Y%m%dT%H%M%SZ')
            return dt.isoformat() + 'Z'
        elif 'T' in s:
            dt = datetime.strptime(s, '%Y%m%dT%H%M%S')
            return dt.isoformat()
        else:
            dt = datetime.strptime(s, '%Y%m%d')
            return dt.isoformat()
    except Exception:
        return s

def _clean_ics_text(s):
    if not s:
        return ''
    # Unescape common ICS escapes: commas, semicolons, newlines
    s = s.replace('\\,', ',').replace('\\;', ';').replace('\\n', '\n')
    # Normalize whitespace
    return s.strip()

def _is_likely_location(s):
    if not s:
        return False
    s = s.strip()
    s_low = s.lower()
    # Common location keywords
    loc_keywords = ['zoom', 'pl', 'sal', 'minerva', 'room', 'rum', 'lab', 'online', 'byggnad', 'aud', 'hall']
    if any(k in s_low for k in loc_keywords):
        return True
    # If contains an explicit room number or short code (e.g., '3D416', '20', '47803')
    if re.search(r'\b\d{1,4}\b', s):
        return True
    # Patterns like '3D416' or 'A123'
    if re.search(r'[A-ZÅÄÖ]\d', s):
        return True
    # If short and contains digits or typical separators
    if len(s) <= 60 and re.search(r'[\d/\\-]', s):
        return True
    return False

def _choose_location(location_field, description):
    if location_field and location_field.strip():
        return location_field.strip()
    for line in description.splitlines():
        line = line.strip()
        if not line:
            continue
        if _is_likely_location(line):
            return line
    return None

# Info roots and mapping for truncated/abbrev forms to nicer titles
INFO_ROOTS = ['exam', 'examin', 'present', 'presen', 'pres', 'semin', 'individ', 'individual', 'konsult', 'kons', 'superv', 'supervis', 'prakt', 'lab', 'övning', 'presentation']
INFO_MAP = {'prese': 'Presentation', 'pres': 'Presentation', 'present': 'Presentation', 'presentation': 'Presentation', 'exam': 'Examination', 'examin': 'Examination',
    'semin': 'Seminar', 'individ': 'Individual consultation', 'individual': 'Individual consultation', 'superv': 'Supervision', 'supervis': 'Supervision', 'konsult': 'Consultation',
    'prakt': 'Practical', 'lab': 'Lab', 'övning': 'Exercise'
}

def parse_ics_events(ics_text):
    events = []
    name_re = re.compile(r"^[A-ZÅÄÖÉÜÖ][a-zåäöéü'`\-]+(\s+[A-ZÅÄÖÉÜ][a-zåäöéü'`\-]+){0,3}$")

    for part in ics_text.split('BEGIN:VEVENT')[1:]:
        block = part.split('END:VEVENT')[0]

        def get_field(name):
            # Handle ICS folded lines: continuation lines start with space or tab
            lines = block.splitlines()
            for i, line in enumerate(lines):
                if line.startswith(name + ':') or line.startswith(name + ';'):
                    # Everything after the first ':' is the start of the value
                    parts = line.split(':', 1)
                    value = parts[1] if len(parts) > 1 else ''
                    # Append continuation lines (those starting with space or tab)
                    j = i + 1
                    while j < len(lines) and (lines[j].startswith(' ') or lines[j].startswith('\t')):
                        # continuation line without the leading space/tab
                        value += lines[j][1:]
                        j += 1
                    return value.strip()
            return ''

        raw_summary = get_field('SUMMARY') or get_field('TITLE') or ''
        raw_description = get_field('DESCRIPTION') or ''
        raw_location = get_field('LOCATION') or ''
        dtstart = get_field('DTSTART')
        dtend = get_field('DTEND')

        summary = _clean_ics_text(raw_summary)
        description_raw = _clean_ics_text(raw_description)
        location = _clean_ics_text(raw_location)

        # Split description into meaningful lines and classify
        lines = [ln.strip() for ln in re.split(r'[\r\n]+', description_raw) if ln.strip()]
        teachers = []
        info_lines = []
        others = []
        loc_candidates = []

        for line in lines:
            parts = [p.strip() for p in re.split(r'[;,]', line) if p.strip()]
            for part_line in parts:
                if not part_line:
                    continue

                pl_low = part_line.lower()

                # If contains an explicit location hint
                if _is_likely_location(part_line):
                    loc_candidates.append(part_line)
                    continue

                # If looks like info (seminar, exam etc.) - match roots and map to nice names
                matched_info = None
                for root in INFO_ROOTS:
                    if root in pl_low:
                        mapped = INFO_MAP.get(root, None)
                        matched_info = mapped or part_line
                        break
                if matched_info:
                    info_lines.append(matched_info)
                    continue

                # Pure teacher/name detection heuristics (after info detection to avoid misclassifying 'Prese')
                if name_re.match(part_line) and len(part_line.split()) <= 4:
                    teachers.append(part_line)
                    continue

                # If looks like a list of names (e.g., 'Christian Ritter \nMalin Wik') or multiple capitals
                caps = sum(1 for w in part_line.split() if w and w[0].isupper())
                words = len(part_line.split())
                digits = sum(ch.isdigit() for ch in part_line)
                letters = sum(ch.isalpha() for ch in part_line)
                if caps >= max(1, words - 1) and words <= 6 and letters > digits:
                    if ',' not in part_line and '\\n' not in part_line and words > 2:
                        others.append(part_line)
                    else:
                        for p in re.split(r'[,\\/]+', part_line):
                            p = p.strip()
                            if p:
                                teachers.append(p)
                    continue

                others.append(part_line)

        # Choose location: explicit LOCATION field first, then loc_candidates, then scan others for hints
        chosen_location = location if location else (loc_candidates[0] if loc_candidates else None)
        block_low = block.lower()

        # If the block mentions Zoom/Teams/Online, prefer that even if LOCATION is an unhelpful ID
        def _is_uninformative_loc(s):
            if not s:
                return True
            s_low = s.lower()
            # Patterns like 'id 12345' or small numeric ids
            if re.match(r'^\s*(id\b\s*\d+|\d{1,6})\s*$', s_low):
                return True
            # Very short generic strings
            if len(s_low) <= 3 and s_low.isalpha():
                return True
            return False

        if 'zoom' in block_low or 'zoom.us' in block_low or 'teams' in block_low or 'online' in block_low:
            if 'zoom' in block_low or 'zoom.us' in block_low:
                chosen_location = 'Zoom'
            elif 'teams' in block_low:
                chosen_location = 'Microsoft Teams'
            else:
                chosen_location = 'Online'
        else:
            # if the explicit location is present but uninformative (e.g. 'ID 12345'), try to find a better one
            if chosen_location and _is_uninformative_loc(chosen_location):
                found = None
                for o in loc_candidates + others:
                    if _is_likely_location(o):
                        found = o
                        break
                if found:
                    chosen_location = found
                else:
                    # scan description for zoom/online hints
                    if 'zoom' in description_raw.lower():
                        chosen_location = 'Zoom'
                    elif 'teams' in description_raw.lower():
                        chosen_location = 'Microsoft Teams'
            else:
                for o in others:
                    if _is_likely_location(o):
                        chosen_location = o
                        break

        # Map known TimeEdit location IDs (or raw location strings) to friendly labels
        if chosen_location:
            # try numeric id inside the location string (e.g. 'ID 1564693' -> '1564693')
            m = re.search(r"(\d{4,7})", chosen_location)
            if m:
                loc_id = m.group(1)
                mapped = TIMEEDIT_LOCATION_MAP.get(loc_id) or TIMEEDIT_LOCATION_MAP.get(chosen_location.strip())
                if mapped:
                    chosen_location = mapped
            else:
                mapped = TIMEEDIT_LOCATION_MAP.get(chosen_location.strip())
                if mapped:
                    chosen_location = mapped

        # Choose title: prefer info lines (mapped), then first non-teacher non-location other, then summary
        title = ''
        if info_lines:
            title = info_lines[0]
        else:
            for o in others:
                if o and o not in teachers:
                    title = o
                    break
        if not title:
            title = summary or (others[0] if others else 'Event utan namn')

        # Build a clean description: teachers (one per line) + other useful lines
        desc_parts = []
        if teachers:
            seen = set()
            uniq = []
            for t in teachers:
                if t not in seen:
                    seen.add(t)
                    uniq.append(t)
            desc_parts.append('\n'.join(uniq))
        for ls in info_lines + others:
            if ls and ls not in desc_parts:
                desc_parts.append(ls)

        description = '\n\n'.join([p for p in desc_parts if p]).strip()

        start_iso = _parse_ics_dt(dtstart)
        end_iso = _parse_ics_dt(dtend)

        events.append({
            'start': start_iso,
            'end': end_iso,
            'summary': summary,
            'description': description,
            'location': chosen_location or '',
            'text': title,
            'teachers': teachers
        })
    return events

# Slaslashsh-command för att synca events
@bot.command()
async def sync(ctx):
    await ctx.send("Hämtar schema från TimeEdit...")

    # TimeEdit API URL
    url = f"https://www.timeedit.net/web/{TIMEEDIT_SCHOOL}/ri1/public/ri.json?types=1,4,5&start={START_DATE}&end={END_DATE}&objects[]={COURSE_ID}"
    
    try:
        response = requests.get(url)
        print(f"TimeEdit URL: {url}")
        print(f"Response status: {response.status_code}, Content-Type: {response.headers.get('Content-Type')}")
        print(response.text[:1000])
        response.raise_for_status()
        content_type = response.headers.get('Content-Type', '')
        events = None

        # If server returned HTML (likely a login page), try fallbacks
        if 'text/html' in content_type:
            await ctx.send("TimeEdit svarade med HTML (sannolikt inloggningssida). Försöker istället hämta .ics eller använda lokal fil...")

            # 1) Try explicit ICS URL if provided
            if TIMEEDIT_ICS_URL:
                r2 = requests.get(TIMEEDIT_ICS_URL)
                print(f"Custom ICS URL: {TIMEEDIT_ICS_URL}, status: {r2.status_code}, Content-Type: {r2.headers.get('Content-Type')}")
                if r2.ok and 'BEGIN:VCALENDAR' in r2.text:
                    events = parse_ics_events(r2.text)
                else:
                    await ctx.send(f"Misslyckades hämta .ics från TIMEEDIT_ICS_URL (status {r2.status_code}).")

            # 2) Try constructed ri.ics
            if not events:
                ics_url = url.replace('ri.json', 'ri.ics')
                r2 = requests.get(ics_url)
                print(f"Constructed ICS URL: {ics_url}, status: {r2.status_code}, Content-Type: {r2.headers.get('Content-Type')}")
                if r2.ok and 'BEGIN:VCALENDAR' in r2.text:
                    events = parse_ics_events(r2.text)
                else:
                    await ctx.send(f".ics från TimeEdit kräver autentisering eller returnerar HTML (status {r2.status_code}).")

            # 3) Try local file if provided (accepts either a local path or an http(s) URL)
            if not events and TIMEEDIT_LOCAL_ICS_FILE:
                if TIMEEDIT_LOCAL_ICS_FILE.lower().startswith(('http://', 'https://')):
                    r_local = requests.get(TIMEEDIT_LOCAL_ICS_FILE)
                    print(f"Local ICS URL: {TIMEEDIT_LOCAL_ICS_FILE}, status: {r_local.status_code}, Content-Type: {r_local.headers.get('Content-Type')}")
                    if r_local.ok and 'BEGIN:VCALENDAR' in r_local.text:
                        events = parse_ics_events(r_local.text)
                    else:
                        await ctx.send(f"Misslyckades hämta .ics från lokal URL: status {r_local.status_code}. Svar börjar med: {r_local.text[:300]!r}")
                else:
                    try:
                        with open(TIMEEDIT_LOCAL_ICS_FILE, 'r', encoding='utf-8') as f:
                            ics_text = f.read()
                        if 'BEGIN:VCALENDAR' in ics_text:
                            events = parse_ics_events(ics_text)
                        else:
                            await ctx.send("Lokal ICS-fil hittades men innehåller inte ett giltigt kalenderformat.")
                    except FileNotFoundError:
                        await ctx.send(f"Lokal ICS-fil inte hittad: {TIMEEDIT_LOCAL_ICS_FILE}")

        else:
            # Try JSON first
            try:
                events = response.json()
            except ValueError:
                await ctx.send("JSON från TimeEdit var ogiltig, försöker istället .ics eller lokal fil...")
                # fallback attempts similar to above
                if TIMEEDIT_ICS_URL:
                    r2 = requests.get(TIMEEDIT_ICS_URL)
                    print(f"Custom ICS URL: {TIMEEDIT_ICS_URL}, status: {r2.status_code}, Content-Type: {r2.headers.get('Content-Type')}")
                    if r2.ok and 'BEGIN:VCALENDAR' in r2.text:
                        events = parse_ics_events(r2.text)
                if not events:
                    ics_url = url.replace('ri.json', 'ri.ics')
                    r2 = requests.get(ics_url)
                    print(f"Constructed ICS URL: {ics_url}, status: {r2.status_code}, Content-Type: {r2.headers.get('Content-Type')}")
                    if r2.ok and 'BEGIN:VCALENDAR' in r2.text:
                        events = parse_ics_events(r2.text)
                if not events and TIMEEDIT_LOCAL_ICS_FILE:
                    if TIMEEDIT_LOCAL_ICS_FILE.lower().startswith(('http://', 'https://')):
                        r_local = requests.get(TIMEEDIT_LOCAL_ICS_FILE)
                        print(f"Local ICS URL: {TIMEEDIT_LOCAL_ICS_FILE}, status: {r_local.status_code}, Content-Type: {r_local.headers.get('Content-Type')}")
                        if r_local.ok and 'BEGIN:VCALENDAR' in r_local.text:
                            events = parse_ics_events(r_local.text)
                        else:
                            await ctx.send(f"Misslyckades hämta .ics från lokal URL: status {r_local.status_code}. Svar börjar med: {r_local.text[:300]!r}")
                    else:
                        try:
                            with open(TIMEEDIT_LOCAL_ICS_FILE, 'r', encoding='utf-8') as f:
                                ics_text = f.read()
                            if 'BEGIN:VCALENDAR' in ics_text:
                                events = parse_ics_events(ics_text)
                        except FileNotFoundError:
                            await ctx.send(f"Lokal ICS-fil inte hittad: {TIMEEDIT_LOCAL_ICS_FILE}")

        if not events:
            await ctx.send("Inga events hittades från TimeEdit (kontrollera om schemat är publikt eller använd TIMEEDIT_ICS_URL / TIMEEDIT_LOCAL_ICS_FILE).")
            return

        print(events)
        if not isinstance(events, list):
            await ctx.send(f"TimeEdit returnerar inte en lista med events (fick {type(events)}). Svar börjar med: {str(events)[:500]}")
            return
    except Exception as e:
        await ctx.send(f"Fel vid hämtning från TimeEdit: {e}")
        return

    discord_url = f"https://discord.com/api/v10/guilds/{ctx.guild.id}/scheduled-events"

    headers = {
        "Authorization": f"Bot {DISCORD_TOKEN}",
        "Content-Type": "application/json"
    }

    for e in events:
        try:
            # Normalize timestamps (add Z if missing) and provide required entity_metadata for external events
            def _ensure_tz(s):
                if not s:
                    return None
                if s.endswith('Z') or ('+' in s) or ('-' in s[10:]):
                    return s
                # Add seconds and Z if needed
                if len(s) == 16:  # 'YYYY-MM-DDTHH:MM'
                    return s + ':00Z'
                if len(s) == 19:  # 'YYYY-MM-DDTHH:MM:SS'
                    return s + 'Z'
                return s

            start_ts = _ensure_tz(e.get('start'))
            end_ts = _ensure_tz(e.get('end'))

            # Prefer parsed fields from ICS: title, description, location
            title = (e.get('text') or e.get('summary') or e.get('description') or 'Event utan namn').strip()
            description = (e.get('description') or e.get('summary') or e.get('course') or '').strip()
            # Choose location using heuristics (prefer explicit LOCATION, then scan description lines for room names / Zoom etc.)
            chosen_loc = _choose_location(e.get('location') or '', description)
            location = chosen_loc if chosen_loc else 'Plats ej angiven'

            payload = {
                "name": title,
                "scheduled_start_time": start_ts,
                "scheduled_end_time": end_ts,
                "privacy_level": 2,
                "entity_type": 3,  # External event
                "description": description,
                "entity_metadata": {"location": location}
            }
            r = requests.post(discord_url, json=payload, headers=headers)
            if r.ok:
                await ctx.send(f"Event '{payload['name']}' skapat!")
            else:
                await ctx.send(f"Fel vid skapande av event: status={r.status_code}, svar={r.text}")
                print("Failed payload:", payload)
        except Exception as err:
            await ctx.send(f"Fel vid bearbetning av event: {err}")

bot.run(DISCORD_TOKEN)